"""Kaka Studio local backend: durable account approvals, RBAC and generation contracts."""
import json
import logging
import os
import re
import secrets
import sqlite3
import time
import uuid
import asyncio
from contextlib import asynccontextmanager
from typing import Literal
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .database import ROOT, ROLES, PERMISSIONS, audit, db, fingerprint, initialize, now, password_hash, password_matches, public_user, role_catalog
from .comfy import ComfyHTTPAdapter, WORKFLOWS
from .notifications import notification_worker, install_routes as install_notification_routes
from .access import visible_engineering_ids, require_engineering_access, require_project_access

SURFACE = os.getenv('KAKA_SURFACE', 'user')
COOKIE = {'admin': 'kaka_admin_session', 'gpu': 'kaka_gpu_session'}.get(SURFACE, 'kaka_user_session')
SESSION_SECONDS = 12 * 3600
DUMMY_PASSWORD_HASH = password_hash('not-a-real-password')
FRONTEND_ROOT=Path(os.getenv('KAKA_FRONTEND_ROOT',str(ROOT.parent/'frontend/dist'))).resolve()
GPU_MODULE_ROOT=Path(os.getenv('KAKA_GPU_MODULE_ROOT',str(ROOT/'gpu-manager'))).resolve()
STATIC_ROOT=GPU_MODULE_ROOT/'web' if SURFACE=='gpu' else FRONTEND_ROOT

@asynccontextmanager
async def lifespan(app):
    initialize()
    if SURFACE=='gpu':
        await app.state.agent_hub.start()
    worker = asyncio.create_task(notification_worker()) if SURFACE != 'gpu' else None
    gpu_task = asyncio.create_task(app.state.gpu_console.poll()) if SURFACE == 'gpu' else None
    async def dispatch_agents():
        while True:
            try:await app.state.agent_hub.tick()
            except Exception as error:
                logging.getLogger(__name__).warning("Agent dispatch cycle failed (%s)",type(error).__name__)
            await asyncio.sleep(1)
    hub_task=asyncio.create_task(dispatch_agents()) if SURFACE=='gpu' else None
    try:
        yield
    finally:
        for task in (worker, gpu_task, hub_task):
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        if SURFACE=='gpu':
            await app.state.agent_hub.close()

app = FastAPI(title='Kaka Studio API', version='0.1.0', lifespan=lifespan,
              docs_url='/api/docs', redoc_url=None, openapi_url='/api/openapi.json')

@app.middleware('http')
async def request_policy(request, call_next):
    if SURFACE == 'gpu':
        allowed = {'/', '/index.html', '/gpu.html', '/gpu.css', '/gpu.js', '/favicon.ico', '/api/health',
                   '/api/auth/login', '/api/auth/me', '/api/auth/logout', '/api/auth/password'}
        if request.url.path not in allowed and not request.url.path.startswith(('/api/gpu/', '/assets/kaka-')):
            return JSONResponse({'detail': '此端口仅提供 GPU 控制台'}, status_code=404)
    if SURFACE == 'user' and (request.url.path == '/admin.html' or request.url.path == '/api/users' or request.url.path.startswith('/api/users/') or request.url.path == '/api/audit'):
        return JSONResponse({'detail': '管理功能请使用独立管理端口'}, status_code=404)
    if SURFACE == 'admin' and request.url.path == '/api/auth/applications':
        return JSONResponse({'detail': '请在创作工作台申请账号'}, status_code=404)
    if request.url.path.startswith('/api/'):
        length = request.headers.get('content-length', '')
        size_limit=1024**3 if SURFACE=='gpu' and request.method=='PUT' and request.url.path.startswith('/api/gpu/agents/artifacts/') else 65536
        if length and (not length.isdigit() or int(length) > size_limit):
            return JSONResponse({'detail': '请求过大'}, status_code=413)
        if request.method not in ('GET', 'HEAD', 'OPTIONS'):
            origin = request.headers.get('origin')
            expected = f'{request.url.scheme}://{request.headers.get("host", "")}'
            if origin and origin != expected:
                return JSONResponse({'detail': '不允许跨站请求'}, status_code=403)
            if request.headers.get('sec-fetch-site') == 'cross-site':
                return JSONResponse({'detail': '不允许跨站请求'}, status_code=403)
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'same-origin'
    # The local director is the sole embeddable document; keep other pages protected.
    director_document = request.url.path == '/director/index.html'
    response.headers['X-Frame-Options'] = 'SAMEORIGIN' if director_document else 'DENY'
    if director_document:
        response.headers['Content-Security-Policy'] = "frame-ancestors 'self'"
    response.headers['Cache-Control'] = 'no-store' if request.url.path.startswith('/api/') else 'no-cache'
    return response

class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid')

class Application(StrictModel):
    username: str = Field(pattern=r'^[a-zA-Z0-9_.-]{3,40}$')
    display_name: str = Field(min_length=1, max_length=60)
    password: str = Field(min_length=10, max_length=128)
    reason: str = Field(min_length=2, max_length=500)

    @field_validator('password', mode='before')
    @classmethod
    def no_password_trim(cls, value):
        if not isinstance(value, str) or value != value.strip():
            raise ValueError('密码首尾不能包含空格')
        return value

class Login(StrictModel):
    username: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=128)

class UserChange(StrictModel):
    revision: int = Field(ge=1)
    display_name: str = Field(min_length=1, max_length=60)
    status: Literal['active', 'rejected', 'disabled']
    role: Literal['viewer', 'operator', 'reviewer', 'lead', 'admin']
    permissions: list[str] | None = Field(default=None, max_length=30)
    admin_note: str = Field(default='', max_length=500)

    @field_validator('permissions')
    @classmethod
    def known_permissions(cls, value):
        if value is not None and (len(value) != len(set(value)) or any(p not in PERMISSIONS for p in value)):
            raise ValueError('未知或重复的权限')
        return value

class PasswordChange(StrictModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=10, max_length=128)

class RolePermissionChange(StrictModel):
    revision: int = Field(ge=1)
    permission: str
    enabled: bool = Field(strict=True)

    @field_validator('permission')
    @classmethod
    def valid_permission(cls,value):
        if value not in PERMISSIONS:raise ValueError('未知权限')
        return value

class GenerateParameters(StrictModel):
    prompt: str = Field(min_length=1, max_length=4000)
    steps: int = Field(default=50, ge=1, le=100)
    seed: int = Field(default_factory=lambda: secrets.randbelow(2**32), ge=0, le=9007199254740991)
    duration_seconds: int = Field(default=10, ge=1, le=10)
    shot_index: int | None = Field(default=None, ge=0, le=9999)

class JobCreate(StrictModel):
    engineering_id: str | None = Field(default=None, max_length=100)
    project_id: str = Field(min_length=1, max_length=100)
    workflow_id: Literal['ref2va-v1'] = 'ref2va-v1'
    candidate_count: int = Field(default=3, ge=1, le=8)
    kind: Literal['candidate','full'] = 'candidate'
    parameters: GenerateParameters
    idempotency_key: str = Field(min_length=8, max_length=100)

class CandidateSelection(StrictModel):
    candidate_id: str = Field(min_length=1, max_length=100)

def current(request: Request):
    token = request.cookies.get(COOKIE, '')
    with db() as con:
        row = con.execute('SELECT users.*,sessions.csrf FROM sessions JOIN users ON users.id=sessions.user_id WHERE token_hash=? AND expires>? AND users.status="active"', (fingerprint(token), time.time())).fetchone()
        if not row:
            raise HTTPException(401, '请先登录')
        user = public_user(row,con)
    if SURFACE == 'gpu' and (user['role'] != 'admin' or 'system.manage' not in user['permissions']):
        raise HTTPException(403, 'GPU 控制台仅向系统管理员开放')
    if SURFACE == 'admin' and not {'users.manage','system.manage','engineering.manage'}.intersection(user['permissions']):
        raise HTTPException(403, '当前账号无管理后台访问权限')
    if request.method not in ('GET', 'HEAD', 'OPTIONS') and not secrets.compare_digest(request.headers.get('x-csrf-token', ''), user['csrf']):
        raise HTTPException(403, '会话校验失败，请刷新页面后重试')
    return user

def require(permission):
    def check(user=Depends(current)):
        if permission not in user['permissions']:
            raise HTTPException(403, '当前账号没有此操作权限')
        return user
    return check

def rate_limit(con, bucket, limit, window=900):
    con.execute('DELETE FROM login_attempts WHERE attempted<?', (time.time() - window,))
    if con.execute('SELECT COUNT(*) FROM login_attempts WHERE bucket=?', (bucket,)).fetchone()[0] >= limit:
        # Preserve the transaction's existing attempts; caller inserts only below limit.
        raise HTTPException(429, '尝试次数过多，请 15 分钟后再试')
    con.execute('INSERT INTO login_attempts VALUES (?,?)', (bucket, time.time()))

def peer(request):
    return request.client.host if request.client else 'unknown'

@app.get('/api/health', tags=['System'])
def health():
    with db() as con:
        con.execute('SELECT 1').fetchone()
    return {'status': 'ok', 'version': app.version, 'generation': 'awaiting_configuration'}

@app.post('/api/auth/applications', status_code=201, tags=['Authentication'])
def apply(data: Application, request: Request):
    with db(write=True) as con:
        rate_limit(con, 'apply:' + peer(request), 10)
    encoded = password_hash(data.password)
    try:
        with db(write=True) as con:
            uid = str(uuid.uuid4())
            con.execute('INSERT INTO users(id,username,display_name,password_hash,status,role,reason,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)',
                        (uid, data.username.lower(), data.display_name, encoded, 'pending', 'viewer', data.reason, now(), now()))
            audit(con, None, 'user.applied', uid)
    except sqlite3.IntegrityError:
        raise HTTPException(409, '该用户名已存在，请使用其他用户名或联系管理员')
    return {'id': uid, 'status': 'pending', 'message': '申请已提交，审核通过后可登录'}

@app.post('/api/auth/login', tags=['Authentication'])
def login(data: Login, request: Request, response: Response):
    username = data.username.lower()
    with db(write=True) as con:
        rate_limit(con, 'login-ip:' + peer(request), 40)
        rate_limit(con, 'login-name:' + username, 10)
        row = con.execute('SELECT * FROM users WHERE username=?', (username,)).fetchone()
    valid = password_matches(data.password, row['password_hash'] if row else DUMMY_PASSWORD_HASH)
    if not valid:
        raise HTTPException(401, '用户名或密码错误')
    if row['status'] != 'active':
        raise HTTPException(403, {'pending': '申请仍在审核中', 'rejected': '申请已被拒绝，请联系管理员', 'disabled': '账号已停用，请联系管理员'}[row['status']])
    if SURFACE == 'gpu' and (row['role'] != 'admin' or 'system.manage' not in public_user(row)['permissions']):
        raise HTTPException(403, 'GPU 控制台仅向系统管理员开放')
    if SURFACE == 'admin' and not {'users.manage','system.manage','engineering.manage'}.intersection(public_user(row)['permissions']):
        raise HTTPException(403, '当前账号无管理后台访问权限')
    token, csrf = secrets.token_urlsafe(48), secrets.token_urlsafe(32)
    with db(write=True) as con:
        # Recheck inside transaction in case an administrator disabled this user during password verification.
        latest = con.execute('SELECT * FROM users WHERE id=?', (row['id'],)).fetchone()
        if latest['status'] != 'active':
            raise HTTPException(403, '账号不可用')
        con.execute('DELETE FROM sessions WHERE expires<?', (time.time(),))
        con.execute('INSERT INTO sessions VALUES (?,?,?,?)', (fingerprint(token), row['id'], csrf, time.time() + SESSION_SECONDS))
        con.execute('DELETE FROM login_attempts WHERE bucket=?', ('login-name:' + username,))
        audit(con, row['id'], 'auth.login', row['id'])
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True, samesite='lax',
                        secure=os.getenv('KAKA_SECURE_COOKIE', '0') == '1', path='/')
    return {'user': public_user(latest), 'csrf_token': csrf}

@app.get('/api/auth/me', tags=['Authentication'])
def me(user=Depends(current)):
    csrf = user.pop('csrf')
    with db() as con:
        user['engineering_ids']=sorted(visible_engineering_ids(con,user))
    return {'user': user, 'csrf_token': csrf}

@app.post('/api/auth/logout', tags=['Authentication'])
def logout(request: Request, response: Response, user=Depends(current)):
    with db(write=True) as con:
        con.execute('DELETE FROM sessions WHERE token_hash=?', (fingerprint(request.cookies.get(COOKIE, '')),))
        audit(con, user['id'], 'auth.logout', user['id'])
    response.delete_cookie(COOKIE, path='/')
    return {'ok': True}

@app.post('/api/auth/password', tags=['Authentication'])
def change_password(data: PasswordChange, response: Response, user=Depends(current)):
    with db() as con:
        original = con.execute('SELECT password_hash FROM users WHERE id=?', (user['id'],)).fetchone()[0]
    if not password_matches(data.current_password, original):
        raise HTTPException(400, '原密码不正确')
    if data.new_password != data.new_password.strip():
        raise HTTPException(422, '密码首尾不能包含空格')
    encoded = password_hash(data.new_password)
    with db(write=True) as con:
        latest = con.execute('SELECT password_hash FROM users WHERE id=?', (user['id'],)).fetchone()[0]
        if latest != original:
            raise HTTPException(409, '密码已发生变化，请重新登录')
        con.execute('UPDATE users SET password_hash=?,updated_at=?,revision=revision+1 WHERE id=?', (encoded, now(), user['id']))
        con.execute('DELETE FROM sessions WHERE user_id=?', (user['id'],))
        audit(con, user['id'], 'auth.password_changed', user['id'])
    response.delete_cookie(COOKIE, path='/')
    return {'ok': True, 'message': '密码已更新，请重新登录'}

@app.get('/api/permissions', tags=['Users'])
def permissions(user=Depends(current)):
    return {'permissions': PERMISSIONS, 'roles': role_catalog(),
            'can_edit_roles':user['role']=='admin' and 'users.manage' in user['permissions']}

@app.patch('/api/roles/{role}/permissions', tags=['Users'])
def update_role_permission(role:str,data:RolePermissionChange,actor=Depends(require('users.manage'))):
    if actor['role']!='admin':raise HTTPException(403,'只有管理员可以修改角色组权限')
    if role not in ROLES:raise HTTPException(404,'角色组不存在')
    with db(write=True) as con:
        current_actor=con.execute('SELECT * FROM users WHERE id=?',(actor['id'],)).fetchone()
        if not current_actor or current_actor['status']!='active' or current_actor['role']!='admin':
            raise HTTPException(403,'管理员授权已变更，请刷新后重试')
        definition=role_catalog(con)[role]
        if not definition['editable'] or data.permission in definition['locked_permissions']:
            raise HTTPException(403,'管理员权限固定，工程管理权限仅向管理员开放')
        if definition['revision']!=data.revision:
            raise HTTPException(409,'角色组权限已更新，请刷新后再操作')
        before=data.permission in definition['permissions']
        if before==data.enabled:return {'role':role,'definition':definition,'affected_users':0}
        selected=set(definition['permissions'])
        if data.enabled:selected.add(data.permission)
        else:selected.discard(data.permission)
        ordered=[permission for permission in PERMISSIONS if permission in selected]
        con.execute('UPDATE role_permissions SET permissions=?,revision=revision+1,updated_at=? WHERE role=?',
                    (json.dumps(ordered),now(),role))
        affected=con.execute('''UPDATE users SET revision=revision+1,updated_at=?
            WHERE role=? AND permissions IS NULL''',(now(),role)).rowcount
        if data.permission=='engineering.owner' and not data.enabled:
            assignments=con.execute('''SELECT engineering_projects.id,engineering_projects.owner_user_id
                FROM engineering_projects JOIN users ON users.id=engineering_projects.owner_user_id
                WHERE users.role=? AND users.permissions IS NULL''',(role,)).fetchall()
            for assignment in assignments:
                con.execute("UPDATE engineering_projects SET owner_user_id=NULL,owner='',revision=revision+1,updated_at=? WHERE id=?",
                            (now(),assignment['id']))
                audit(con,actor['id'],'engineering.owner_cleared',assignment['id'],
                      {'user_id':assignment['owner_user_id'],'reason':'角色组负责人资格移除'})
        audit(con,actor['id'],'role.permission_updated',role,{'permission':data.permission,'before':before,
              'enabled':data.enabled,'affected_users':affected})
        return {'role':role,'definition':role_catalog(con)[role],'affected_users':affected}

@app.get('/api/users', tags=['Users'])
def list_users(user=Depends(require('users.manage'))):
    with db() as con:
        rows = con.execute('SELECT * FROM users ORDER BY CASE status WHEN "pending" THEN 0 ELSE 1 END,created_at DESC').fetchall()
        return {'items': [public_user(r,con) for r in rows]}

@app.patch('/api/users/{uid}', tags=['Users'])
def update_user(uid: str, data: UserChange, actor=Depends(require('users.manage'))):
    with db(write=True) as con:
        old = con.execute('SELECT * FROM users WHERE id=?', (uid,)).fetchone()
        if not old:
            raise HTTPException(404, '用户不存在')
        if old['revision'] != data.revision:
            raise HTTPException(409, '用户已被其他操作更新，请刷新后重试')
        if old['status'] != 'pending' and data.status == 'rejected':
            raise HTTPException(422, '只有待审核申请可以拒绝，已有账号请使用停用')
        if data.role == 'admin' and data.permissions is not None:
            raise HTTPException(422, '管理员使用完整角色权限，不能设置自定义权限')
        if old['role'] == 'admin' and old['status'] == 'active' and (data.role != 'admin' or data.status != 'active'):
            count = con.execute('SELECT COUNT(*) FROM users WHERE role="admin" AND status="active"').fetchone()[0]
            if count <= 1:
                raise HTTPException(409, '至少保留一名启用的管理员')
        con.execute('UPDATE users SET display_name=?,status=?,role=?,permissions=?,admin_note=?,updated_at=?,revision=revision+1 WHERE id=?',
                    (data.display_name, data.status, data.role, json.dumps(data.permissions) if data.permissions is not None else None, data.admin_note, now(), uid))
        if data.status != 'active':
            con.execute('DELETE FROM sessions WHERE user_id=?', (uid,))
        audit(con, actor['id'], 'user.updated', uid, {'before': public_user(old,con), 'after': data.model_dump(exclude={'revision'})})
        updated = con.execute('SELECT * FROM users WHERE id=?', (uid,)).fetchone()
        if updated['status'] != 'active' or 'engineering.owner' not in public_user(updated,con)['permissions']:
            assigned=con.execute('SELECT id FROM engineering_projects WHERE owner_user_id=?',(uid,)).fetchall()
            con.execute("UPDATE engineering_projects SET owner_user_id=NULL,owner='',revision=revision+1,updated_at=? WHERE owner_user_id=?",(now(),uid))
            for engineering in assigned:
                audit(con,actor['id'],'engineering.owner_cleared',engineering['id'],{'user_id':uid,'reason':'负责人账号停用或资格移除'})
    return public_user(updated)

@app.get('/api/audit', tags=['System'])
def list_audit(user=Depends(require('system.manage'))):
    with db() as con:
        rows = con.execute('SELECT audit.*,users.display_name AS actor_name FROM audit LEFT JOIN users ON users.id=audit.actor ORDER BY audit.id DESC LIMIT 100').fetchall()
        if user['role'] != 'admin':
            allowed=visible_engineering_ids(con,user)
            projects={r['id'] for r in con.execute('SELECT id,engineering_id FROM video_projects') if r['engineering_id'] in allowed}
            jobs={r['id'] for r in con.execute('SELECT id,engineering_id FROM generation_jobs') if r['engineering_id'] in allowed}
            rows=[r for r in rows if not r['action'].startswith(('engineering.','project.','generation.')) or
                  (r['action'].startswith('engineering.') and r['target'] in allowed) or
                  (r['action'].startswith('project.') and r['target'] in projects) or
                  (r['action'].startswith('generation.') and r['target'] in jobs)]
    return {'items': [dict(r) for r in rows]}

@app.get('/api/integrations/comfyui/status', tags=['ComfyUI'])
async def comfy_status(user=Depends(current)):
    adapter = ComfyHTTPAdapter()
    result = {'configured': bool(adapter.base_url), 'workflow_ready': False, 'reachable': False,
              'message': '尚未导入 API 工作流与参数映射，生成执行暂未开放'}
    if adapter.base_url and 'system.manage' in user['permissions']:
        try:
            result.update(await adapter.health())
        except (httpx.HTTPError, RuntimeError):
            result['message'] = 'ComfyUI 连接失败，请管理员检查服务地址与网络'
    return result

# Keep import available to the integration exception handler.
import httpx

@app.get('/api/generation/workflows', tags=['Generation'])
def workflows(user=Depends(require('generation.read'))):
    return {'items': WORKFLOWS}

@app.post('/api/generation/jobs', status_code=201, tags=['Generation'])
def create_job(data: JobCreate, user=Depends(require('generation.submit'))):
    with db(write=True) as con:
        project=require_project_access(con,data.project_id,user,True)
        if project['deleted_at']:
            raise HTTPException(409,'项目已删除，请先恢复项目')
        engineering_id = project['engineering_id']
        if data.engineering_id and data.engineering_id!=engineering_id:
            require_engineering_access(con,data.engineering_id,user)
            raise HTTPException(422,'视频项目与工程不匹配')
        old = con.execute('SELECT * FROM generation_jobs WHERE owner_id=? AND idempotency_key=?', (user['id'], data.idempotency_key)).fetchone()
        values = (data.project_id, data.workflow_id, json.dumps(data.parameters.model_dump(exclude_none=True), sort_keys=True), data.candidate_count)
        if old:
            if (old['project_id'], old['workflow_id'], old['parameters'], old['candidate_count']) != values or old['engineering_id'] != engineering_id or old['kind']!=data.kind:
                raise HTTPException(409, '相同幂等键不能用于不同的生成参数')
            return job_public(old)
        jid = str(uuid.uuid4())
        con.execute('INSERT INTO generation_jobs(id,owner_id,project_id,workflow_id,parameters,candidate_count,status,message,idempotency_key,created_at,updated_at,engineering_id,kind) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (jid, user['id'], *values, 'awaiting_configuration', '任务草稿已保存；等待接入 ComfyUI 工作流，尚未开始生成', data.idempotency_key, now(), now(), engineering_id,data.kind))
        audit(con, user['id'], 'generation.draft_created', jid, {'project_id': data.project_id})
        return job_public(con.execute('SELECT * FROM generation_jobs WHERE id=?', (jid,)).fetchone())

def job_public(row):
    result = dict(row)
    result['parameters'] = json.loads(result['parameters'])
    result.pop('idempotency_key', None)
    return result

def accessible_job(jid, user, con=None):
    if con is None:
        with db() as connection:
            return accessible_job(jid,user,connection)
    row = con.execute('SELECT * FROM generation_jobs WHERE id=?', (jid,)).fetchone()
    if not row or (row['owner_id'] != user['id'] and 'generation.manage' not in user['permissions']):
        raise HTTPException(404, '任务不存在')
    require_engineering_access(con,row['engineering_id'],user)
    project=con.execute('SELECT engineering_id FROM video_projects WHERE id=?',(row['project_id'],)).fetchone()
    if project:
        require_engineering_access(con,project['engineering_id'],user)
    return row

@app.get('/api/generation/jobs', tags=['Generation'])
def jobs(engineering_id: str | None = None, user=Depends(require('generation.read'))):
    with db() as con:
        allowed=visible_engineering_ids(con,user)
        if engineering_id:
            require_engineering_access(con,engineering_id,user)
        clauses, values = [], []
        clauses.append('engineering_id IN ('+','.join('?' for _ in allowed)+')' if allowed else '0')
        values.extend(sorted(allowed))
        if 'generation.manage' not in user['permissions']:
            clauses.append('owner_id=?'); values.append(user['id'])
        if engineering_id:
            clauses.append('engineering_id=?'); values.append(engineering_id)
        where = ' WHERE ' + ' AND '.join(clauses) if clauses else ''
        rows = con.execute('SELECT * FROM generation_jobs'+where+' ORDER BY created_at DESC LIMIT 200', values).fetchall()
    return {'items': [job_public(r) for r in rows]}

@app.get('/api/generation/jobs/{jid}', tags=['Generation'])
def job(jid: str, user=Depends(require('generation.read'))):
    return job_public(accessible_job(jid, user))

@app.get('/api/generation/jobs/{jid}/candidates', tags=['Generation'])
def candidates(jid: str, user=Depends(require('generation.read'))):
    row = accessible_job(jid, user)
    from .candidate_reviews import candidate_public
    with db() as con:
        items=con.execute('SELECT * FROM generation_candidates WHERE job_id=? ORDER BY created_at,id',(jid,)).fetchall()
        return {'items':[candidate_public(con,c) for c in items], 'job_status':row['status'], 'message':'尚未生成候选视频' if not items else ''}

@app.post('/api/generation/jobs/{jid}/cancel', tags=['Generation'])
def cancel(jid: str, user=Depends(require('generation.submit'))):
    with db(write=True) as con:
        accessible_job(jid,user,con)
        con.execute('UPDATE generation_jobs SET status="cancelled",message="任务草稿已取消",updated_at=? WHERE id=? AND status="awaiting_configuration"', (now(), jid))
        audit(con, user['id'], 'generation.cancelled', jid)
    return job(jid, user)

@app.post('/api/generation/jobs/{jid}/dispatch', tags=['Generation'])
def dispatch(jid: str, user=Depends(require('generation.submit'))):
    row = accessible_job(jid, user)
    if row['status'] == 'cancelled':
        raise HTTPException(409, '已取消的任务不能执行')
    raise HTTPException(501, '执行接口已预留；需先导入真实工作流、节点映射及任务 Worker')

@app.post('/api/generation/jobs/{jid}/retry', tags=['Generation'])
def retry(jid: str, user=Depends(require('generation.submit'))):
    accessible_job(jid, user)
    raise HTTPException(501, '重试接口已预留；当前尚未开放真实生成')

@app.post('/api/generation/jobs/{jid}/selection', tags=['Generation'])
def selection(jid: str, data: CandidateSelection, user=Depends(require('reviews.write'))):
    accessible_job(jid, user)
    raise HTTPException(409, '当前没有可锁定的真实候选视频')

@app.post('/api/generation/assets', tags=['Generation'])
def generation_assets(user=Depends(require('assets.write'))):
    raise HTTPException(501, '参考素材上传接口已预留；需接入服务端存储与 ComfyUI 上传映射')

install_notification_routes(app, require)
from .email_notifications import install_routes as install_email_routes
install_email_routes(app, require)
from .notification_groups import install_routes as install_group_notification_routes
install_group_notification_routes(app, require)
from .portfolio import install_routes
install_routes(app, current, require)
from .creation_presets import install_routes as install_creation_preset_routes
install_creation_preset_routes(app, current)
from .candidate_reviews import install_routes as install_candidate_review_routes
install_candidate_review_routes(app, current, require)

@app.get('/api/engineering-projects/{eid}/characters', tags=['Engineering'])
def engineering_characters(eid: str, user=Depends(require('assets.read'))):
    with db() as con:
        require_engineering_access(con,eid,user)
    return {'items':json.loads((ROOT/'backend/seed_characters.json').read_text(encoding='utf-8-sig')) if eid=='aquarium' else []}

@app.get('/assets/characters/{filename}', include_in_schema=False)
def engineering_character_image(filename: str, user=Depends(require('assets.read'))):
    with db() as con:
        require_engineering_access(con,'aquarium',user)
    characters=json.loads((ROOT/'backend/seed_characters.json').read_text(encoding='utf-8-sig'))
    allowed={item['image'].rsplit('/',1)[-1] for item in characters}
    if filename not in allowed:
        raise HTTPException(404,'素材不存在')
    return FileResponse(ROOT/'backend/private-assets/characters'/filename)

# API misses must not fall through to an HTML response.
if SURFACE == 'gpu':
    from .gpu_console import GPUConsole, install_routes as install_gpu_routes
    app.state.gpu_console = GPUConsole()
    install_gpu_routes(app, current, app.state.gpu_console)
    from app.agents.hub import AgentHub
    from .agent_hub import install_routes as install_agent_routes
    app.state.agent_hub=AgentHub(Path(os.getenv('KAKA_GPU_STATE_DIR',str(ROOT/'.runtime/hub'))),os.getenv('KAKA_AGENT_DB_URL'),
                               advertise=os.getenv('KAKA_AGENT_DISCOVERY','1')=='1')
    app.state.gpu_console.hub=app.state.agent_hub
    install_agent_routes(app,current,app.state.agent_hub)

@app.api_route('/api/{unknown:path}', methods=['GET','POST','PATCH','PUT','DELETE'], include_in_schema=False)
def unknown_api(unknown: str):
    raise HTTPException(404, 'API 不存在')

@app.get('/', include_in_schema=False)
@app.get('/index.html', include_in_schema=False)
def frontend_entry():
    return FileResponse(STATIC_ROOT / ({'admin': 'admin.html', 'gpu': 'gpu.html'}.get(SURFACE, 'index.html')))

app.mount('/', StaticFiles(directory=STATIC_ROOT, html=True), name='frontend')
