"""Install independent user (4173), administrator (4174), and GPU (4175) services."""
import argparse
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import time

root=Path(__file__).resolve().parent.parent
parser=argparse.ArgumentParser()
parser.add_argument('--only',choices=['web','admin','gpu'])
args=parser.parse_args()
local=root/'.local'
local.mkdir(exist_ok=True)
local.chmod(0o700)
agent_dir=Path.home()/'Library/LaunchAgents'
agent_dir.mkdir(parents=True,exist_ok=True)
domain=f'gui/{os.getuid()}'
for label,script,log_name,port in [
    ('com.kaka-studio.web','run-backend.sh','server',4173),
    ('com.kaka-studio.admin','run-admin.sh','admin-server',4174),
    ('com.kaka-studio.gpu','run-gpu.sh','gpu-server',4175),
]:
    if args.only and label.rsplit('.',1)[-1]!=args.only:
        continue
    agent=agent_dir/(label+'.plist')
    if agent.exists():
        shutil.copy2(agent,local/(label+'.previous.plist'))
    config={
        'Label':label,'ProgramArguments':[str(root/'scripts'/script)],
        'RunAtLoad':True,'KeepAlive':True,'WorkingDirectory':str(root),
        'StandardOutPath':str(local/(log_name+'.log')),
        'StandardErrorPath':str(local/(log_name+'-error.log')),'Umask':0o077,
    }
    with (local/(label+'.plist')).open('wb') as f:plistlib.dump(config,f)
    shutil.copy2(local/(label+'.plist'),agent)
    if subprocess.run(['launchctl','print',domain+'/'+label],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0:
        subprocess.run(['launchctl','bootout',domain+'/'+label],check=True)
    for attempt in range(10):
        result=subprocess.run(['launchctl','bootstrap',domain,str(agent)],capture_output=True,text=True)
        if result.returncode==0:
            break
        time.sleep(0.3)
    else:
        raise RuntimeError(result.stderr.strip())
    print(f'{label} installed on 0.0.0.0:{port}')
