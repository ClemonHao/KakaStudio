"""Transactional notification outbox shared by independently delivered channels."""
import asyncio
import logging
import os
import re
import time
import uuid
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

import httpx

from .database import audit, db, now

log = logging.getLogger(__name__)

DELIVERY_LINK = "https://tightly-outgrow-tactics.ngrok-free.dev"
DELIVERY_TITLE = "卡卡工坊任务通知"
DELIVERY_BODY = f"队列中任务已完成，快去看看吧\n\n{DELIVERY_LINK}"

def is_delivery_broadcast(event_key):
    return event_key.startswith(("delivery-test:", "group:delivery-test:"))


def serverchan_endpoint(key):
    key = key.strip()
    max_key = re.fullmatch(r'scx-([1-9][0-9]{0,19})-[A-Za-z0-9_-]{1,480}', key)
    if max_key:
        return f'https://{max_key[1]}.max.ft07.com/{key}.send'
    if re.fullmatch(r'SCT[A-Za-z0-9_-]{1,509}', key):
        return f'https://sctapi.ftqq.com/{key}.send'
    return None


def configured():
    return serverchan_endpoint(os.getenv('SERVERCHAN_SENDKEY', '')) is not None


def enqueue_status_change(con, pid, revision, before, after, project, engineering, actor):
    if before == after:
        return
    # Same transaction as the project update: failed/rolled-back saves never notify.
    title = '卡卡工坊 · 项目状态更新'
    body = '\n\n'.join([
        f'项目：{project["name"]}', f'工程：{engineering["name"]}',
        f'状态：{before} → {after}', f'操作人：{actor["display_name"]}',
        f'时间（UTC）：{now()}', f'项目编号：{pid}',
    ])
    event_key=f'project.status:{pid}:{revision}'
    from .notification_groups import enqueue_engineering_groups
    if enqueue_engineering_groups(con,event_key,pid,dict(engineering).get('id',''),title,body):
        return
    enqueue_global_notifications(con,event_key,pid,title,body)


def enqueue_global_notifications(con,event_key,pid,title,body):
    count=0
    if configured():
        count+=con.execute('''INSERT OR IGNORE INTO notification_outbox
            (id,event_key,project_id,title,body,created_at) VALUES (?,?,?,?,?,?)''',
            (str(uuid.uuid4()), event_key, pid, title, body, now())).rowcount
    from .email_notifications import configured_settings, enqueue_email
    settings,_=configured_settings()
    if settings:
        count+=len(enqueue_email(con,settings,event_key,pid,title,body))
    return count


def claim_next(channel='serverchan'):
    stamp = time.time()
    with db(write=True) as con:
        # A dead sender might already have reached its provider. Do not blindly replay.
        con.execute("""UPDATE notification_outbox SET status='uncertain',
            last_error='发送服务中断，结果待核实' WHERE channel=? AND status='sending' AND lease_until<?""", (channel,stamp))
        row = con.execute("""SELECT * FROM notification_outbox
            WHERE channel=? AND status IN ('pending','retry') AND available_at<=?
            ORDER BY created_at,id LIMIT 1""", (channel,stamp)).fetchone()
        if not row:
            return None
        con.execute("""UPDATE notification_outbox SET status='sending',
            attempts=attempts+1,lease_until=? WHERE id=?""", (stamp + (300 if channel.endswith('email') else 60), row['id']))
        return {**dict(row), 'attempts': row['attempts'] + 1}


def finish(item, status, error='', *, retry_seconds=30, mock_message=None):
    import json
    with db(write=True) as con:
        result=con.execute('''UPDATE notification_outbox SET status=?,last_error=?,
            available_at=?,lease_until=0,sent_at=? WHERE id=? AND status='sending' AND attempts=?''',
            (status, error, time.time() + retry_seconds * item['attempts'],
             now() if status in ('sent','mock_sent') else None, item['id'],item['attempts']))
        if result.rowcount and mock_message is not None:
            table='notification_group_mock' if item.get('group_id') else 'notification_email_mock'
            con.execute('INSERT OR IGNORE INTO '+table+' VALUES (?,?,?)',
                        (item['id'],json.dumps(mock_message,ensure_ascii=False),now()))


def max_notification_body(body,url):
    if not url:
        return body
    parts=urlsplit(url)
    markers={'sc.button':'1','sc.style':'primary','sc.icon':'link'}
    query=[(k,v) for k,v in parse_qsl(parts.query,keep_blank_values=True) if k not in markers]
    target=parts._replace(query=urlencode([*query,*markers.items()])).geturl()
    target=quote(target,safe=":/?#[]@!$&'*+,;=%~")
    return f'{body}\n\n[打开卡卡工坊]({target})'


async def deliver(client, item, sendkey=None, max_button_url=None):
    key = sendkey if sendkey is not None else os.getenv('SERVERCHAN_SENDKEY', '')
    endpoint = serverchan_endpoint(key)
    if endpoint is None:
        await asyncio.to_thread(finish, item, 'failed', 'Server酱 SendKey 无效')
        return
    body=item['body']
    if key.strip().startswith('scx-'):
        if max_button_url is None:
            from .notification_group_config import ConfigurationUnavailable, load_document
            try:
                _,document,_=await asyncio.to_thread(load_document)
                max_button_url=document.max_button_url
            except ConfigurationUnavailable:
                max_button_url=''
        if is_delivery_broadcast(item.get('event_key','')):
            body=max_notification_body(body.removesuffix('\n\n'+DELIVERY_LINK),DELIVERY_LINK)
        else:
            body=max_notification_body(body,max_button_url)
    status, error = 'failed', ''
    try:
        response = await client.post(endpoint,
                                     data={'title': item['title'], 'desp': body})
        if response.status_code == 429:
            status = 'retry' if item['attempts'] < 3 else 'failed'
            error = '通知接口限流'
        elif response.status_code >= 500:
            status, error = 'uncertain', '通知接口异常，结果待核实'
        elif response.status_code != 200:
            error = f'通知接口 HTTP {response.status_code}'
        else:
            try:
                result = response.json()
            except ValueError:
                result = None
            if isinstance(result, dict) and type(result.get('code')) is int and result['code'] == 0:
                status = 'sent'
            elif isinstance(result, dict) and 'code' in result:
                error = 'Server酱未接受消息，请检查账号额度与通道配置'
            else:
                status, error = 'uncertain', '通知接口响应无法确认'
    except (httpx.ConnectError, httpx.ConnectTimeout):
        status = 'retry' if item['attempts'] < 3 else 'failed'
        error = '无法连接通知服务'
    except httpx.HTTPError:
        status, error = 'uncertain', '通知请求中断，结果待核实'
    # Never save raw exceptions/responses: the URL contains the secret.
    await asyncio.to_thread(finish, item, status, error)


async def notification_worker():
    # HTTPX request logging includes the secret-bearing URL; use a silent hook-free
    # client and suppress its INFO logger (the service does not use HTTP debug logs).
    logging.getLogger('httpx').setLevel(logging.WARNING)
    logging.getLogger('httpcore').setLevel(logging.WARNING)
    async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
        while True:
            try:
                if configured():
                    item = await asyncio.to_thread(claim_next)
                    if item:
                        await deliver(client, item)
            except Exception:
                log.warning('Server酱通知后台暂不可用，将稍后继续处理')
            try:
                from .email_notifications import process_email_once
                await process_email_once()
            except Exception:
                log.warning('邮件通知后台暂不可用，将稍后继续处理')
            try:
                from .notification_groups import process_group_once
                await process_group_once(client)
            except Exception:
                log.warning('分组通知后台暂不可用，将稍后继续处理')
            await asyncio.sleep(2)


def install_routes(app, require):
    from fastapi import Depends, HTTPException

    @app.post('/api/notifications/delivery-test', status_code=202, tags=['Notifications'])
    def delivery_test(user=Depends(require('outputs.download'))):
        from .notification_groups import enqueue_groups
        from .notification_group_config import ConfigurationUnavailable, load_document, people_mode

        title,body=DELIVERY_TITLE,DELIVERY_BODY
        with db(write=True) as con:
            recent=con.execute("""SELECT 1 FROM notification_batches
                WHERE event_key LIKE 'delivery-test:%'
                AND julianday(created_at) > julianday('now','-60 seconds') LIMIT 1""").fetchone()
            if recent:
                raise HTTPException(429,'测试通知每分钟最多发送一次，请稍后再试。')
            try:
                path,document,_=load_document()
            except ConfigurationUnavailable:
                raise HTTPException(503,'通知分组配置暂不可用，请联系管理员。') from None
            event='delivery-test:'+uuid.uuid4().hex
            result=enqueue_groups(con,path,[g for g in document.groups if g.id.startswith('person-')==people_mode()],
                                  event,'',title,body,strict=False,include_disabled=people_mode())
            deliveries=result['deliveries']
            skipped=sum(d['mode']=='unavailable' for d in deliveries)
            mock=sum(d['mode']=='mock' for d in deliveries)
            count=len(deliveries)-skipped
            if not people_mode():
                count+=enqueue_global_notifications(con,event,'',title,body)
            mock+=con.execute("SELECT COUNT(*) FROM notification_outbox WHERE event_key LIKE ? AND transport='mock'",
                              ('email:'+event+':%',)).fetchone()[0]
            if not count:
                raise HTTPException(409,'没有可用通知渠道，请联系管理员配置。')
            audit(con,user['id'],'notification.delivery_test',result['batch_id'],
                  {'queued':count,'mock':mock,'unavailable':skipped})
            return {'queued':count,'mock':mock,'unavailable':skipped}

    @app.get('/api/integrations/serverchan/status', tags=['Notifications'])
    def notification_status(user=Depends(require('system.manage'))):
        with db() as con:
            if user['role'] != 'admin':
                # Global integration diagnostics are not a route around project scope.
                return {'configured': configured(), 'counts': {}, 'items': []}
            counts = {r['status']: r['count'] for r in con.execute(
                "SELECT status,COUNT(*) AS count FROM notification_outbox WHERE channel='serverchan' GROUP BY status")}
            rows = con.execute('''SELECT id,project_id,title,status,attempts,last_error,created_at,sent_at
                FROM notification_outbox WHERE channel='serverchan' ORDER BY created_at DESC,id DESC LIMIT 20''').fetchall()
        return {'configured': configured(), 'counts': counts, 'items': [dict(r) for r in rows]}
