"""Create the explicitly requested client-review accounts, without resetting existing users."""
import os
import uuid
from .database import ROOT, audit, db, initialize, now, password_hash

def main():
    initialize()
    credentials=[]
    with db(write=True) as con:
        for username, name, role, password in [
            ('xie','Xie','lead','XieDemo2026!'),
            ('hao','Hao','operator','HaoDemo2026!'),
            ('wang','Wang','viewer','WangDemo2026!'),
        ]:
            if con.execute('SELECT 1 FROM users WHERE username=?',(username,)).fetchone():
                continue
            uid=str(uuid.uuid4())
            con.execute('INSERT INTO users(id,username,display_name,password_hash,status,role,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)',
                        (uid,username,name,password_hash(password),'active',role,now(),now()))
            audit(con,None,'user.demo_created',uid,{'username':username,'role':role})
            credentials.append(f'{name}: {username} / {password}')
        xie=con.execute('SELECT id FROM users WHERE username=?',('xie',)).fetchone()
        if xie:
            con.execute('UPDATE engineering_projects SET owner_user_id=?,owner=?,revision=revision+1,updated_at=? WHERE id=? AND owner_user_id IS NULL AND owner=?',
                        (xie['id'],'Xie',now(),'aquarium','Xie'))
    if credentials:
        fd=os.open(ROOT/'.local/demo-users.txt',os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
        with os.fdopen(fd,'w') as output:
            output.write('Kaka Studio 验收账号\n'+'\n'.join(credentials)+'\n')
        os.chmod(ROOT/'.local/demo-users.txt',0o600)
    print('验收账号已创建；已有账号不会重置。初始凭证保存在 .local/demo-users.txt。')

if __name__=='__main__':
    main()
