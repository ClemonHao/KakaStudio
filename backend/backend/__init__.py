"""Kaka business API. GPU is loaded from a pinned, independent Git submodule."""
import os
from pathlib import Path
import sys
_gpu=Path(os.getenv('KAKA_GPU_MODULE_ROOT',str(Path(__file__).resolve().parents[1]/'gpu-manager')))
if (_gpu/'app').is_dir():sys.path.insert(0,str(_gpu))
