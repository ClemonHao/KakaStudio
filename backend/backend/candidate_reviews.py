"""Review completed candidate outputs; confirmed rework creates a derived draw job."""
import json
import os
from pathlib import Path
import secrets
import sqlite3
from typing import Literal
import uuid

from fastapi import Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .access import require_project_access
from .database import ROOT, audit, db, now

REWORK_REASONS = [
    {'id':'stiff_motion','label':'动作太僵硬','prompt':'动作幅度加大，肢体语言夸张有弹性'},
    {'id':'weak_expression','label':'表情不够搞笑','prompt':'面部微表情极其丰富夸张，眉飞色舞，迪士尼喜剧动画表演感'},
    {'id':'unstable_background','label':'画面背景乱动','prompt':'背景完全静止稳定，镜头平稳不晃动，仅主体角色做动作'},
]


def candidate_root():
    return Path(os.getenv('KAKA_CANDIDATE_ROOT', str(ROOT/'.local/candidates'))).resolve()


def candidate_path(relative):
    path=(candidate_root()/relative).resolve()
    if not path.is_relative_to(candidate_root()) or path.suffix.lower() not in {'.mp4','.webm'}:
        raise ValueError('候选视频必须位于候选结果目录内，格式为 MP4 / WebM')
    return path


def register_output(con, job_id, *, output_key, output_path, shot_index, duration_seconds, seed=None, source='comfyui'):
    """Worker / Mock seam, deliberately not a public upload API. Store only completed outputs."""
    job=con.execute('SELECT * FROM generation_jobs WHERE id=?',(job_id,)).fetchone()
    if not job or job['kind']!='candidate' or job['status'] in {'cancelled','failed'}:
        raise ValueError('只能为有效抽卡任务登记结果')
    if source not in {'comfyui','mock'} or not output_key or not isinstance(shot_index,int) or shot_index<0 or not 0<duration_seconds<=10:
        raise ValueError('候选结果参数无效')
    path=candidate_path(output_path)
    if source!='mock' and not path.is_file():raise ValueError('视频输出文件尚未就绪')
    parameters=json.loads(job['parameters'])
    if parameters.get('shot_index') is not None and parameters['shot_index']!=shot_index:
        raise ValueError('镜头与抽卡任务不匹配')
    parameters['shot_index']=shot_index
    if seed is not None:
        if type(seed) is not int or not 0<=seed<=9007199254740991:raise ValueError('种子无效')
        parameters['seed']=seed
    old=con.execute('SELECT * FROM generation_candidates WHERE job_id=? AND output_key=?',(job_id,output_key)).fetchone()
    serialized=json.dumps(parameters,sort_keys=True,ensure_ascii=False)
    if old:
        if (old['output_path'],old['shot_index'],old['duration_seconds'],old['parameters_json'],old['source'])!=(str(path.relative_to(candidate_root())),shot_index,duration_seconds,serialized,source):
            raise ValueError('同一结果键不能替换已登记的视频')
        return old['id']
    cid=str(uuid.uuid4())
    con.execute('''INSERT INTO generation_candidates(id,job_id,output_key,output_path,shot_index,duration_seconds,parameters_json,source,created_at)
        VALUES (?,?,?,?,?,?,?,?,?)''',(cid,job_id,output_key,str(path.relative_to(candidate_root())),shot_index,duration_seconds,serialized,source,now()))
    return cid


def candidate_public(con, row):
    review=con.execute('SELECT * FROM candidate_reviews WHERE candidate_id=?',(row['id'],)).fetchone()
    result={k:row[k] for k in ['id','job_id','shot_index','duration_seconds','source','state','revision','created_at']}
    result['parameters']=json.loads(row['parameters_json'])
    result['video_url']='/api/generation/candidates/'+row['id']+'/video' if row['source']!='mock' or candidate_path(row['output_path']).is_file() else None
    result['review']=review_public(con,review) if review else None
    return result


def review_public(con,row):
    result={'id':row['id'],'candidate_id':row['candidate_id'],'decision':row['decision'],
            'detail':json.loads(row['payload_json']),'rework_prompt':row['rework_prompt'],'created_at':row['created_at']}
    job=con.execute('SELECT * FROM generation_jobs WHERE id=?',(row['rework_job_id'],)).fetchone() if row['rework_job_id'] else None
    result['rework_job']={k:job[k] for k in ['id','status','message','parent_job_id','source_candidate_id']} if job else None
    return result


class ReviewInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    revision:int=Field(ge=1,strict=True)
    decision:Literal['approve','rework']
    reason_ids:list[str]=Field(default_factory=list,max_length=3)
    comment:str=Field(default='',max_length=1000)
    custom_instruction:str=Field(default='',max_length=1000)
    start:float=Field(default=0,ge=0,allow_inf_nan=False)
    end:float=Field(gt=0,le=10,allow_inf_nan=False)

    @field_validator('reason_ids')
    @classmethod
    def known_reasons(cls,values):
        known={r['id'] for r in REWORK_REASONS}
        if len(values)!=len(set(values)) or any(v not in known for v in values):raise ValueError('返工原因无效或重复')
        return sorted(values)


def rework_prompt(base,reason_ids,custom_instruction):
    selected=[r['prompt'] for r in REWORK_REASONS if r['id'] in reason_ids]
    if custom_instruction.strip():selected.append(custom_instruction.strip())
    additions=[p for p in selected if p not in base]
    prompt=base.rstrip()+('\n\n【返工修正】\n'+'\n'.join(additions) if additions else '')
    if len(prompt)>4000:raise HTTPException(422,'追加修正后提示词超过 4000 字，请精简自定义修正或调整原抽卡配置')
    return prompt


def install_routes(app,current,require):
    def project_access(con,pid,user,writable=False):
        project=require_project_access(con,pid,user,writable)
        if project['deleted_at']:raise HTTPException(404,'项目已删除')
        return project

    @app.get('/api/projects/{pid}/candidate-results',tags=['Candidate review'])
    def results(pid:str,user=Depends(require('reviews.write'))):
        with db() as con:
            project_access(con,pid,user)
            rows=con.execute('''SELECT c.* FROM generation_candidates c JOIN generation_jobs j ON j.id=c.job_id
                WHERE j.project_id=? AND j.kind='candidate' ORDER BY c.created_at DESC,c.id''',(pid,)).fetchall()
            return {'items':[candidate_public(con,r) for r in rows], 'reasons':REWORK_REASONS,
                    'message':'仅显示已登记的抽卡结果，未完成的任务及完整视频不进入片段审核。'}

    @app.get('/api/generation/candidates/{cid}/video',tags=['Candidate review'])
    def video(cid:str,user=Depends(current)):
        if not {'reviews.write','generation.read'}.intersection(user['permissions']):raise HTTPException(403,'没有查看候选视频的权限')
        with db() as con:
            row=con.execute('''SELECT c.*,j.project_id,j.owner_id FROM generation_candidates c
                JOIN generation_jobs j ON j.id=c.job_id WHERE c.id=?''',(cid,)).fetchone()
            if not row:raise HTTPException(404,'候选视频不存在')
            project_access(con,row['project_id'],user)
            if 'reviews.write' not in user['permissions'] and 'generation.manage' not in user['permissions'] and row['owner_id']!=user['id']:
                raise HTTPException(404,'候选视频不存在')
            try:path=candidate_path(row['output_path'])
            except ValueError:raise HTTPException(404,'候选视频不可用') from None
            if not path.is_file():raise HTTPException(404,'候选视频文件不可用')
            return FileResponse(path,media_type='video/webm' if path.suffix.lower()=='.webm' else 'video/mp4')

    @app.post('/api/projects/{pid}/candidate-results/{cid}/review',tags=['Candidate review'])
    def review(pid:str,cid:str,data:ReviewInput,user=Depends(require('reviews.write'))):
        with db(write=True) as con:
            project=project_access(con,pid,user,True)
            row=con.execute('''SELECT c.* FROM generation_candidates c JOIN generation_jobs j ON j.id=c.job_id
                WHERE c.id=? AND j.project_id=? AND j.kind='candidate' ''',(cid,pid)).fetchone()
            if not row:raise HTTPException(404,'抽卡结果不存在')
            if row['source']!='mock' and not candidate_path(row['output_path']).is_file():
                raise HTTPException(409,'候选视频文件不可用，请恢复结果文件后再审核')
            if not data.start<data.end<=row['duration_seconds']:raise HTTPException(422,'审核时间范围不能超过当前片段')
            if data.decision=='rework' and not data.reason_ids and not data.custom_instruction.strip():raise HTTPException(422,'请至少选择一条返工原因或填写自定义修正')
            if data.decision=='approve' and (data.reason_ids or data.custom_instruction.strip()):raise HTTPException(422,'审核通过时不能附带返工修正')
            payload=json.dumps(data.model_dump(),sort_keys=True,ensure_ascii=False)
            old=con.execute('SELECT * FROM candidate_reviews WHERE candidate_id=?',(cid,)).fetchone()
            if old:
                if old['payload_json']==payload and old['actor_id']==user['id']:return review_public(con,old)
                raise HTTPException(409,'该片段已有审核结论，请刷新查看，不能重复提交')
            if row['revision']!=data.revision or row['state']!='pending':raise HTTPException(409,'片段状态已变化，请刷新后重试')
            review_id=str(uuid.uuid4());new_job_id=None;prompt=''
            if data.decision=='rework':
                parameters=json.loads(row['parameters_json'])
                prompt=rework_prompt(parameters['prompt'],data.reason_ids,data.custom_instruction)
                parameters['prompt']=prompt
                original_seed=parameters.get('seed',0)
                parameters['seed']=(original_seed+1+secrets.randbelow(2**32))%9007199254740992
                source=con.execute('SELECT * FROM generation_jobs WHERE id=?',(row['job_id'],)).fetchone()
                new_job_id=str(uuid.uuid4())
                con.execute('''INSERT INTO generation_jobs(id,owner_id,project_id,workflow_id,parameters,candidate_count,status,message,
                    idempotency_key,created_at,updated_at,engineering_id,kind,parent_job_id,source_candidate_id)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                    (new_job_id,source['owner_id'],pid,source['workflow_id'],json.dumps(parameters,sort_keys=True),source['candidate_count'],
                     'awaiting_configuration','返工抽卡任务已创建，修正提示词已追加；等待接入 ComfyUI，尚未开始生成',
                     'review:'+review_id,now(),now(),project['engineering_id'],'candidate',source['id'],cid))
            try:
                con.execute('UPDATE generation_candidates SET state=?,revision=revision+1 WHERE id=?',
                            ('approved' if data.decision=='approve' else 'rework_requested',cid))
            except sqlite3.IntegrityError:raise HTTPException(409,'这批抽卡结果已有锁定的候选') from None
            con.execute('''INSERT INTO candidate_reviews(id,candidate_id,actor_id,decision,payload_json,rework_prompt,rework_job_id,created_at)
                VALUES (?,?,?,?,?,?,?,?)''',(review_id,cid,user['id'],data.decision,payload,prompt,new_job_id,now()))
            audit(con,user['id'],'candidate.'+data.decision,cid,{'project_id':pid,'rework_job_id':new_job_id,'reason_ids':data.reason_ids})
            return review_public(con,con.execute('SELECT * FROM candidate_reviews WHERE id=?',(review_id,)).fetchone())
