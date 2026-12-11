"""Engineering groups and their durable video project documents."""
import json
import uuid
from typing import Literal
from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from .database import audit, db, now, public_user
from .notifications import enqueue_status_change
from .access import visible_engineering_ids, require_engineering_access, require_project_access

class EngineeringInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=60)
    theme: str = Field(min_length=1, max_length=100)
    client: str = Field(default='', max_length=100)
    owner_user_id: str | None = Field(default=None, min_length=1, max_length=100)
    description: str = Field(default='', max_length=1000)
    status: Literal['active', 'archived'] = 'active'

class EngineeringChange(EngineeringInput):
    revision: int = Field(ge=1)

class OwnerAssignment(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    owner_user_id: str = Field(min_length=1, max_length=100)
    revision: int = Field(ge=1)

class ProjectRevision(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(ge=1)

class EngineeringMembersChange(ProjectRevision):
    member_user_ids: list[str] = Field(max_length=500)

    @field_validator('member_user_ids')
    @classmethod
    def unique_members(cls, value):
        if len(value) != len(set(value)) or any(not uid or len(uid)>100 for uid in value):
            raise ValueError('成员账号无效或重复')
        return value

class ProjectRename(ProjectRevision):
    name: str = Field(min_length=1, max_length=100)

    @field_validator('name')
    @classmethod
    def nonblank_name(cls, value):
        value=value.strip()
        if not value:
            raise ValueError('项目名称不能为空')
        return value

class ProjectInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    engineering_id: str = Field(min_length=1, max_length=100)
    payload: dict

    @field_validator('payload')
    @classmethod
    def valid_project(cls, value):
        if len(json.dumps(value, ensure_ascii=False).encode()) > 55000:
            raise ValueError('项目文档过大，请将文件保存为素材')
        if not isinstance(value.get('name'), str) or not value['name'].strip() or len(value['name']) > 100:
            raise ValueError('项目名称须为 1–100 个字符')
        for key in ('duration', 'shots', 'progress'):
            if key in value and (isinstance(value[key], bool) or not isinstance(value[key], (int, float)) or value[key] < 0):
                raise ValueError('项目数值无效')
        if value.get('delivery_status') not in (None,'pending','delivered'):
            raise ValueError('交付状态无效')
        if value.get('progress', 0) > 100:
            raise ValueError('进度不能超过 100')
        if value.get('status', '草稿') not in ['草稿','待审核','生成中','排队中','已完成','已退回','失败']:
            raise ValueError('项目状态无效')
        return value

class ProjectChange(ProjectInput):
    revision: int = Field(ge=1)

class LegacyProject(ProjectInput):
    id: str = Field(min_length=1, max_length=100)

def project_public(row):
    value = json.loads(row['payload'])
    value.update(id=row['id'], engineering_id=row['engineering_id'], _serverRevision=row['revision'])
    if row['deleted_at']:
        value['_deletedAt']=row['deleted_at']
    return value

def engineering_exists(con, eid, writable=False):
    row = con.execute('SELECT * FROM engineering_projects WHERE id=?', (eid,)).fetchone()
    if not row:
        raise HTTPException(404, '工程不存在')
    if writable and row['status'] == 'archived':
        raise HTTPException(409, '工程已归档，请先恢复工程后再修改项目')
    return row

def eligible_owner(con, user_id):
    if user_id is None:
        return ''
    user=con.execute('SELECT * FROM users WHERE id=?',(user_id,)).fetchone()
    if not user or user['status']!='active' or 'engineering.owner' not in public_user(user,con)['permissions']:
        raise HTTPException(422,'只能指定已注册、已启用且具有负责人资格的用户')
    return user['display_name']

def engineering_public(con, row):
    item=dict(row)
    if item['owner_user_id']:
        user=con.execute('SELECT display_name FROM users WHERE id=?',(item['owner_user_id'],)).fetchone()
        item['owner']=user['display_name'] if user else ''
    return item

def install_routes(app, current, require):
    def engineering_admin(user=Depends(current)):
        if user['role'] != 'admin' or 'engineering.manage' not in user['permissions']:
            raise HTTPException(403, '仅管理员可以管理工程')
        return user

    def portfolio_reader(user=Depends(current)):
        if not {'projects.read', 'engineering.manage'}.intersection(user['permissions']):
            raise HTTPException(403, '没有查看工程的权限')
        return user

    @app.get('/api/engineering-projects', tags=['Engineering'])
    def engineerings(user=Depends(portfolio_reader)):
        with db() as con:
            rows = con.execute('SELECT * FROM engineering_projects ORDER BY created_at,id').fetchall()
            allowed = visible_engineering_ids(con,user)
            result = []
            for row in rows:
                if row['id'] not in allowed:
                    continue
                item = engineering_public(con,row)
                projects = con.execute('SELECT payload FROM video_projects WHERE engineering_id=? AND deleted_at IS NULL', (row['id'],)).fetchall()
                values = [json.loads(p['payload']) for p in projects]
                item.update(project_count=len(values), completed_count=sum(p.get('status')=='已完成' for p in values),
                            pending_count=sum(p.get('status')=='待审核' for p in values),
                            pending_delivery_count=sum(p.get('status')=='已完成' and p.get('delivery_status')!='delivered' for p in values),
                            progress=round(sum(p.get('progress',0) for p in values)/len(values)) if values else 0)
                result.append(item)
        return {'items': result}

    @app.get('/api/engineering-projects/member-candidates', tags=['Engineering'])
    def member_candidates(user=Depends(engineering_admin)):
        with db() as con:
            return {'items':[dict(r) for r in con.execute('''SELECT id,username,display_name,role,status FROM users
                WHERE status='active' ORDER BY display_name,username''')]}

    def member_listing(con, eid):
        engineering=engineering_exists(con,eid)
        rows=con.execute('''SELECT u.id,u.username,u.display_name,u.role,u.status,m.added_at
            FROM engineering_members m JOIN users u ON u.id=m.user_id
            WHERE m.engineering_id=? ORDER BY u.display_name,u.username''',(eid,)).fetchall()
        return {'engineering_id':eid,'revision':engineering['revision'],
                'owner_user_id':engineering['owner_user_id'],'items':[dict(r) for r in rows]}

    @app.get('/api/engineering-projects/{eid}/access', tags=['Engineering'])
    def engineering_access(eid: str, user=Depends(portfolio_reader)):
        with db() as con:
            row=require_engineering_access(con,eid,user)
            return {'id':row['id'],'writable':row['status']=='active'}

    @app.get('/api/engineering-projects/{eid}/members', tags=['Engineering'])
    def engineering_members(eid: str, user=Depends(engineering_admin)):
        with db() as con:
            return member_listing(con,eid)

    @app.put('/api/engineering-projects/{eid}/members', tags=['Engineering'])
    def update_members(eid: str, data: EngineeringMembersChange, user=Depends(engineering_admin)):
        with db(write=True) as con:
            engineering=engineering_exists(con,eid)
            if engineering['revision'] != data.revision:
                raise HTTPException(409,'工程或成员已更新，请重新打开成员管理')
            for uid in data.member_user_ids:
                if not con.execute("SELECT 1 FROM users WHERE id=? AND status='active'",(uid,)).fetchone():
                    raise HTTPException(422,'只能添加已注册且已启用的用户')
            before={r['user_id'] for r in con.execute('SELECT user_id FROM engineering_members WHERE engineering_id=?',(eid,))}
            after=set(data.member_user_ids)
            for uid in before-after:
                con.execute('DELETE FROM engineering_members WHERE engineering_id=? AND user_id=?',(eid,uid))
            for uid in after-before:
                con.execute('INSERT INTO engineering_members(engineering_id,user_id,added_at,added_by) VALUES (?,?,?,?)',(eid,uid,now(),user['id']))
            con.execute('UPDATE engineering_projects SET revision=revision+1,updated_at=? WHERE id=?',(now(),eid))
            audit(con,user['id'],'engineering.members_updated',eid,{'added':sorted(after-before),'removed':sorted(before-after)})
            return member_listing(con,eid)

    @app.get('/api/engineering-projects/owner-candidates', tags=['Engineering'])
    def owner_candidates(user=Depends(engineering_admin)):
        with db() as con:
            users=con.execute('SELECT * FROM users WHERE status="active" ORDER BY display_name,username').fetchall()
            return {'items':[{k:row[k] for k in ['id','username','display_name','role']} for row in users if 'engineering.owner' in public_user(row,con)['permissions']]}

    @app.post('/api/engineering-projects', status_code=201, tags=['Engineering'])
    def create_engineering(data: EngineeringInput, user=Depends(engineering_admin)):
        eid = str(uuid.uuid4())
        with db(write=True) as con:
            owner=eligible_owner(con,data.owner_user_id)
            con.execute('INSERT INTO engineering_projects(id,name,theme,client,owner,owner_user_id,description,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)',
                        (eid,data.name,data.theme,data.client,owner,data.owner_user_id,data.description,data.status,now(),now()))
            audit(con,user['id'],'engineering.created',eid,data.model_dump())
            return engineering_public(con,con.execute('SELECT * FROM engineering_projects WHERE id=?',(eid,)).fetchone())

    @app.patch('/api/engineering-projects/{eid}', tags=['Engineering'])
    def update_engineering(eid: str, data: EngineeringChange, user=Depends(engineering_admin)):
        with db(write=True) as con:
            old = engineering_exists(con,eid)
            if old['revision'] != data.revision:
                raise HTTPException(409,'工程已更新，请刷新后重试')
            owner=eligible_owner(con,data.owner_user_id)
            con.execute('UPDATE engineering_projects SET name=?,theme=?,client=?,owner=?,owner_user_id=?,description=?,status=?,revision=revision+1,updated_at=? WHERE id=?',
                        (data.name,data.theme,data.client,owner,data.owner_user_id,data.description,data.status,now(),eid))
            audit(con,user['id'],'engineering.updated',eid,data.model_dump())
            return engineering_public(con,con.execute('SELECT * FROM engineering_projects WHERE id=?',(eid,)).fetchone())

    @app.patch('/api/engineering-projects/{eid}/owner', tags=['Engineering'])
    def assign_owner(eid: str, data: OwnerAssignment, user=Depends(engineering_admin)):
        with db(write=True) as con:
            old=engineering_exists(con,eid)
            if old['revision'] != data.revision:
                raise HTTPException(409,'工程已更新，请刷新后重试')
            owner=eligible_owner(con,data.owner_user_id)
            con.execute('UPDATE engineering_projects SET owner=?,owner_user_id=?,revision=revision+1,updated_at=? WHERE id=?',
                        (owner,data.owner_user_id,now(),eid))
            audit(con,user['id'],'engineering.owner_assigned',eid,{'before':old['owner_user_id'],'after':data.owner_user_id})
            return engineering_public(con,con.execute('SELECT * FROM engineering_projects WHERE id=?',(eid,)).fetchone())

    @app.get('/api/projects', tags=['Engineering'])
    def projects(engineering_id: str | None = None, user=Depends(portfolio_reader)):
        with db() as con:
            allowed=visible_engineering_ids(con,user)
            if engineering_id:
                require_engineering_access(con,engineering_id,user)
                rows=con.execute('SELECT * FROM video_projects WHERE engineering_id=? AND deleted_at IS NULL ORDER BY created_at DESC,id',(engineering_id,)).fetchall()
            else:
                rows=con.execute('SELECT * FROM video_projects WHERE deleted_at IS NULL ORDER BY created_at DESC,id').fetchall()
            return {'items':[project_public(r) for r in rows if r['engineering_id'] in allowed]}

    @app.get('/api/projects/trash', tags=['Engineering'])
    def project_trash(engineering_id: str | None = None, user=Depends(engineering_admin)):
        with db() as con:
            sql='SELECT * FROM video_projects WHERE deleted_at IS NOT NULL'
            args=[]
            if engineering_id:
                sql+=' AND engineering_id=?';args.append(engineering_id)
            rows=con.execute(sql+' ORDER BY deleted_at DESC,id',args).fetchall()
            return {'items':[project_public(row) for row in rows]}

    @app.get('/api/projects/{pid}', tags=['Engineering'])
    def project_detail(pid: str, user=Depends(portfolio_reader)):
        with db() as con:
            row=require_project_access(con,pid,user)
            if row['deleted_at']:
                raise HTTPException(404,'视频项目不存在或已删除')
            return project_public(row)

    @app.patch('/api/projects/{pid}/name', tags=['Engineering'])
    def rename_project(pid: str, data: ProjectRename, user=Depends(engineering_admin)):
        with db(write=True) as con:
            row=con.execute('SELECT * FROM video_projects WHERE id=? AND deleted_at IS NULL',(pid,)).fetchone()
            if not row:
                raise HTTPException(404,'视频项目不存在或已删除')
            if row['revision']!=data.revision:
                raise HTTPException(409,'项目已更新，请刷新后重试')
            engineering_exists(con,row['engineering_id'],True)
            payload=json.loads(row['payload']);old_name=payload['name']
            payload['name']=data.name;payload['date']=now()[:10]
            history=payload.get('history') or []
            history.insert(0,{'text':'重命名项目：'+old_name+' → '+data.name,'time':now(),'user':user['display_name'],'snapshot':{'name':old_name}})
            payload['history']=history
            con.execute('UPDATE video_projects SET payload=?,revision=revision+1,legacy_imported=1,updated_at=? WHERE id=?',
                        (json.dumps(payload,ensure_ascii=False),now(),pid))
            audit(con,user['id'],'project.renamed',pid,{'before':old_name,'after':data.name})
            return project_public(con.execute('SELECT * FROM video_projects WHERE id=?',(pid,)).fetchone())

    @app.delete('/api/projects/{pid}', tags=['Engineering'])
    def delete_project(pid: str, data: ProjectRevision, user=Depends(engineering_admin)):
        with db(write=True) as con:
            row=con.execute('SELECT * FROM video_projects WHERE id=? AND deleted_at IS NULL',(pid,)).fetchone()
            if not row:
                raise HTTPException(404,'视频项目不存在或已删除')
            if row['revision']!=data.revision:
                raise HTTPException(409,'项目已更新，请刷新后重试')
            engineering_exists(con,row['engineering_id'],True)
            con.execute('UPDATE video_projects SET deleted_at=?,updated_at=?,revision=revision+1,legacy_imported=1 WHERE id=?',(now(),now(),pid))
            audit(con,user['id'],'project.deleted',pid,{'engineering_id':row['engineering_id']})
            return {'ok':True,'message':'项目已移入回收站，可恢复'}

    @app.post('/api/projects/{pid}/restore', tags=['Engineering'])
    def restore_project(pid: str, data: ProjectRevision, user=Depends(engineering_admin)):
        with db(write=True) as con:
            row=con.execute('SELECT * FROM video_projects WHERE id=? AND deleted_at IS NOT NULL',(pid,)).fetchone()
            if not row:
                raise HTTPException(404,'回收站中没有该项目')
            if row['revision']!=data.revision:
                raise HTTPException(409,'项目已更新，请刷新后重试')
            engineering_exists(con,row['engineering_id'],True)
            con.execute('UPDATE video_projects SET deleted_at=NULL,updated_at=?,revision=revision+1 WHERE id=?',(now(),pid))
            audit(con,user['id'],'project.restored',pid,{'engineering_id':row['engineering_id']})
            return project_public(con.execute('SELECT * FROM video_projects WHERE id=?',(pid,)).fetchone())

    @app.post('/api/projects/import-legacy', tags=['Engineering'])
    def import_legacy(data: LegacyProject, user=Depends(require('projects.write'))):
        # The pre-portfolio browser data belongs exclusively to the aquarium group.
        if data.engineering_id != 'aquarium':
            raise HTTPException(422,'旧版项目只能迁入水族馆工程')
        with db(write=True) as con:
            require_engineering_access(con,'aquarium',user,True)
            row=con.execute('SELECT * FROM video_projects WHERE id=?',(data.id,)).fetchone()
            if row:
                require_engineering_access(con,row['engineering_id'],user,True)
            if not row:
                con.execute('INSERT INTO video_projects(id,engineering_id,payload,legacy_imported,created_at,updated_at) VALUES (?,?,?,1,?,?)',
                            (data.id,'aquarium',json.dumps(data.payload,ensure_ascii=False),now(),now()))
            elif not row['legacy_imported'] and row['revision']==1 and row['engineering_id']=='aquarium':
                con.execute('UPDATE video_projects SET payload=?,legacy_imported=1,revision=revision+1,updated_at=? WHERE id=?',
                            (json.dumps(data.payload,ensure_ascii=False),now(),data.id))
            else:
                return project_public(row)
            audit(con,user['id'],'project.legacy_imported',data.id)
            return project_public(con.execute('SELECT * FROM video_projects WHERE id=?',(data.id,)).fetchone())

    @app.post('/api/projects', status_code=201, tags=['Engineering'])
    def create_project(data: ProjectInput, user=Depends(require('projects.write'))):
        pid='VP-'+str(uuid.uuid4())
        payload={'status':'草稿','progress':0,'duration':45,'shots':3,'type':0,'date':now()[:10],**data.payload}
        with db(write=True) as con:
            require_engineering_access(con,data.engineering_id,user,True)
            con.execute('INSERT INTO video_projects(id,engineering_id,payload,legacy_imported,created_at,updated_at) VALUES (?,?,?,1,?,?)',
                        (pid,data.engineering_id,json.dumps(payload,ensure_ascii=False),now(),now()))
            audit(con,user['id'],'project.created',pid,{'engineering_id':data.engineering_id})
            return project_public(con.execute('SELECT * FROM video_projects WHERE id=?',(pid,)).fetchone())

    @app.put('/api/projects/{pid}', tags=['Engineering'])
    def update_project(pid: str, data: ProjectChange, user=Depends(require('projects.write'))):
        with db(write=True) as con:
            row=require_project_access(con,pid,user)
            if not row or row['deleted_at']:
                raise HTTPException(404,'视频项目不存在或已删除')
            if row['revision'] != data.revision:
                raise HTTPException(409,'项目已被其他人更新，本地草稿已保留，请刷新后核对')
            require_engineering_access(con,row['engineering_id'],user,True)
            require_engineering_access(con,data.engineering_id,user,True)
            if row['engineering_id']!=data.engineering_id and (user['role']!='admin' or 'engineering.manage' not in user['permissions']):
                raise HTTPException(403,'移动项目需要工程管理权限')
            con.execute('UPDATE video_projects SET engineering_id=?,payload=?,legacy_imported=1,revision=revision+1,updated_at=? WHERE id=?',
                        (data.engineering_id,json.dumps(data.payload,ensure_ascii=False),now(),pid))
            con.execute('UPDATE generation_jobs SET engineering_id=? WHERE project_id=?',(data.engineering_id,pid))
            audit(con,user['id'],'project.updated',pid,{'engineering_id':data.engineering_id})
            engineering = engineering_exists(con,data.engineering_id)
            enqueue_status_change(con,pid,row['revision']+1,
                                  json.loads(row['payload']).get('status','草稿'),
                                  data.payload.get('status','草稿'),data.payload,engineering,user)
            return project_public(con.execute('SELECT * FROM video_projects WHERE id=?',(pid,)).fetchone())
