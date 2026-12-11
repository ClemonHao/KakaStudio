"""Add two labeled simulation devices to the 4175 console configuration."""
import argparse
import os
from pathlib import Path
import sys

import yaml

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
from backend.email_configuration import atomic_document
from app.config import Settings
from app.filelock import exclusive_lock


def demo_gpu(name, utilization, used_memory):
    return {
        'id': 'demo-' + name,
        'node_id': 'demo-gpu-host',
        'gpu_uuid': 'GPU-DEMO-' + name.upper(),
        'mode': 'shared',
        'enabled': True,
        'monitor': {
            'source': 'mock',
            'mock_status': 'online',
            'mock_utilization_percent': utilization,
            'mock_memory_total_mib': 24576,
            'mock_memory_used_mib': used_memory,
        },
        'shared_policy': {'idle_seconds': 0},
    }


def add_devices(path):
    if not path.is_file():
        raise ValueError(f'配置文件不存在：{path}。请先启动并初始化 4175。')
    with exclusive_lock(path.with_name(path.name + '.lock')):
        data = yaml.safe_load(path.read_text(encoding='utf-8-sig'))
        settings = Settings.model_validate(data)
        if settings.backend != 'mock':
            raise ValueError('仅可为 backend: mock 的演示配置添加模拟 GPU。')
        devices = data.setdefault('gpus', [])
        existing_ids = {device.id for device in settings.gpus}
        added = 0
        for device in (demo_gpu('idle', 0, 256), demo_gpu('busy', 72, 12288)):
            if device['id'] not in existing_ids:
                devices.append(device)
                added += 1
        if added:
            data['mock_api_enabled'] = True
            Settings.model_validate(data)
            atomic_document(path, yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
        return added


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=Path(os.getenv('KAKA_GPU_CONFIG') or BACKEND/'config/local.yaml'))
    args = parser.parse_args()
    try:
        print(f'新增 {add_devices(args.config.resolve())} 张模拟 GPU。')
    except (OSError, ValueError, yaml.YAMLError) as error:
        parser.exit(1, f'{error}\n')
