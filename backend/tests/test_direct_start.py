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
        for args in (['--port', '0'], ['--port', 'abc'], ['--install', '--check'], ['--gpu'], ['--admin-port', 'abc'], ['--port', '4174'],
                     ['--services'], ['--services', ''], ['--services', '4176'], ['--services', '4173,4173'],
                     ['--services', ',4173'], ['--services', '4173,'], ['--services', '4173,,4175'],
                     ['--services', '4173,4175', '--port', '4175']):
            with self.subTest(args=args):
                result = subprocess.run(['sh', str(ROOT/'start.sh'), *args], capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)

    def test_all_service_combinations_only_spawn_selected_surfaces(self):
        import importlib.util
        import itertools
        from unittest.mock import MagicMock, patch
        spec = importlib.util.spec_from_file_location('selected_runner', ROOT/'backend/scripts/run-surfaces.py')
        runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runner)
        for size in (1, 2, 3):
            for selection in itertools.combinations(('4173', '4174', '4175'), size):
                with self.subTest(selection=selection):
                    children = [MagicMock() for _ in selection]
                    children[0].poll.return_value = 1
                    for child in children[1:]:
                        child.poll.return_value = None
                    args = ['run-surfaces.py', '--services', ','.join(selection)]
                    with patch.object(runner, 'check_ports') as ports, patch.object(runner, 'check_gpu_assets') as gpu_check, patch.object(runner, 'prepare_gpu_config') as prepare, patch.object(runner.subprocess, 'Popen', side_effect=children) as spawn, patch.object(runner.sys, 'argv', args):
                        self.assertEqual(runner.main(), 1)  # Simulated process exit exercises cleanup.
                    self.assertEqual([port for _, port in ports.call_args.args[0]], [int(port) for port in selection])
                    self.assertEqual([call.kwargs['env']['KAKA_SURFACE'] for call in spawn.call_args_list], [runner.SURFACES[item] for item in selection])
                    self.assertEqual(gpu_check.call_count, int('4175' in selection))
                    self.assertEqual(prepare.call_count, int('4175' in selection))
                    for child in children[1:]:
                        child.terminate.assert_called_once()
                    for call in spawn.call_args_list:
                        if call.kwargs['env']['KAKA_SURFACE'] == 'gpu':
                            self.assertIn('--ws-ping-interval', call.args[0])
                            self.assertIn('KAKA_GPU_STATE_DIR', call.kwargs['env'])
                            self.assertIn('gpu-manager', call.kwargs['env']['PYTHONPATH'])

    def test_environment_selection_and_check_only_validate_enabled_ports(self):
        import importlib.util
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location('check_runner', ROOT/'backend/scripts/run-surfaces.py')
        runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runner)
        with patch.dict(os.environ, {'KAKA_SERVICES':'4174'}), patch.object(runner, 'check_ports') as ports, patch.object(runner, 'check_gpu_assets') as gpu_check, patch.object(runner.subprocess, 'Popen') as spawn:
            with patch.object(runner.sys, 'argv', ['run-surfaces.py', '--check', '--port', '4174']):
                self.assertEqual(runner.main(), 0)  # Disabled creative port may match admin.
                ports.assert_called_with([('127.0.0.1', 4174)])
            with patch.object(runner.sys, 'argv', ['run-surfaces.py', '--services', '4173', '--check']):
                self.assertEqual(runner.main(), 0)  # CLI overrides environment.
                ports.assert_called_with([('0.0.0.0', 4173)])
            spawn.assert_not_called()
            gpu_check.assert_not_called()

    def test_missing_gpu_config_is_initialized_only_on_real_start_without_overwriting(self):
        import importlib.util
        from unittest.mock import patch
        import yaml
        spec = importlib.util.spec_from_file_location('initializing_runner', ROOT/'backend/scripts/run-surfaces.py')
        runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runner)
        with tempfile.TemporaryDirectory() as directory:
            backend = Path(directory)
            config = backend/'config/local.yaml'
            token = backend/'.runtime/secrets/api_token'
            env = {'KAKA_GPU_CONFIG':str(config), 'KAKA_GPU_MODULE_ROOT':str(ROOT/'backend/gpu-manager')}
            with patch.object(runner, 'BACKEND', backend), patch.dict(os.environ, env), patch.object(runner, 'check_ports'), patch.object(runner.sys, 'argv', ['run-surfaces.py', '--services', '4175', '--check']):
                self.assertEqual(runner.main(), 0)
                self.assertFalse(config.exists())
                self.assertFalse(token.exists())
                runner.prepare_gpu_config()
                initial_config, initial_token = config.read_bytes(), token.read_bytes()
                values = yaml.safe_load(initial_config)
                self.assertEqual(values['gpus'], [])
                self.assertFalse(values['mock_api_enabled'])
                self.assertEqual(values['clients'][0]['token_file'], str(token.resolve()))
                self.assertEqual(len(initial_token.strip()), 64)
                self.assertEqual(config.stat().st_mode & 0o777, 0o600)
                self.assertEqual(token.stat().st_mode & 0o777, 0o600)
                runner.check_gpu_assets()  # Generated settings satisfy the submodule schema.
                config.write_bytes(initial_config + b'\n# operator-owned settings\n')
                runner.prepare_gpu_config()
                self.assertEqual(config.read_bytes(), initial_config + b'\n# operator-owned settings\n')
                self.assertEqual(token.read_bytes(), initial_token)
            with patch.object(runner, 'BACKEND', backend), patch.dict(os.environ, {**env, 'KAKA_GPU_CONFIG':str(backend/'custom/missing.yaml')}):
                with self.assertRaisesRegex(ValueError, 'Missing custom GPU configuration'):
                    runner.check_gpu_assets()
                self.assertFalse((backend/'custom').exists())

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

            # An occupied, disabled admin port must not prevent a creative-only start.
            with socket.create_server(('127.0.0.1', admin_port)), (root/'single-output.log').open('w+') as log:
                single_args = [*args, '--services', '4173']
                check = subprocess.run([*single_args, '--check'], env=env, capture_output=True, text=True, timeout=30)
                self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
                process = subprocess.Popen(single_args, env=env, stdout=log, stderr=log)
                try:
                    deadline = time.monotonic() + 30
                    while time.monotonic() < deadline:
                        if process.poll() is not None:
                            log.seek(0)
                            self.fail(log.read())
                        try:
                            with urlopen(f'http://127.0.0.1:{port}/api/health', timeout=1) as response:
                                self.assertEqual(response.status, 200)
                            break
                        except (URLError, TimeoutError):
                            time.sleep(.1)
                    else:
                        self.fail('Creative-only startup timed out')
                    self.assertFalse((root/'unexpected-gpu-state').exists())
                finally:
                    if process.poll() is None:
                        process.send_signal(signal.SIGINT)
                        try:
                            process.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait()
                self.assertEqual(process.returncode, 0)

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
