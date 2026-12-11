"""Personal creative presets with revision checks and reversible deletion."""
import json
import sqlite3
import uuid
from typing import Literal

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .database import audit, db, now


class PresetValues(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    background: str = Field(default='', max_length=1000)
    environment: str = Field(default='', max_length=1000)
    visualStyle: str = Field(default='', max_length=1000)
    camera: str = Field(default='', max_length=1000)
    lighting: str = Field(default='', max_length=1000)
    dialogue: str = Field(default='', max_length=4000)
    voice: str = Field(default='', max_length=1000)
    sound: str = Field(default='', max_length=1000)
    music: str = Field(default='', max_length=1000)
    overlay: str = Field(default='', max_length=1000)
    negativePrompt: str = Field(default='', max_length=4000)
    steps: int | None = Field(default=None, ge=1, le=100)
    seed: int | None = Field(default=None, ge=0, le=9007199254740991)


class PresetCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=60)
    kind: Literal['storyboard', 'candidate'] = 'storyboard'
    values: PresetValues

    @field_validator('name')
    @classmethod
    def nonblank(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('预设名称不能为空')
        return value


class PresetChange(PresetCreate):
    revision: int = Field(ge=1, strict=True)


class PresetRevision(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(ge=1, strict=True)


def public_preset(row):
    return {'id': row['id'], 'name': row['name'], 'values': json.loads(row['values_json']),
            'created_at': row['created_at'], 'updated_at': row['updated_at'],
            'revision': row['revision'], 'kind': row['kind'], 'custom': True,
            'note': '自定义预设：替换全部高级配置（含台词与字幕）；保留动作、角色、场景和时长。'}


def install_routes(app, current):
    def can_view(user=Depends(current)):
        if not {'projects.read', 'projects.write', 'generation.submit'}.intersection(user['permissions']):
            raise HTTPException(403, '没有访问创作预设的权限')
        return user

    def can_create(user=Depends(current)):
        if not {'projects.write', 'generation.submit'}.intersection(user['permissions']):
            raise HTTPException(403, '没有保存创作预设的权限')
        return user

    @app.get('/api/creation-presets', tags=['Creation presets'])
    def list_presets(kind: Literal['storyboard','candidate']='storyboard', user=Depends(can_view)):
        with db() as con:
            rows = con.execute('SELECT * FROM creation_presets WHERE owner_id=? AND kind=? AND deleted_at IS NULL ORDER BY created_at,id',
                               (user['id'],kind)).fetchall()
        return {'items': [public_preset(row) for row in rows]}

    @app.post('/api/creation-presets', status_code=201, tags=['Creation presets'])
    def create_preset(data: PresetCreate, user=Depends(can_create)):
        pid = 'custom-' + str(uuid.uuid4())
        values = json.dumps(data.values.model_dump(exclude_none=True), ensure_ascii=False)
        with db(write=True) as con:
            if con.execute('SELECT COUNT(*) FROM creation_presets WHERE owner_id=? AND kind=? AND deleted_at IS NULL', (user['id'],data.kind)).fetchone()[0] >= 100:
                raise HTTPException(409, '每个账号的每类预设最多保存 100 个')
            try:
                timestamp = now()
                con.execute('INSERT INTO creation_presets(id,owner_id,kind,name,values_json,created_at,updated_at) VALUES (?,?,?,?,?,?,?)',
                            (pid, user['id'], data.kind, data.name, values, timestamp, timestamp))
            except sqlite3.IntegrityError:
                raise HTTPException(409, '已有同名预设，请使用其他名称') from None
            audit(con, user['id'], 'creation_preset.created', pid, {'name': data.name})
            return public_preset(con.execute('SELECT * FROM creation_presets WHERE id=?', (pid,)).fetchone())

    def owned(con, pid, user, revision, deleted=False):
        row = con.execute('SELECT * FROM creation_presets WHERE id=? AND owner_id=?', (pid, user['id'])).fetchone()
        if not row or bool(row['deleted_at']) != deleted:
            raise HTTPException(404, '预设不存在或已删除')
        if row['revision'] != revision:
            raise HTTPException(409, '预设已被其他操作更新，请重新载入后再修改')
        return row

    @app.put('/api/creation-presets/{pid}', tags=['Creation presets'])
    def update_preset(pid: str, data: PresetChange, user=Depends(can_create)):
        with db(write=True) as con:
            row = owned(con, pid, user, data.revision)
            if row['kind'] != data.kind:
                raise HTTPException(422,'不能改变预设类别，请在对应预设库中管理')
            try:
                con.execute('UPDATE creation_presets SET name=?,values_json=?,updated_at=?,revision=revision+1 WHERE id=?',
                            (data.name, json.dumps(data.values.model_dump(exclude_none=True), ensure_ascii=False), now(), pid))
            except sqlite3.IntegrityError:
                raise HTTPException(409, '已有同名预设，请使用其他名称') from None
            audit(con, user['id'], 'creation_preset.updated', pid,
                  {'name': data.name, 'renamed': row['name'] != data.name, 'revision': data.revision + 1})
            return public_preset(con.execute('SELECT * FROM creation_presets WHERE id=?', (pid,)).fetchone())

    @app.delete('/api/creation-presets/{pid}', tags=['Creation presets'])
    def delete_preset(pid: str, data: PresetRevision, user=Depends(can_create)):
        with db(write=True) as con:
            row = owned(con, pid, user, data.revision)
            con.execute('UPDATE creation_presets SET deleted_at=?,updated_at=?,revision=revision+1 WHERE id=?', (now(), now(), pid))
            audit(con, user['id'], 'creation_preset.deleted', pid, {'name': row['name']})
        return {'id': pid, 'revision': data.revision + 1, 'deleted': True}

    @app.post('/api/creation-presets/{pid}/restore', tags=['Creation presets'])
    def restore_preset(pid: str, data: PresetRevision, user=Depends(can_create)):
        with db(write=True) as con:
            row = owned(con, pid, user, data.revision, deleted=True)
            if con.execute('SELECT COUNT(*) FROM creation_presets WHERE owner_id=? AND kind=? AND deleted_at IS NULL', (user['id'],row['kind'])).fetchone()[0] >= 100:
                raise HTTPException(409, '预设数量已达上限，暂时无法恢复')
            try:
                con.execute('UPDATE creation_presets SET deleted_at=NULL,updated_at=?,revision=revision+1 WHERE id=?', (now(), pid))
            except sqlite3.IntegrityError:
                raise HTTPException(409, '存在同名预设，请先重命名同名预设后再撤销删除') from None
            audit(con, user['id'], 'creation_preset.restored', pid)
            return public_preset(con.execute('SELECT * FROM creation_presets WHERE id=?', (pid,)).fetchone())
