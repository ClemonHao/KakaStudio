"""Engineering scope is intersected with the existing global operation permissions."""
from fastapi import HTTPException


def visible_engineering_ids(con, user):
    if user['role'] == 'admin':
        return {r['id'] for r in con.execute('SELECT id FROM engineering_projects')}
    return {r['id'] for r in con.execute('''SELECT e.id FROM engineering_projects e
        WHERE e.owner_user_id=? OR EXISTS (SELECT 1 FROM engineering_members m
            WHERE m.engineering_id=e.id AND m.user_id=?)''', (user['id'], user['id']))}


def require_engineering_access(con, eid, user, writable=False):
    row = con.execute('SELECT * FROM engineering_projects WHERE id=?', (eid,)).fetchone()
    if not row or (user['role'] != 'admin' and row['owner_user_id'] != user['id'] and not con.execute(
            'SELECT 1 FROM engineering_members WHERE engineering_id=? AND user_id=?',
            (eid, user['id'])).fetchone()):
        # Do not confirm the existence of another team's engineering group.
        raise HTTPException(404, '工程不存在或没有访问权限')
    if writable and row['status'] == 'archived':
        raise HTTPException(409, '工程已归档，请先恢复工程后再修改项目')
    return row


def require_project_access(con, pid, user, writable=False):
    row = con.execute('SELECT * FROM video_projects WHERE id=?', (pid,)).fetchone()
    if not row:
        raise HTTPException(404, '视频项目不存在或没有访问权限')
    require_engineering_access(con, row['engineering_id'], user, writable)
    return row
