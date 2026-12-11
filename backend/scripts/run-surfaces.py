"""Supervise the two business surfaces; never start GPU services."""
import argparse
from contextlib import ExitStack
import http.client
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

BACKEND = Path(__file__).resolve().parents[1]


def port_number(value):
    try:
        port = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError('Port must be an integer') from error
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError('Port must be between 1 and 65535')
    return port


def check_ports(addresses):
    # Hold both reservations until validation completes. Never kill an existing listener.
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
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    if args.port == args.admin_port:
        parser.error('Creative and administration ports must be different')
    addresses = [(args.host, args.port), (args.admin_host, args.admin_port)]
    try:
        check_ports(addresses)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    if args.check:
        print('PASS: both business ports are available; no services started.')
        return 0

    stopping = False

    def request_stop(_signum, _frame):
        nonlocal stopping
        stopping = True

    previous = {sig:signal.signal(sig, request_stop) for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    children = []
    try:
        for surface, (host, port) in zip(('user', 'admin'), addresses):
            if stopping:
                return 0
            env = {**os.environ, 'KAKA_SURFACE':surface}
            children.append(subprocess.Popen(
                [sys.executable, '-m', 'uvicorn', 'backend.main:app', '--host', host,
                 '--port', str(port), '--workers', '1', '--no-access-log'],
                cwd=BACKEND, env=env, start_new_session=True))
            print(f'Starting {surface}: {host}:{port}', flush=True)
        deadline = time.monotonic() + 30
        ready = False
        while not stopping:
            for surface, child in zip(('user', 'admin'), children):
                code = child.poll()
                if code is not None:
                    print(f'{surface} exited ({code}); stopping both services.', file=sys.stderr)
                    return 1
            if not ready:
                if all(healthy(host, port) for host, port in addresses):
                    ready = True
                    print('READY: creative workspace and account administration. GPU services are not started.', flush=True)
                elif time.monotonic() >= deadline:
                    print('Startup timed out; stopping both services.', file=sys.stderr)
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
