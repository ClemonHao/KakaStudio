"""Kaka host authentication and auditing for GPU routes."""
from gpu_console.agents_api import install_routes as _install_routes
from .gpu_plugin import audit_event

def install_routes(app,current,hub):
    return _install_routes(app,current,hub,audit_event=audit_event)
