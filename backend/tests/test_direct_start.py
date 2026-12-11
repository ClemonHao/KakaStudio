"""Exercise the foreground launcher against disposable application data."""
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.request import urlopen
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parents[2]

@unittest.skipUnless(os.name == 'posix', 'POSIX shell entry point')
class DirectStartTest(unittest.TestCase):
    def test_help_and_invalid_options_do_not_start_services(self):
        result = subprocess.run(['sh', str(ROOT/'start.sh'), '--help'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0)
        for args in (['--port', '0'], ['--port', 'abc'], ['--install', '--check'], ['--gpu'], ['--admin-port', 'abc'], ['--port', '4174']):
            with self.subTest(args=args):
                result = subprocess.run(['sh', str(ROOT/'start.sh'), *args], capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)

    def test_foreground_serves_frontend_and_business_api_without_gpu(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copy2(ROOT/'start.sh', root/'start.sh')
            (root/'backend').mkdir()
            shutil.copytree(ROOT/'backend/backend', root/'backend/backend', ignore=shutil.ignore_patterns('__pycache__'))
            shutil.copytree(ROOT/'backend/scripts', root/'backend/scripts', ignore=shutil.ignore_patterns('__pycache__'))
            (root/'backend/.venv').symlink_to(Path(sys.prefix), target_is_directory=True)
            (root/'backend/gpu-manager').symlink_to(ROOT/'backend/gpu-manager', target_is_directory=True)
            (root/'frontend').mkdir()
            (root/'frontend/dist').symlink_to(ROOT/'frontend/dist', target_is_directory=True)
            with socket.socket() as listener, socket.socket() as admin_listener:
                listener.bind(('127.0.0.1', 0))
                admin_listener.bind(('127.0.0.1', 0))
                port = listener.getsockname()[1]
                admin_port = admin_listener.getsockname()[1]
            env = {**os.environ, 'KAKA_SURFACE':'gpu', 'KAKA_SECURE_COOKIE':'0',
                   'KAKA_DB_PATH':str(root/'backend/.local/kaka.sqlite3'),
                   'KAKA_EMAIL_CONFIG':str(root/'backend/.local/email.yaml'),
                   'KAKA_NOTIFICATION_GROUPS_CONFIG':str(root/'backend/.local/groups.yaml'),
                   'KAKA_CANDIDATE_ROOT':str(root/'backend/.local/candidates'),
                   'KAKA_GPU_STATE_DIR':str(root/'unexpected-gpu-state'),
                   'KAKA_GPU_MODULE_ROOT':str(ROOT/'backend/gpu-manager'),
                   'KAKA_FRONTEND_ROOT':str(ROOT/'frontend/dist'), 'SERVERCHAN_SENDKEY':''}
            args = ['sh', str(root/'start.sh'), '--host', '127.0.0.1', '--port', str(port), '--admin-port', str(admin_port)]
            check = subprocess.run([*args, '--check'], env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
            self.assertFalse((root/'backend/.local').exists())
            with socket.create_server(('127.0.0.1', admin_port)):
                busy = subprocess.run(args, env=env, capture_output=True, text=True, timeout=30)
                self.assertNotEqual(busy.returncode, 0)
                self.assertIn('Cannot bind', busy.stderr)
                self.assertFalse((root/'backend/.local').exists())
            with (root/'output.log').open('w+') as log:
                process = subprocess.Popen(args, env=env, stdout=log, stderr=log)
                try:
                    deadline = time.monotonic() + 30
                    while time.monotonic() < deadline:
                        if process.poll() is not None:
                            log.seek(0)
                            self.fail(log.read())
                        try:
                            for target_port in (port, admin_port):
                                with urlopen(f'http://127.0.0.1:{target_port}/api/health', timeout=1) as response:
                                    self.assertEqual(response.status, 200)
                            break
                        except (URLError, TimeoutError):
                            time.sleep(.1)
                    else:
                        self.fail('Startup timed out')
                    with urlopen(f'http://127.0.0.1:{port}/') as response:
                        self.assertIn('卡卡工坊', response.read().decode())
                    for path in ('/admin.html', '/api/gpu/agents'):
                        with self.assertRaises(HTTPError) as raised:
                            urlopen(f'http://127.0.0.1:{port}{path}')
                        self.assertEqual(raised.exception.code, 404)
                    with self.assertRaises(HTTPError) as raised:
                        urlopen(f'http://127.0.0.1:{port}/api/permissions')
                    self.assertEqual(raised.exception.code, 401)  # GPU surface would deny the route with 404.
                    with urlopen(f'http://127.0.0.1:{admin_port}/') as response:
                        self.assertIn('管理后台', response.read().decode())
                    with self.assertRaises(HTTPError) as raised:
                        urlopen(f'http://127.0.0.1:{admin_port}/api/gpu/agents')
                    self.assertEqual(raised.exception.code, 404)
                    self.assertFalse((root/'unexpected-gpu-state').exists())
                    self.assertTrue((root/'backend/.local/bootstrap-admin.txt').is_file())
                finally:
                    if process.poll() is None:
                        process.send_signal(signal.SIGINT)
                        try:
                            process.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait()
                self.assertEqual(process.returncode, 0)
                for target_port in (port, admin_port):
                    with self.assertRaises(URLError):
                        urlopen(f'http://127.0.0.1:{target_port}/api/health', timeout=1)

    def test_unexpected_exit_stops_the_other_surface(self):
        import importlib.util
        from unittest.mock import MagicMock, patch
        spec = importlib.util.spec_from_file_location('surface_runner', ROOT/'backend/scripts/run-surfaces.py')
        runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runner)
        failed, running = MagicMock(), MagicMock()
        failed.poll.return_value = 1
        running.poll.return_value = None
        with patch.object(runner, 'check_ports'), patch.object(runner.subprocess, 'Popen', side_effect=[failed, running]) as spawn, patch.object(runner.sys, 'argv', ['run-surfaces.py']):
            self.assertEqual(runner.main(), 1)
        running.terminate.assert_called_once()
        running.wait.assert_called_once()
        self.assertEqual([call.kwargs['env']['KAKA_SURFACE'] for call in spawn.call_args_list], ['user','admin'])
