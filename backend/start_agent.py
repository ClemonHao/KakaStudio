#!/usr/bin/env python3
"""Compatibility entry for the GPU submodule; configuration stays in the host."""
from pathlib import Path
import os
import sys
root=Path(__file__).resolve().parent
gpu=root/'gpu-manager'
if not (gpu/'app/launcher.py').is_file():
    raise SystemExit('GPU submodule missing: run git submodule update --init --recursive from KakaStudio root')
os.environ.setdefault('KAKA_VENV_ROOT',str(root/'.venv'))
sys.path.insert(0,str(gpu))
if not any(a=='--config' or a.startswith('--config=') for a in sys.argv):sys.argv.extend(['--config',str(root/'config/agent.local.yaml')])
from app.launcher import main
if __name__=='__main__':raise SystemExit(main('agent'))
