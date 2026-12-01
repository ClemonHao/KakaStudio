"""Host adapter for the independently versioned GPU manager submodule."""
from pathlib import Path
import os
from .database import ROOT, db, audit

GPU_ROOT=Path(os.getenv('KAKA_GPU_MODULE_ROOT',str(ROOT/'gpu-manager'))).resolve()

def audit_event(actor,action,target,detail=None):
    with db(write=True) as connection:
        audit(connection,actor['id'],action,target,detail or {})
