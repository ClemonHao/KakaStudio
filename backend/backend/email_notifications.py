"""Fixed-recipient email transport and explicit, network-free mock delivery."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from email.headerregistry import Address
from email.errors import HeaderParseError
from email.message import EmailMessage
from email.utils import format_datetime
import hashlib
import json
import os
from pathlib import Path
import re
import smtplib
import ssl
from typing import Literal
import uuid

from fastapi import Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
import yaml
from .database import audit, db, now

DEFAULT_SENDER_NAME = '卡卡工坊通知'


class EmailConfigurationError(ValueError):
    pass


def mailbox(value):
    if not isinstance(value,str) or not value.isascii() or len(value)>254 or any(ord(c)<33 or ord(c)==127 for c in value):
        raise ValueError('Expected a plain ASCII email address')
    try:
        address=Address(addr_spec=value)
    except (HeaderParseError,IndexError) as error:
        raise ValueError('Invalid email address') from error
    if not address.username or not address.domain or address.addr_spec!=value:
        raise ValueError('Expected a plain email address without a display name')
    if any(not re.fullmatch(r'[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?',part) for part in address.domain.split('.')):
        raise ValueError('Invalid email domain')
    return address.username+'@'+address.domain.lower()


class EmailSettings(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    enabled:bool=False
    mode:Literal['smtp','mock']='smtp'
    sender:str|None=None
    sender_name:str=Field(default=DEFAULT_SENDER_NAME,max_length=100)
    recipients:list[str]=Field(default_factory=list,max_length=20)
    smtp_host:str|None=Field(default=None,max_length=253)
    smtp_port:int=Field(default=587,ge=1,le=65535)
    security:Literal['starttls','ssl']='starttls'
    username:str|None=Field(default=None,max_length=320)
    password_env:str|None=Field(default=None,pattern=r'^[A-Za-z_][A-Za-z0-9_]*$')
    password_file:Path|None=None
    timeout_seconds:float=Field(default=10,ge=1,le=15)
    max_attempts:int=Field(default=3,ge=1,le=10)
    retry_seconds:float=Field(default=30,ge=.1,le=3600)

    @field_validator('sender')
    @classmethod
    def valid_sender(cls,value):return mailbox(value) if value is not None else value

    @field_validator('sender_name',mode='before')
    @classmethod
    def valid_sender_name(cls,value):
        if value is None:return DEFAULT_SENDER_NAME
        if not isinstance(value,str) or any(ord(c)<32 or ord(c)==127 for c in value):
            raise ValueError('Invalid sender display name')
        return value.strip() or DEFAULT_SENDER_NAME

    @field_validator('recipients')
    @classmethod
    def valid_recipients(cls,value):return list(dict.fromkeys(mailbox(v) for v in value))

    @field_validator('smtp_host','username')
    @classmethod
    def clean_text(cls,value):
        if value is not None and (not value.strip() or any(ord(c)<32 for c in value)):
            raise ValueError('Invalid SMTP setting')
        return value

    @model_validator(mode='after')
    def ready(self):
        if self.password_env and self.password_file:raise ValueError('Use one password source')
        if self.enabled:
            if not self.sender or not self.recipients:raise ValueError('Sender and fixed recipients required')
            if self.mode=='smtp':
                if not self.smtp_host:raise ValueError('SMTP host required')
                if bool(self.username)!=bool(self.password_env or self.password_file):
                    raise ValueError('Username and password source must be configured together')
        return self

    def password(self):
        if self.password_env:value=os.getenv(self.password_env,'')
        elif self.password_file:
            if self.password_file.stat().st_size>4096:raise EmailConfigurationError('email_password_unavailable')
            value=self.password_file.read_text(encoding='utf-8-sig').rstrip('\r\n')
        else:return None
        if not value or len(value)>4096:raise EmailConfigurationError('email_password_unavailable')
        return value

    def routing_id(self):
        # Secret rotation is allowed, but queued mock mail must never become real mail.
        # The display name is presentation only: leave it out to retain existing
        # queue fingerprints and apply the current name when a message is sent.
        routing={name:getattr(self,name) for name in ('mode','sender','smtp_host','smtp_port','security','username')}
        return hashlib.sha256(json.dumps(routing,sort_keys=True).encode()).hexdigest()


def configured_settings():
    config,error,_=configured_snapshot()
    return config,error


def configured_snapshot():
    from .email_configuration import config_path, read_document, parse_document, resolved_settings, revision, ConfigurationUnavailable
    try:
        file=config_path()
        raw=read_document(file)
        config=resolved_settings(file,parse_document(raw))
        if not config.enabled:return None,None,revision(raw)
        if config.mode=='smtp':config.password()
        return config,None,revision(raw)
    except (OSError,ValueError,yaml.YAMLError,ConfigurationUnavailable):
        return None,'email_configuration_unavailable',None


def enqueue_email(con,config,event_key,project_id,title,body,scenario='success'):
    ids=[]
    for recipient in config.recipients:
        key='email:'+event_key+':'+hashlib.sha256(recipient.encode()).hexdigest()
        con.execute('''INSERT OR IGNORE INTO notification_outbox
            (id,event_key,project_id,title,body,created_at,channel,recipient,transport,config_id,mock_scenario)
            VALUES (?,?,?,?,?,?,'email',?,?,?,?)''',
            (str(uuid.uuid4()),key,project_id,title,body,now(),recipient,config.mode,config.routing_id(),scenario))
        row=con.execute('SELECT id,mock_scenario FROM notification_outbox WHERE event_key=?',(key,)).fetchone()
        # A repeated business event can contain a newly formatted timestamp. Keep
        # the original payload; only the explicit test scenario must match.
        if row['mock_scenario']!=scenario:
            raise ValueError('Idempotency key reused with a different test scenario')
        ids.append(row['id'])
    return ids


def message_for(config,item):
    message=EmailMessage()
    message['From']=Address(display_name=config.sender_name,addr_spec=config.sender)
    message['To']=item['recipient'];message['Subject']=item['title']
    message['Message-ID']='<'+item['id']+'@notifications.kaka-studio.invalid>'
    message['Date']=format_datetime(datetime.now(timezone.utc))
    message.set_content(item['body'])
    return message


def transient(config,item,error):
    return ('retry' if item['attempts']<config.max_attempts else 'failed'),error


def response_failure(config,item,code,category):
    error=f'{category}_{code}' if isinstance(code,int) else category
    return transient(config,item,error) if isinstance(code,int) and 400<=code<500 else ('failed',error)


def send_smtp(config,item):
    client=None;phase='connect'
    try:
        message=message_for(config,item);context=ssl.create_default_context()
        if config.security=='ssl':
            client=smtplib.SMTP_SSL(config.smtp_host,config.smtp_port,timeout=config.timeout_seconds,context=context)
        else:
            client=smtplib.SMTP(config.smtp_host,config.smtp_port,timeout=config.timeout_seconds)
            phase='tls';client.ehlo_or_helo_if_needed();client.starttls(context=context)
            code,detail=client.ehlo()
            if code!=250:raise smtplib.SMTPHeloError(code,detail)
        if config.username:
            phase='auth';client.login(config.username,config.password())
        phase='data'
        refused=client.send_message(message,from_addr=config.sender,to_addrs=[item['recipient']])
        if refused:return response_failure(config,item,next(iter(refused.values()))[0],'email_recipient_rejected')
        return 'sent',''
    except smtplib.SMTPRecipientsRefused as error:
        code=next(iter(error.recipients.values()))[0] if error.recipients else None
        return response_failure(config,item,code,'email_recipient_rejected')
    except smtplib.SMTPAuthenticationError as error:
        return response_failure(config,item,error.smtp_code,'email_authentication_rejected')
    except smtplib.SMTPResponseException as error:
        return response_failure(config,item,error.smtp_code,'email_smtp_rejected')
    except (ssl.SSLCertVerificationError,smtplib.SMTPNotSupportedError):
        return 'failed','email_tls_or_auth_not_supported'
    except (EmailConfigurationError,ValueError):return 'failed','email_configuration_unavailable'
    except (OSError,smtplib.SMTPException):
        return ('uncertain','email_submission_unconfirmed') if phase=='data' else transient(config,item,'email_connection_unavailable')
    except Exception:
        return ('uncertain','email_submission_unconfirmed') if phase=='data' else ('failed','email_transport_error')
    finally:
        if client:
            # Close without QUIT: a disconnect after DATA acceptance must not trigger a retry.
            try:client.close()
            except (OSError,smtplib.SMTPException):pass


def deliver_email(config,item):
    from .notifications import finish
    if item['transport']!=config.mode or item['config_id']!=config.routing_id():
        finish(item,'failed','email_configuration_changed');return
    if item['recipient'] not in config.recipients:
        finish(item,'failed','email_recipient_removed');return
    if config.mode=='mock':
        scenario=item['mock_scenario']
        if scenario=='uncertain':status,error='uncertain','mock_submission_unconfirmed'
        elif scenario=='fail_always' or (scenario=='fail_once' and item['attempts']==1):
            status,error=transient(config,item,'mock_connection_failure')
        else:status,error='mock_sent',''
        capture=None
        if status=='mock_sent':
            message=message_for(config,item)
            capture={'subject':str(message['Subject']),'sender':str(message['From']),'recipient':item['recipient'],
                     'sender_name':config.sender_name,'sender_address':config.sender,
                     'message_id':str(message['Message-ID']),'body':message.get_content(),'mock':True}
        finish(item,status,error,retry_seconds=config.retry_seconds,mock_message=capture)
    else:
        status,error=send_smtp(config,item)
        finish(item,status,error,retry_seconds=config.retry_seconds)


async def process_email_once():
    config,_=await asyncio.to_thread(configured_settings)
    if not config:return False
    from .notifications import claim_next
    item=await asyncio.to_thread(claim_next,'email')
    if not item:return False
    await asyncio.to_thread(deliver_email,config,item)
    return True


class EmailTest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    idempotency_key:str=Field(min_length=8,max_length=128)
    mock_scenario:Literal['success','fail_once','fail_always','uncertain']='success'
    config_revision:str|None=Field(default=None,pattern=r'^[a-f0-9]{64}$')


def install_routes(app,require):
    def admin(user=Depends(require('system.manage'))):
        if user['role']!='admin':raise HTTPException(403,'邮件通知管理仅向管理员开放')
        return user

    @app.get('/api/integrations/email/config',tags=['Notifications'])
    def email_config(_=Depends(admin)):
        from .email_configuration import public_configuration, ConfigurationUnavailable
        try:return public_configuration()
        except (ConfigurationUnavailable,OSError):raise HTTPException(503,'邮件配置文件不可读取，请检查服务器部署设置')

    @app.put('/api/integrations/email/config',tags=['Notifications'])
    async def update_email_config(request:Request,user=Depends(admin)):
        from .email_configuration import (EmailConfigurationUpdate,save_configuration,
            ConfigurationConflict,ConfigurationUnavailable,InvalidEmailConfiguration)
        # Do not reflect Pydantic's input values into validation errors: they may
        # contain the administrator's newly entered SMTP password.
        try:data=EmailConfigurationUpdate.model_validate(await request.json())
        except (ValueError,TypeError):raise HTTPException(422,'邮件配置无效，请检查邮箱、必填项和端口范围')
        try:result=await asyncio.to_thread(save_configuration,data)
        except ConfigurationConflict:raise HTTPException(409,'配置已被其他管理员更新，请重新加载后再保存')
        except InvalidEmailConfiguration:raise HTTPException(422,'邮件配置无效，请检查邮箱、SMTP 账号和密码来源')
        except ConfigurationUnavailable:raise HTTPException(503,'邮件配置文件不可写入，请检查挂载方式与文件权限')
        def record_change():
            with db(write=True) as con:
                audit(con,user['id'],'notification.email_config',detail={
                    'enabled':result['settings']['enabled'],'mode':result['settings']['mode'],
                    'recipient_count':len(result['settings']['recipients']),
                    'password_changed':bool((data.password and data.password.get_secret_value()) or data.clear_password)})
        await asyncio.to_thread(record_change)
        return result

    @app.get('/api/integrations/email/records',tags=['Notifications'])
    def email_records(status:Literal['all','pending','sending','retry','sent','mock_sent','failed','uncertain']='all',
                      mode:Literal['all','smtp','mock']='all',offset:int=Query(default=0,ge=0,le=1000000),
                      limit:int=Query(default=20,ge=1,le=100),_=Depends(admin)):
        where="channel='email'";parameters=[]
        if status!='all':where+=' AND status=?';parameters.append(status)
        if mode!='all':where+=' AND transport=?';parameters.append(mode)
        with db() as con:
            total=con.execute('SELECT COUNT(*) FROM notification_outbox WHERE '+where,parameters).fetchone()[0]
            rows=con.execute('''SELECT id,project_id,title,recipient,status,attempts,last_error,created_at,sent_at,
                transport AS mode FROM notification_outbox WHERE '''+where+
                ' ORDER BY created_at DESC,id DESC LIMIT ? OFFSET ?',[*parameters,limit,offset]).fetchall()
        return {'items':[dict(row) for row in rows],'total':total,'offset':offset,'limit':limit}

    @app.get('/api/integrations/email/status',tags=['Notifications'])
    def email_status(_=Depends(admin)):
        config,error=configured_settings()
        with db() as con:
            counts={r['status']:r['count'] for r in con.execute(
                "SELECT status,COUNT(*) AS count FROM notification_outbox WHERE channel='email' GROUP BY status")}
            rows=con.execute('''SELECT id,project_id,title,status,attempts,last_error,created_at,sent_at,transport AS mode
                FROM notification_outbox WHERE channel='email' ORDER BY created_at DESC,id DESC LIMIT 20''').fetchall()
        return {'configured':bool(config),'error_code':error,'mode':config.mode if config else None,
                'recipient_count':len(config.recipients) if config else 0,'counts':counts,'items':[dict(row) for row in rows]}

    @app.post('/api/integrations/email/test',status_code=202,tags=['Notifications'])
    def test_email(data:EmailTest,user=Depends(admin)):
        config,error,revision=configured_snapshot()
        if not config:raise HTTPException(503,error or '邮件通知未启用')
        if data.config_revision is not None and data.config_revision!=revision:
            raise HTTPException(409,'配置已更新，请重新加载配置后再测试')
        if config.mode!='mock' and data.mock_scenario!='success':
            raise HTTPException(422,'Mock 场景仅可在外部配置 mode: mock 时使用')
        key='test:'+user['id']+':'+data.idempotency_key
        with db(write=True) as con:
            try:ids=enqueue_email(con,config,key,'','卡卡工坊 · 邮件通知测试',
                '这是一封卡卡工坊固定收件人通知测试邮件。',data.mock_scenario)
            except ValueError:raise HTTPException(409,'幂等键已用于不同的测试场景')
            audit(con,user['id'],'notification.email_test',detail={'mode':config.mode,'notification_ids':ids})
        return {'notification_ids':ids,'mode':config.mode,'status':'accepted'}

    @app.get('/api/integrations/email/mock/messages',tags=['Notifications'])
    def mock_messages(_=Depends(admin)):
        config,_=configured_settings()
        if not config or config.mode!='mock':raise HTTPException(404,'Mock 邮件接口未启用')
        with db() as con:
            rows=con.execute('''SELECT notification_id,message,created_at FROM notification_email_mock
                ORDER BY created_at DESC,notification_id DESC LIMIT 20''').fetchall()
        return {'mock':True,'items':[{'notification_id':r['notification_id'],'created_at':r['created_at'],
                                     **json.loads(r['message'])} for r in rows]}
