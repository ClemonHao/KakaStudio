"""SQLite storage. Runtime records and credentials stay outside the static directory."""
import hashlib
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.getenv('KAKA_DB_PATH', str(ROOT / '.local/kaka.sqlite3')))
PERMISSIONS = {
    'engineering.manage': '管理工程与项目组合',
    'engineering.owner': '可担任工程负责人',
    'projects.read': '查看项目', 'projects.write': '编辑项目与分镜',
    'assets.read': '查看素材与角色', 'assets.write': '上传素材',
    'reviews.write': '审核与返工', 'outputs.download': '导出与下载',
    'generation.read': '查看自己的生成任务', 'generation.submit': '提交生成任务',
    'generation.manage': '管理全部生成任务', 'users.manage': '管理用户与权限',
    'system.manage': '查看系统配置与审计',
}
ROLES = {
    'viewer': {'label': '只读成员', 'permissions': ['projects.read', 'assets.read', 'generation.read']},
    'operator': {'label': '制作人员', 'permissions': ['projects.read', 'projects.write', 'assets.read', 'assets.write', 'generation.read', 'generation.submit', 'outputs.download']},
    'reviewer': {'label': '审核人员', 'permissions': ['projects.read', 'projects.write', 'assets.read', 'generation.read', 'reviews.write', 'outputs.download']},
    'lead': {'label': '工程负责人', 'permissions': ['engineering.owner', 'projects.read', 'projects.write', 'assets.read', 'assets.write', 'generation.read', 'generation.submit', 'outputs.download', 'reviews.write', 'generation.manage']},
    'admin': {'label': '管理员', 'permissions': list(PERMISSIONS)},
}

def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')

@contextmanager
def db(write=False):
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys=ON')
    if write:
        con.execute('BEGIN IMMEDIATE')
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()

def initialize():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with db() as con:
        con.execute('PRAGMA journal_mode=WAL')
        con.executescript('''
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            display_name TEXT NOT NULL, password_hash TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('pending','active','rejected','disabled')),
            role TEXT NOT NULL DEFAULT 'viewer', permissions TEXT,
            reason TEXT NOT NULL DEFAULT '', admin_note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
            csrf TEXT NOT NULL, expires REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT, actor TEXT, action TEXT NOT NULL,
            target TEXT, detail TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS login_attempts (
            bucket TEXT NOT NULL, attempted REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS attempts_time ON login_attempts(attempted);
        CREATE TABLE IF NOT EXISTS generation_jobs (
            id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES users(id),
            project_id TEXT NOT NULL, workflow_id TEXT NOT NULL,
            parameters TEXT NOT NULL, candidate_count INTEGER NOT NULL,
            status TEXT NOT NULL, message TEXT NOT NULL, idempotency_key TEXT NOT NULL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            UNIQUE(owner_id, idempotency_key)
        );
        CREATE TABLE IF NOT EXISTS external_identities (
            provider TEXT NOT NULL, client_id TEXT NOT NULL, subject_id TEXT NOT NULL,
            user_id TEXT NOT NULL REFERENCES users(id), tenant_id TEXT,
            PRIMARY KEY(provider, client_id, subject_id)
        );
        PRAGMA user_version=1;
        ''')
    with db(write=True) as con:
        con.executescript('''
        CREATE TABLE IF NOT EXISTS engineering_projects (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, theme TEXT NOT NULL,
            client TEXT NOT NULL DEFAULT '', owner TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'active',
            revision INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS video_projects (
            id TEXT PRIMARY KEY, engineering_id TEXT NOT NULL REFERENCES engineering_projects(id),
            payload TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1,
            legacy_imported INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS video_engineering ON video_projects(engineering_id);
        ''')
        con.execute('INSERT OR IGNORE INTO engineering_projects(id,name,theme,client,owner,description,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)',
                    ('aquarium','海底世界','海底世界角色短剧','','Xie','卡卡、乐乐、泡泡等六位角色的首月短剧，包含原剧本、分镜及制作项目。',now(),now()))
        for project in json.loads((ROOT / 'backend/seed_projects.json').read_text(encoding='utf-8-sig')):
            con.execute('INSERT OR IGNORE INTO video_projects(id,engineering_id,payload,created_at,updated_at) VALUES (?,?,?,?,?)',
                        (project['id'],'aquarium',json.dumps(project,ensure_ascii=False),now(),now()))
        video_columns={r['name'] for r in con.execute('PRAGMA table_info(video_projects)')}
        if 'deleted_at' not in video_columns:
            con.execute('ALTER TABLE video_projects ADD COLUMN deleted_at TEXT')
        engineering_columns={r['name'] for r in con.execute('PRAGMA table_info(engineering_projects)')}
        if 'owner_user_id' not in engineering_columns:
            con.execute('ALTER TABLE engineering_projects ADD COLUMN owner_user_id TEXT REFERENCES users(id)')
        columns={r['name'] for r in con.execute('PRAGMA table_info(generation_jobs)')}
        if 'engineering_id' not in columns:
            con.execute('ALTER TABLE generation_jobs ADD COLUMN engineering_id TEXT')
        con.execute("UPDATE generation_jobs SET engineering_id='aquarium' WHERE engineering_id IS NULL")
        con.execute('''CREATE TABLE IF NOT EXISTS notification_outbox (
            id TEXT PRIMARY KEY, event_key TEXT NOT NULL UNIQUE,
            project_id TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
            available_at REAL NOT NULL DEFAULT 0, lease_until REAL NOT NULL DEFAULT 0,
            last_error TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, sent_at TEXT
        )''')
        con.execute('CREATE INDEX IF NOT EXISTS notification_pending ON notification_outbox(status,available_at)')
        notification_columns={r['name'] for r in con.execute('PRAGMA table_info(notification_outbox)')}
        # Additive migration: existing records retain their ServerChan identity and state.
        for name,definition in {
            'channel': "TEXT NOT NULL DEFAULT 'serverchan'",
            'recipient': "TEXT NOT NULL DEFAULT ''",
            'transport': "TEXT NOT NULL DEFAULT 'serverchan'",
            'config_id': "TEXT NOT NULL DEFAULT ''",
            'mock_scenario': "TEXT NOT NULL DEFAULT 'success'",
            'group_id': "TEXT NOT NULL DEFAULT ''",
            'group_name': "TEXT NOT NULL DEFAULT ''",
            'batch_id': "TEXT NOT NULL DEFAULT ''",
            'target_id': "TEXT NOT NULL DEFAULT ''",
            'force_mock': 'INTEGER NOT NULL DEFAULT 0',
        }.items():
            if name not in notification_columns:
                con.execute(f'ALTER TABLE notification_outbox ADD COLUMN {name} {definition}')
        con.execute('CREATE INDEX IF NOT EXISTS notification_channel_pending ON notification_outbox(channel,status,available_at)')
        con.execute('''CREATE TABLE IF NOT EXISTS notification_email_mock (
            notification_id TEXT PRIMARY KEY REFERENCES notification_outbox(id) ON DELETE CASCADE,
            message TEXT NOT NULL, created_at TEXT NOT NULL
        )''')
        con.execute('CREATE INDEX IF NOT EXISTS notification_group_records ON notification_outbox(group_id,created_at)')
        con.execute('''CREATE TABLE IF NOT EXISTS notification_batches (
            id TEXT PRIMARY KEY,event_key TEXT NOT NULL UNIQUE,payload_hash TEXT NOT NULL,created_at TEXT NOT NULL
        )''')
        con.execute('''CREATE TABLE IF NOT EXISTS notification_group_mock (
            notification_id TEXT PRIMARY KEY REFERENCES notification_outbox(id) ON DELETE CASCADE,
            message TEXT NOT NULL,created_at TEXT NOT NULL
        )''')
        # Table existence is the one-time migration marker: removals are never
        # undone by service restarts (initialize resets user_version above).
        has_members = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='engineering_members'").fetchone()
        con.execute('''CREATE TABLE IF NOT EXISTS engineering_members (
            engineering_id TEXT NOT NULL REFERENCES engineering_projects(id) ON DELETE CASCADE,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            added_at TEXT NOT NULL, added_by TEXT REFERENCES users(id),
            PRIMARY KEY(engineering_id,user_id)
        )''')
        con.execute('CREATE INDEX IF NOT EXISTS engineering_members_user ON engineering_members(user_id,engineering_id)')
        if not has_members:
            for row in con.execute("SELECT id FROM users WHERE username IN ('hao','wang') AND status='active'").fetchall():
                con.execute('INSERT OR IGNORE INTO engineering_members(engineering_id,user_id,added_at) VALUES (?,?,?)',
                            ('aquarium', row['id'], now()))
            audit(con,None,'engineering.member_scope_enabled',detail={'legacy_engineering':'aquarium','preserved_demo_members':['hao','wang']})
        con.execute('''CREATE TABLE IF NOT EXISTS role_permissions (
            role TEXT PRIMARY KEY,permissions TEXT NOT NULL,
            revision INTEGER NOT NULL DEFAULT 1,updated_at TEXT NOT NULL
        )''')
        for role,definition in ROLES.items():
            con.execute('INSERT OR IGNORE INTO role_permissions(role,permissions,updated_at) VALUES (?,?,?)',
                        (role,json.dumps(definition['permissions']),now()))
        con.execute('''CREATE TABLE IF NOT EXISTS creation_presets (
            id TEXT PRIMARY KEY,owner_id TEXT NOT NULL REFERENCES users(id),
            name TEXT NOT NULL COLLATE NOCASE,values_json TEXT NOT NULL,
            created_at TEXT NOT NULL,updated_at TEXT NOT NULL,
            revision INTEGER NOT NULL DEFAULT 1,deleted_at TEXT
        )''')
        preset_columns={r['name'] for r in con.execute('PRAGMA table_info(creation_presets)')}
        if 'deleted_at' not in preset_columns:
            # Preserve v10 records and IDs while replacing the unconditional name
            # constraint with uniqueness among active presets (deletion is reversible).
            con.execute('ALTER TABLE creation_presets RENAME TO creation_presets_v10')
            con.execute('''CREATE TABLE creation_presets (
                id TEXT PRIMARY KEY,owner_id TEXT NOT NULL REFERENCES users(id),
                name TEXT NOT NULL COLLATE NOCASE,values_json TEXT NOT NULL,
                created_at TEXT NOT NULL,updated_at TEXT NOT NULL,
                revision INTEGER NOT NULL DEFAULT 1,deleted_at TEXT
            )''')
            con.execute('''INSERT INTO creation_presets(id,owner_id,name,values_json,created_at,updated_at)
                SELECT id,owner_id,name,values_json,created_at,created_at FROM creation_presets_v10''')
            con.execute('DROP TABLE creation_presets_v10')
        preset_columns={r['name'] for r in con.execute('PRAGMA table_info(creation_presets)')}
        if 'kind' not in preset_columns:
            con.execute("ALTER TABLE creation_presets ADD COLUMN kind TEXT NOT NULL DEFAULT 'storyboard'")
            for row in con.execute('SELECT id,values_json FROM creation_presets').fetchall():
                values=json.loads(row['values_json'])
                if 'steps' in values or 'seed' in values:
                    con.execute("UPDATE creation_presets SET kind='candidate' WHERE id=?",(row['id'],))
        con.execute('DROP INDEX IF EXISTS creation_preset_active_name')
        con.execute('''CREATE UNIQUE INDEX IF NOT EXISTS creation_preset_kind_name
            ON creation_presets(owner_id,kind,name) WHERE deleted_at IS NULL''')
        job_columns={r['name'] for r in con.execute('PRAGMA table_info(generation_jobs)')}
        for name,definition in {'kind':"TEXT NOT NULL DEFAULT 'candidate'",'parent_job_id':'TEXT','source_candidate_id':'TEXT'}.items():
            if name not in job_columns:con.execute(f'ALTER TABLE generation_jobs ADD COLUMN {name} {definition}')
        con.execute('''CREATE TABLE IF NOT EXISTS generation_candidates (
            id TEXT PRIMARY KEY,job_id TEXT NOT NULL REFERENCES generation_jobs(id),
            output_key TEXT NOT NULL,output_path TEXT NOT NULL,
            shot_index INTEGER NOT NULL,duration_seconds REAL NOT NULL,
            parameters_json TEXT NOT NULL,source TEXT NOT NULL DEFAULT 'comfyui',
            state TEXT NOT NULL DEFAULT 'pending',revision INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,UNIQUE(job_id,output_key)
        )''')
        con.execute('''CREATE UNIQUE INDEX IF NOT EXISTS candidate_job_approved
            ON generation_candidates(job_id) WHERE state='approved' ''')
        con.execute('''CREATE TABLE IF NOT EXISTS candidate_reviews (
            id TEXT PRIMARY KEY,candidate_id TEXT NOT NULL UNIQUE REFERENCES generation_candidates(id),
            actor_id TEXT NOT NULL REFERENCES users(id),decision TEXT NOT NULL,
            payload_json TEXT NOT NULL,rework_prompt TEXT NOT NULL DEFAULT '',
            rework_job_id TEXT REFERENCES generation_jobs(id),created_at TEXT NOT NULL
        )''')
        con.execute('PRAGMA user_version=12')
    os.chmod(DB_PATH, 0o600)

def password_hash(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 600_000).hex()
    return f'pbkdf2_sha256$600000${salt}${digest}'

def password_matches(password, encoded):
    try:
        _, iterations, salt, digest = encoded.split('$')
        actual = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), int(iterations)).hex()
        return secrets.compare_digest(actual, digest)
    except (ValueError, TypeError):
        return False

def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()

def role_catalog(con=None):
    if con is None:
        with db() as connection:
            return role_catalog(connection)
    stored={row['role']:row for row in con.execute('SELECT * FROM role_permissions')}
    catalog={}
    for role,definition in ROLES.items():
        record=stored.get(role)
        # Administrators retain the existing full-permission recovery path.
        permissions=definition['permissions'] if role=='admin' or record is None else json.loads(record['permissions'])
        catalog[role]={
            'label':definition['label'],'permissions':list(permissions),
            'revision':record['revision'] if record else 1,
            'editable':role!='admin',
            'locked_permissions':list(PERMISSIONS) if role=='admin' else ['engineering.manage'],
        }
    return catalog


def public_user(row, con=None):
    data = dict(row)
    data.pop('password_hash', None)
    override = json.loads(data['permissions']) if data['permissions'] is not None else None
    data['permission_mode'] = 'custom' if override is not None else 'role'
    data['permissions'] = override if override is not None else role_catalog(con)[data['role']]['permissions']
    return data

def audit(con, actor, action, target=None, detail=None):
    con.execute('INSERT INTO audit(actor,action,target,detail,created_at) VALUES (?,?,?,?,?)',
                (actor, action, target, json.dumps(detail or {}, ensure_ascii=False), now()))
