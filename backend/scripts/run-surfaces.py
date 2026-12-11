"""Supervise selected Kaka Studio surfaces; GPU management is explicitly opt-in."""
import argparse
from contextlib import ExitStack
import http.client
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import time

BACKEND = Path(__file__).resolve().parents[1]
SURFACES = {'4173':'user', '4174':'admin', '4175':'gpu'}


def service_selection(value):
    selected = value.split(',')
    if not selected or any(item not in SURFACES for item in selected) or len(set(selected)) != len(selected):
        raise argparse.ArgumentTypeError('Choose a non-empty, non-repeating combination of 4173,4174,4175')
    return tuple(surface for key, surface in SURFACES.items() if key in selected)


def surface_environment(surface):
    env = {**os.environ, 'KAKA_SURFACE':surface}
    if surface == 'gpu':
        module = env.setdefault('KAKA_GPU_MODULE_ROOT', str(BACKEND/'gpu-manager'))
        env.setdefault('KAKA_GPU_CONFIG', str(BACKEND/'config/local.yaml'))
        env.setdefault('KAKA_GPU_STATE_DIR', str(BACKEND/'.runtime/hub'))
        env['PYTHONPATH'] = os.pathsep.join([module, str(BACKEND), *([env['PYTHONPATH']] if env.get('PYTHONPATH') else [])])
    return env


def check_gpu_assets():
    env = surface_environment('gpu')
    root = Path(env['KAKA_GPU_MODULE_ROOT'])
    for path in (root/'web/gpu.html', root/'web/gpu.js', root/'web/gpu.css', root/'app/agents/hub.py',
                 root/'gpu_console/config_api.py'):
        if not path.is_file():
            raise ValueError(f'Missing GPU asset/configuration: {path}')
    config = Path(env['KAKA_GPU_CONFIG'])
    if not config.exists():
        if config.resolve() != (BACKEND/'config/local.yaml').resolve():
            raise ValueError(f'Missing custom GPU configuration: {config}. Create the file or unset KAKA_GPU_CONFIG to use automatic defaults.')
        print(f'NOTE: default GPU configuration will be initialized on startup: {config}', flush=True)
    else:
        import yaml
        sys.path.insert(0, str(root))
        from app.config import Settings
        try:
            Settings.model_validate(yaml.safe_load(config.read_text(encoding='utf-8-sig')))
        except (OSError, ValueError, yaml.YAMLError) as error:
            raise ValueError(f'Invalid GPU configuration: {config}: {error}') from error


def prepare_gpu_config():
    """Prepare only a missing default configuration; never replace operator settings."""
    config = Path(surface_environment('gpu')['KAKA_GPU_CONFIG'])
    if config.exists():
        return
    if config.resolve() != (BACKEND/'config/local.yaml').resolve():
        raise ValueError(f'Missing custom GPU configuration: {config}')
    token = BACKEND/'.runtime/secrets/api_token'
    token.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        descriptor = os.open(token, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
            stream.write(secrets.token_hex(32) + '\n')
    config.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    import yaml
    try:
        descriptor = os.open(config, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return
    with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
        yaml.safe_dump({'clients':[{'id':'kaka-studio', 'token_file':str(token.resolve())}],
                        'gpus':[], 'mock_api_enabled':False}, stream, sort_keys=False)
    print(f'Initialized empty GPU configuration: {config}. Mock API disabled; no GPUs registered.', flush=True)


def port_number(value):
    try:
        port = int(value)
    except (ValueError, OSError) as error:
        raise argparse.ArgumentTypeError('Port must be an integer') from error
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError('Port must be between 1 and 65535')
    return port


def check_ports(addresses):
    # Hold selected reservations until validation completes. Never kill an existing listener.
    with ExitStack() as stack:
        for host, port in addresses:
            family = socket.AF_INET6 if ':' in host else socket.AF_INET
            try:
                stack.enter_context(socket.create_server((host, port), family=family))
            except OSError as error:
                raise ValueError(f'Cannot bind {host}:{port}: {error}. Stop the old instance or choose another port.') from error


def healthy(host, port):
    host = {'0.0.0.0':'127.0.0.1', '::':'::1', '':'127.0.0.1'}.get(host, host)
    connection = http.client.HTTPConnection(host, port, timeout=.5)
    try:
        connection.request('GET', '/api/health')
        response = connection.getresponse()
        response.read()
        return response.status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def stop_all(children):
    for child in children:
        if child.poll() is None:
            child.terminate()
    deadline = time.monotonic() + 10
    for child in children:
        try:
            child.wait(timeout=max(.1, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='0.0.0.0')
    parser.add_argument('--port', type=port_number, default=4173)
    parser.add_argument('--admin-host', default='127.0.0.1')
    parser.add_argument('--admin-port', type=port_number, default=4174)
    parser.add_argument('--gpu-host', default='127.0.0.1')
    parser.add_argument('--services', type=service_selection, default=os.getenv('KAKA_SERVICES', '4173,4174'))
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    configured = {'user':(args.host, args.port), 'admin':(args.admin_host, args.admin_port), 'gpu':(args.gpu_host, 4175)}
    addresses = [configured[surface] for surface in args.services]
    if len({port for _, port in addresses}) != len(addresses):
        parser.error('Selected services must use different ports')
    try:
        if 'gpu' in args.services:
            check_gpu_assets()
        check_ports(addresses)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    if args.check:
        print(f'PASS: selected ports are available ({", ".join(f"{host}:{port}" for host, port in addresses)}); no services started.')
        return 0
    if 'gpu' in args.services:
        try:
            prepare_gpu_config()
        except (OSError, ValueError) as error:
            print(f'Unable to prepare GPU configuration: {error}', file=sys.stderr)
            return 1

    stopping = False

    def request_stop(_signum, _frame):
        nonlocal stopping
        stopping = True

    previous = {sig:signal.signal(sig, request_stop) for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    children = []
    try:
        for surface, (host, port) in zip(args.services, addresses):
            if stopping:
                return 0
            env = surface_environment(surface)
            websocket = ['--ws-max-size', '262144', '--ws-ping-interval', '30', '--ws-ping-timeout', '30'] if surface == 'gpu' else []
            children.append(subprocess.Popen(
                [sys.executable, '-m', 'uvicorn', 'backend.main:app', '--host', host,
                 '--port', str(port), '--workers', '1', '--no-access-log', *websocket],
                cwd=BACKEND, env=env, start_new_session=True))
            print(f'Starting {surface}: {host}:{port}', flush=True)
        deadline = time.monotonic() + 30
        ready = False
        while not stopping:
            for surface, child in zip(args.services, children):
                code = child.poll()
                if code is not None:
                    print(f'{surface} exited ({code}); stopping selected services.', file=sys.stderr)
                    return 1
            if not ready:
                if all(healthy(host, port) for host, port in addresses):
                    ready = True
                    print(f'READY: {", ".join(args.services)}. ' + ('GPU console and hub enabled; no local Agent started.' if 'gpu' in args.services else 'GPU services are not started.'), flush=True)
                elif time.monotonic() >= deadline:
                    print('Startup timed out; stopping selected services.', file=sys.stderr)
                    return 1
            time.sleep(.1 if ready else .25)
        return 0
    except OSError as error:
        print(f'Unable to start services: {error}', file=sys.stderr)
        return 1
    finally:
        stop_all(children)
        for sig, handler in previous.items():
            signal.signal(sig, handler)


if __name__ == '__main__':
    sys.exit(main())
