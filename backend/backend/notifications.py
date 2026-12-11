"""Transactional notification outbox shared by independently delivered channels."""
import asyncio
import logging
import os
import re
import time
import uuid

import httpx

from .database import db, now

log = logging.getLogger(__name__)


def configured():
    return bool(re.fullmatch(r'SCT[A-Za-z0-9_-]+', os.getenv('SERVERCHAN_SENDKEY', '')))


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
    if configured():
        con.execute('''INSERT OR IGNORE INTO notification_outbox
            (id,event_key,project_id,title,body,created_at) VALUES (?,?,?,?,?,?)''',
            (str(uuid.uuid4()), event_key, pid, title, body, now()))
    from .email_notifications import configured_settings, enqueue_email
    settings,_=configured_settings()
    if settings:
        enqueue_email(con,settings,event_key,pid,title,body)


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


async def deliver(client, item, sendkey=None):
    key = sendkey if sendkey is not None else os.getenv('SERVERCHAN_SENDKEY', '')
    status, error = 'failed', ''
    try:
        response = await client.post(f'https://sctapi.ftqq.com/{key}.send',
                                     data={'title': item['title'], 'desp': item['body']})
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
    from fastapi import Depends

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
