"""Group routing and independently claimed deliveries on the shared notification outbox."""
import asyncio
import hashlib
import json
import logging
from typing import Literal
import uuid
import yaml

from fastapi import Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .database import audit, db, now
from . import email_notifications as email
from .email_configuration import (ConfigurationConflict, ConfigurationUnavailable,
    config_path, parse_document, read_document)
from .notification_group_config import (GroupUpdate, InvalidGroupConfiguration,
    load_document, public_document, public_group, save_group, serverchan_destinations, dingtalk_credentials, people_mode,
    MaxButtonUpdate, save_max_button, change_person)

log=logging.getLogger(__name__)


class GroupUnavailable(ValueError):
    pass


class RequestConflict(ValueError):
    pass


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def email_settings(group,force_mock=False):
    if force_mock or group.mode=='mock':
        try:base=parse_document(read_document(config_path()))
        except (ConfigurationUnavailable,ValueError,yaml.YAMLError):base=email.EmailSettings()
        return email.EmailSettings(enabled=True,mode='mock',sender=base.sender or 'notifications@example.invalid',
            sender_name=base.sender_name,recipients=group.email_recipients,
            max_attempts=base.max_attempts,retry_seconds=base.retry_seconds)
    base,_=email.configured_settings()
    if not base:raise GroupUnavailable('group_email_unavailable')
    return base.model_copy(update={'recipients':group.email_recipients})


def destinations(path,group,channel,force_mock=False):
    if channel=='email':
        settings=email_settings(group,force_mock)
        return [{'target_id':digest(address),'recipient':address,'transport':settings.mode,
                 'route':settings.routing_id(),'settings':settings} for address in group.email_recipients]
    mock=force_mock or group.mode=='mock'
    if channel=='dingtalk':
        if mock:
            return [{'target_id':'mock-dingtalk','recipient':'钉钉群机器人','transport':'mock','route':''}]
        try:
            credentials=dingtalk_credentials(path,group)
        except (OSError,ValueError):
            raise GroupUnavailable('group_dingtalk_unavailable') from None
        return [{'target_id':digest(credentials['token']),'recipient':'钉钉群机器人',
                 'transport':'dingtalk','route':digest(credentials),'credentials':credentials}]
    try:keys=serverchan_destinations(path,group,channel)
    except (OSError,ValueError):
        if not mock:raise GroupUnavailable('group_'+channel+'_unavailable')
        keys=[]
    if not keys and not mock:raise GroupUnavailable('group_'+channel+'_unavailable')
    return [{'target_id':digest(key) if key else 'mock-'+channel,'recipient':f'Server酱接收端 {index+1}',
             'transport':'mock' if mock else ('serverchan_max' if key.startswith('scx-') else 'serverchan'),'route':digest(key),'key':key}
            for index,key in enumerate(keys or [''])]


def route_id(group,channel,target):
    return digest({'group_id':group.id,'group_mode':group.mode,'channel':channel,
                   'transport':target['transport'],'route':target['route'],'target':target['target_id']})


def batch_result(con,batch):
    rows=con.execute('SELECT id,group_id,channel,transport AS mode FROM notification_outbox WHERE batch_id=?',(batch,)).fetchall()
    return {'batch_id':batch,'notification_ids':[r['id'] for r in rows],
            'deliveries':[dict(r) for r in rows],'status':'accepted'}


def enqueue_groups(con,path,groups,event_key,project_id,title,body,force_mock=False,scenario='success',strict=True,include_disabled=False):
    payload_hash=digest({'group_ids':sorted(g.id for g in groups),'title':title,'body':body,
                         'force_mock':force_mock,'scenario':scenario})
    existing=con.execute('SELECT * FROM notification_batches WHERE event_key=?',(event_key,)).fetchone()
    if existing:
        if strict and existing['payload_hash']!=payload_hash:raise RequestConflict()
        return batch_result(con,existing['id'])
    planned=[]
    for group in groups:
        if not group.enabled and not include_disabled:
            if strict:raise GroupUnavailable('group_disabled')
            continue
        for channel in group.channels:
            try:targets=destinations(path,group,channel,force_mock)
            except GroupUnavailable as error:
                if strict:raise
                planned.append((group,channel,{'target_id':'unavailable','recipient':'','transport':'unavailable','route':''},str(error)))
                continue
            for target in targets:planned.append((group,channel,target,''))
    batch=uuid.uuid4().hex
    con.execute('INSERT INTO notification_batches VALUES (?,?,?,?)',(batch,event_key,payload_hash,now()))
    for group,channel,target,error in planned:
        identifier=uuid.uuid4().hex
        key='group:'+event_key+':'+group.id+':'+channel+':'+target['target_id']
        con.execute('''INSERT INTO notification_outbox
            (id,event_key,project_id,title,body,status,last_error,created_at,channel,recipient,transport,config_id,
             mock_scenario,group_id,group_name,batch_id,target_id,force_mock)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (identifier,key,project_id,title,body,'failed' if error else 'pending',error,now(),'group_'+channel,
             target['recipient'],target['transport'],route_id(group,channel,target),scenario,group.id,group.name,
             batch,target['target_id'],int(force_mock)))
    return batch_result(con,batch)


def enqueue_engineering_groups(con,event_key,project_id,engineering_id,title,body):
    if people_mode():
        return True  # Demo mode sends only on explicit requests.
    # Existing batches remain authoritative if a file changes during a retry.
    if con.execute('SELECT 1 FROM notification_batches WHERE event_key=?',(event_key,)).fetchone():return True
    try:path,document,_=load_document()
    except ConfigurationUnavailable:
        log.warning('分组通知配置不可用，已停止自动路由以避免误发')
        return True
    groups=[group for group in document.groups if engineering_id in group.engineering_ids]
    if not groups:return False
    enqueue_groups(con,path,groups,event_key,project_id,title,body,strict=False)
    return True


async def process_group_channel(client,channel):
    from .notifications import claim_next, finish, deliver, max_notification_body, is_delivery_broadcast, DELIVERY_LINK
    item=await asyncio.to_thread(claim_next,'group_'+channel)
    if not item:return False
    try:
        path,document,_=await asyncio.to_thread(load_document)
        group=next((g for g in document.groups if g.id==item['group_id']),None)
        destination_channel='mobile' if channel=='wechat' and item['transport']=='serverchan_max' else channel
        if not group or group.id.startswith('person-')!=people_mode() or (not group.enabled and not (people_mode() and is_delivery_broadcast(item['event_key']))) or destination_channel not in group.channels:
            await asyncio.to_thread(finish,item,'failed','group_disabled_or_channel_removed');return True
        targets=await asyncio.to_thread(destinations,path,group,destination_channel,bool(item['force_mock']))
        target=next((t for t in targets if t['target_id']==item['target_id']),None)
        if not target or target['transport']!=item['transport'] or route_id(group,channel,target)!=item['config_id']:
            await asyncio.to_thread(finish,item,'failed','group_configuration_changed');return True
    except (ConfigurationUnavailable,GroupUnavailable):
        await asyncio.to_thread(finish,item,'failed','group_channel_unavailable');return True
    if channel=='email':
        # Retain the public outbox identity, but delegate to the existing sender's
        # route check, MIME builder, failure classification and mock capture.
        delivery={**item,'config_id':target['settings'].routing_id()}
        await asyncio.to_thread(email.deliver_email,target['settings'],delivery)
    elif item['transport']=='mock':
        scenario=item['mock_scenario']
        if scenario=='uncertain':status,error='uncertain','mock_submission_unconfirmed'
        elif scenario=='fail_always' or (scenario=='fail_once' and item['attempts']==1):
            status,error=('retry' if item['attempts']<3 else 'failed'),'mock_connection_failure'
        else:status,error='mock_sent',''
        preview=item['body']
        if channel=='mobile':
            preview=(max_notification_body(preview.removesuffix('\n\n'+DELIVERY_LINK),DELIVERY_LINK)
                     if is_delivery_broadcast(item['event_key']) else max_notification_body(preview,document.max_button_url))
        capture={'mock':True,'channel':channel,'title':item['title'],'body':preview,
                 'recipient':item['recipient']} if status=='mock_sent' else None
        await asyncio.to_thread(finish,item,status,error,mock_message=capture)
    elif channel=='dingtalk':
        from .dingtalk_notifications import deliver_dingtalk
        status,error=await deliver_dingtalk(client,item,target['credentials'])
        await asyncio.to_thread(finish,item,status,error)
    else:await deliver(client,item,sendkey=target['key'],max_button_url=document.max_button_url)
    return True


async def process_group_once(client):
    # Isolate providers, so one failed channel cannot starve the other.
    for channel in ('email','wechat','mobile','dingtalk'):
        try:await process_group_channel(client,channel)
        except Exception:log.warning('分组通知通道暂不可用，将稍后继续处理（%s）',channel)


class GroupSend(BaseModel):
    model_config=ConfigDict(extra='forbid',hide_input_in_errors=True)
    group_ids:list[str]=Field(min_length=1,max_length=50)
    title:str=Field(min_length=1,max_length=32)
    body:str=Field(min_length=1,max_length=20000)
    idempotency_key:str=Field(min_length=8,max_length=128)
    config_revision:str=Field(pattern=r'^[a-f0-9]{64}$')
    force_mock:bool=False
    mock_scenario:Literal['success','fail_once','fail_always','uncertain']='success'

    @field_validator('title')
    @classmethod
    def title_line(cls,value):
        if not value.strip() or any(ord(c)<32 or ord(c)==127 for c in value):raise ValueError('Invalid title')
        return value.strip()


class PersonEnabled(BaseModel):
    model_config=ConfigDict(extra='forbid')
    revision:str=Field(pattern=r'^[a-f0-9]{64}$')
    enabled:bool=Field(strict=True)


def install_routes(app,require):
    def admin(user=Depends(require('system.manage'))):
        if user['role']!='admin':raise HTTPException(403,'分组通知仅向管理员开放')
        return user

    @app.get('/api/notification-groups',tags=['Notifications'])
    def list_groups(_=Depends(admin)):
        try:return public_document()
        except (ConfigurationUnavailable,OSError):raise HTTPException(503,'通知分组配置不可读取，请检查外部文件')

    @app.put('/api/notification-groups/max-button',tags=['Notifications'])
    async def update_max_button(request:Request,user=Depends(admin)):
        try:
            data=MaxButtonUpdate.model_validate(await request.json())
            result=await asyncio.to_thread(save_max_button,data)
        except ConfigurationConflict:
            raise HTTPException(409,'通知配置已更新，请重新加载后再保存') from None
        except ConfigurationUnavailable:
            raise HTTPException(503,'外部通知配置不可写入') from None
        except (ValueError,TypeError):
            raise HTTPException(422,'请填写有效的 HTTPS 地址，或留空关闭按钮') from None
        with db(write=True) as con:
            audit(con,user['id'],'notification.max_button_saved',None,{'enabled':bool(result['url'])})
        return result

    async def update_group(request,user,group_id=None):
        try:data=GroupUpdate.model_validate(await request.json())
        except (ValueError,TypeError):raise HTTPException(422,'分组配置无效，请检查必填项和接收配置')
        def save():
            with db() as con:
                if any(not con.execute('SELECT 1 FROM engineering_projects WHERE id=?',(eid,)).fetchone() for eid in data.engineering_ids):
                    raise HTTPException(422,'自动通知绑定的工程不存在')
            return save_group(data,group_id)
        try:result=await asyncio.to_thread(save)
        except ConfigurationConflict:raise HTTPException(409,'分组配置已更新，请重新加载后再保存')
        except (InvalidGroupConfiguration,ValueError):raise HTTPException(422,'通知配置无效，请检查姓名、邮箱和各渠道密钥')
        except KeyError:raise HTTPException(404,'通知分组不存在')
        except ConfigurationUnavailable:raise HTTPException(503,'通知分组配置不可写入，请检查外部文件权限')
        with db(write=True) as con:
            audit(con,user['id'],'notification.group_saved',result['group']['id'],{
                'channels':result['group']['channels'],'mode':result['group']['mode'],
                'enabled':result['group']['enabled'],'engineering_ids':result['group']['engineering_ids']})
        return result

    @app.patch('/api/notification-people/{person_id}',tags=['Notifications'])
    def set_person_enabled(person_id:str,data:PersonEnabled,user=Depends(admin)):
        return mutate_person(person_id,data.revision,data.enabled,user)

    @app.delete('/api/notification-people/{person_id}',tags=['Notifications'])
    def delete_person(person_id:str,revision:str,user=Depends(admin)):
        return mutate_person(person_id,revision,None,user)

    def mutate_person(person_id,stamp,enabled,user):
        try:
            result=change_person(person_id,stamp,enabled)
        except ConfigurationConflict:
            raise HTTPException(409,'配置已更新，请重新加载后再操作') from None
        except ConfigurationUnavailable:
            raise HTTPException(503,'通知配置不可写入') from None
        except KeyError:
            raise HTTPException(404,'收件人不存在') from None
        with db(write=True) as con:
            audit(con,user['id'],'notification.person_deleted' if enabled is None else 'notification.person_toggled',
                  person_id,{'enabled':enabled})
        return result

    @app.post('/api/notification-groups',status_code=201,tags=['Notifications'])
    async def create_group(request:Request,user=Depends(admin)):
        return await update_group(request,user)

    @app.put('/api/notification-groups/{group_id}',tags=['Notifications'])
    async def edit_group(group_id:str,request:Request,user=Depends(admin)):
        return await update_group(request,user,group_id)

    @app.post('/api/notifications/send',status_code=202,tags=['Notifications'])
    def send_notification(data:GroupSend,user=Depends(admin)):
        ids=list(dict.fromkeys(data.group_ids))
        event='manual:'+user['id']+':'+data.idempotency_key
        with db(write=True) as con:
            existing=con.execute('SELECT * FROM notification_batches WHERE event_key=?',(event,)).fetchone()
            if existing:
                expected=digest({'group_ids':sorted(ids),'title':data.title,'body':data.body,
                                 'force_mock':data.force_mock,'scenario':data.mock_scenario})
                if existing['payload_hash']!=expected:raise HTTPException(409,'幂等键已用于另一条通知')
                return batch_result(con,existing['id'])
            try:path,document,stamp=load_document()
            except ConfigurationUnavailable:raise HTTPException(503,'通知分组配置不可读取')
            if stamp!=data.config_revision:raise HTTPException(409,'分组配置已更新，请重新加载后再发送')
            selected={g.id:g for g in document.groups if g.id.startswith('person-')==people_mode()}
            if any(identifier not in selected for identifier in ids):raise HTTPException(404,'通知分组不存在')
            groups=[selected[identifier] for identifier in ids]
            if data.mock_scenario!='success' and not data.force_mock and any(g.mode!='mock' for g in groups):
                raise HTTPException(422,'失败模拟场景仅支持 Mock 发送')
            try:result=enqueue_groups(con,path,groups,event,'',data.title,data.body,data.force_mock,data.mock_scenario)
            except GroupUnavailable:raise HTTPException(503,'所选收件人已暂停，或通知渠道尚未配置完整')
            audit(con,user['id'],'notification.group_send',result['batch_id'],{'group_ids':ids,
                'force_mock':data.force_mock,'delivery_count':len(result['notification_ids'])})
            return result

    @app.get('/api/notifications/records',tags=['Notifications'])
    def records(group_id:str='',channel:Literal['all','email','wechat','mobile','dingtalk']='all',
                status:Literal['all','pending','sending','retry','sent','mock_sent','failed','uncertain']='all',
                offset:int=Query(default=0,ge=0,le=1000000),limit:int=Query(default=20,ge=1,le=100),_=Depends(admin)):
        where="group_id LIKE 'person-%'" if people_mode() else "group_id!='' AND group_id NOT LIKE 'person-%'";args=[]
        if group_id:where+=' AND group_id=?';args.append(group_id)
        if channel!='all':where+=' AND channel=?';args.append('group_'+channel)
        if status!='all':where+=' AND status=?';args.append(status)
        with db() as con:
            total=con.execute('SELECT COUNT(*) FROM notification_outbox WHERE '+where,args).fetchone()[0]
            rows=con.execute('''SELECT id,group_id,group_name,batch_id,project_id,channel,title,recipient,
                transport AS mode,status,attempts,last_error,created_at,sent_at FROM notification_outbox WHERE '''+
                where+' ORDER BY created_at DESC,id DESC LIMIT ? OFFSET ?',[*args,limit,offset]).fetchall()
        return {'items':[dict(row) for row in rows],'total':total,'offset':offset,'limit':limit}

    @app.get('/api/notifications/mock/messages',tags=['Notifications'])
    def mock_messages(group_id:str='',_=Depends(admin)):
        with db() as con:
            rows=con.execute('''SELECT mock.*,outbox.group_id,outbox.group_name,outbox.channel
                FROM notification_group_mock AS mock JOIN notification_outbox AS outbox ON outbox.id=mock.notification_id
                WHERE (?='' OR outbox.group_id=?) ORDER BY mock.created_at DESC,mock.notification_id DESC LIMIT 20''',
                (group_id,group_id)).fetchall()
        return {'mock':True,'items':[{**json.loads(row['message']),'notification_id':row['notification_id'],
            'created_at':row['created_at'],'group_id':row['group_id'],'group_name':row['group_name'],
            'channel':row['channel'].removeprefix('group_')} for row in rows]}
