"""Kaka authentication/audit adapter; GPU implementation lives in the submodule."""
import os
from gpu_console.config_api import GPUConsole as _GPUConsole, install_routes, GPUForm, ConfigWrite
from .database import ROOT
from .gpu_plugin import GPU_ROOT, audit_event

class GPUConsole(_GPUConsole):
    def __init__(self,config_path=None,executor_root=None,agent_token=None):
        super().__init__(config_path or os.getenv('KAKA_GPU_CONFIG',str(ROOT/'config/local.yaml')),
            executor_root or GPU_ROOT,
            agent_token or os.getenv('KAKA_GPU_AGENT_TOKEN_FILE',str(ROOT/'.runtime/secrets/gpu_agent_token')),
            audit_event=audit_event,runtime_root=ROOT)
