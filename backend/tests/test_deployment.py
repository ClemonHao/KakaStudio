"""Release integrity checks and production-safe administrator bootstrap."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from backend import database, init_admin

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('deployment_check', ROOT/'backend/scripts/check-deployment.py')
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)

class DeploymentTest(unittest.TestCase):
    def test_ip_environment_file_has_only_valid_assignments(self):
        import re
        lines = (ROOT/'deploy/linux/server.env.example').read_text().splitlines()
        values = {}
        for line in lines:
            if not line.strip() or line.lstrip().startswith('#'):
                continue
            self.assertRegex(line, r'^[A-Z][A-Z0-9_]*=[^\r\n]*$')
            key, value = line.split('=', 1)
            self.assertNotIn(key, values)
            values[key] = value
        self.assertEqual(values['KAKA_SECURE_COOKIE'], '0')
        self.assertEqual(values['KAKA_DB_PATH'], '/srv/kakastudio/backend/.local/kaka.sqlite3')

    def test_built_release_is_complete(self):
        files = check.release_assets(ROOT)
        self.assertIn('director/builtin-assets/humanoid-generic.glb', files)
        self.assertTrue(any(name.startswith('director/assets/') and name.endswith('.js') for name in files))

    def test_partial_and_corrupt_uploads_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copytree(ROOT/'frontend/dist', root/'frontend/dist')
            model = root/'frontend/dist/director/builtin-assets/actions.glb'
            model.write_bytes(b'corrupt upload')
            with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                check.release_assets(root)
            model.unlink()
            with self.assertRaisesRegex(ValueError, 'Missing deployment asset'):
                check.release_assets(root)

    def test_empty_manifest_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copytree(ROOT/'frontend/dist', root/'frontend/dist')
            (root/'frontend/dist/director/release-manifest.json').write_text(json.dumps({'version':1, 'sha256':{}}))
            with self.assertRaisesRegex(ValueError, 'Invalid or empty'):
                check.release_assets(root)

    def test_bootstrap_uses_random_password_and_preserves_existing_admin(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(database, 'DB_PATH', root/'.local/kaka.sqlite3'), patch.object(init_admin, 'ROOT', root), contextlib.redirect_stdout(io.StringIO()):
                init_admin.main()
                credential = root/'.local/bootstrap-admin.txt'
                content = credential.read_text()
                password = content.split('密码：',1)[1].splitlines()[0]
                self.assertGreaterEqual(len(password), 24)
                self.assertEqual(credential.stat().st_mode & 0o777, 0o600)
                with database.db() as connection:
                    saved = connection.execute('SELECT password_hash FROM users WHERE username="admin"').fetchone()[0]
                    self.assertTrue(database.password_matches(password, saved))
                    self.assertFalse(database.password_matches('admin', saved))
                init_admin.main()
                self.assertEqual(credential.read_text(), content)
