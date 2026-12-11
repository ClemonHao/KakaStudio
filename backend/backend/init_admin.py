"""Run locally once: python -m backend.init_admin. Never creates an admin via public HTTP."""
import os
import secrets
import uuid
from .database import ROOT, db, initialize, now, password_hash, audit

def main():
    initialize()
    with db(write=True) as con:
        if con.execute('SELECT 1 FROM users WHERE role="admin" AND status="active"').fetchone():
            print('管理员已存在，无需重新初始化。')
            return
        password = secrets.token_urlsafe(24)
        uid = str(uuid.uuid4())
        con.execute('INSERT INTO users(id,username,display_name,password_hash,status,role,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)',
                    (uid, 'admin', 'Admin', password_hash(password), 'active', 'admin', now(), now()))
        audit(con, uid, 'user.bootstrap_admin', uid)
        path = ROOT / '.local/bootstrap-admin.txt'
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write(f'Kaka Studio 初始管理员\n用户名：admin\n密码：{password}\n请登录后在账号设置中修改密码。\n')
    print('已创建管理员，初始凭证保存在 .local/bootstrap-admin.txt（仅本机文件，不通过网站提供）。')

if __name__ == '__main__':
    main()
