"""Read-only release checks; run using the deployment virtual environment."""
import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import re
import sys
from urllib.request import urlopen
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parents[2]

def release_assets(root):
    dist = root / 'frontend/dist'
    files = ['index.html', 'admin.html', 'app.js', 'accounts.js', 'director-embed.js',
             'creation-modes.js', 'creation-modes.css', 'select-controls.css', 'director/index.html', 'director/LICENSE',
             'director/builtin-assets/catalog.json', 'director/builtin-assets/humanoid-generic.glb',
             'director/builtin-assets/actions.glb']
    for name in files:
        if not (dist / name).is_file():
            raise ValueError(f'Missing deployment asset: {name}')
    director = (dist / 'director/index.html').read_text(encoding='utf-8')
    files += [value.lstrip('/') for value in re.findall(r'(?:src|href)="(/director/assets/[^"?]+)', director)]
    if not any(name.endswith('.js') for name in files):
        raise ValueError('Director JS bundle is missing; run npm ci && npm run build in frontend/director')
    manifest = dist / 'director/release-manifest.json'
    if not manifest.is_file():
        raise ValueError('Director release manifest missing; rebuild director')
    data = json.loads(manifest.read_text())
    checksums = data.get('sha256')
    if data.get('version') != 1 or not isinstance(checksums, dict) or not checksums:
        raise ValueError('Invalid or empty director release manifest')
    for name, expected in checksums.items():
        if not name or '..' in Path(name).parts or Path(name).is_absolute():
            raise ValueError('Invalid release manifest path')
        path = dist / 'director' / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f'Director release checksum mismatch: {name}')
        files.append('director/' + name)
    for name in files:
        if not (dist / name).is_file():
            raise ValueError(f'Missing bundle asset: {name}')
    return sorted(set(files))

def check_http(base, files):
    if not re.fullmatch(r'https?://[^/?#]+/?', base):
        raise ValueError('--url must be a domain root, e.g. https://studio.example.com')
    base = base.rstrip('/')
    for name in sorted(set(['api/health', 'index.html', 'director/index.html'] + files) - {'admin.html'}):
        try:
            response = urlopen(base + '/' + name, timeout=20)
        except HTTPError as error:
            raise ValueError(f'HTTP {error.code}: /{name}') from error
        with response:
            body = response.read()
            if response.status != 200:
                raise ValueError(f'HTTP failed: {name}')
            if name == 'api/health' and json.loads(body).get('status') != 'ok':
                raise ValueError('Backend health check failed')
            if name == 'director/index.html':
                if response.headers.get('X-Frame-Options', '').upper() != 'SAMEORIGIN':
                    raise ValueError('Director blocked by framing header; preserve SAMEORIGIN')
                if response.headers.get('Content-Security-Policy') != "frame-ancestors 'self'":
                    raise ValueError('Director frame-ancestors policy missing or overridden')
            if name.startswith('director/') and name != 'director/index.html':
                if body != (ROOT / 'frontend/dist' / name).read_bytes():
                    raise ValueError(f'Remote asset differs from this release: {name}')
    for path in ('/.local/kaka.sqlite3', '/backend/main.py'):
        try:
            with urlopen(base + path, timeout=20) as response:
                if response.status == 200:
                    raise ValueError(f'Private server path is publicly accessible: {path}')
        except HTTPError as error:
            if error.code not in (403, 404):
                raise ValueError(f'Unexpected private-path response: {error.code}') from error

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', help='Optional running service root URL; checks files and response headers')
    args = parser.parse_args()
    try:
        if sys.version_info < (3, 12):
            raise ValueError('Python 3.12+ required')
        for package in ('fastapi', 'uvicorn', 'pydantic', 'PyYAML', 'httpx'):
            importlib.metadata.version(package)
        assets = release_assets(ROOT)
        if not (ROOT / 'backend/gpu-manager/requirements.lock').is_file():
            raise ValueError('GPU submodule missing; run git submodule update --init --recursive')
        characters = ROOT / 'backend/backend/private-assets/characters'
        for name in ('lele', 'ruby', 'bingbing', 'paopao', 'shasha', 'kaka'):
            if not (characters / (name + '.png')).is_file():
                raise ValueError(f'Missing character image: {name}.png')
        if args.url:
            check_http(args.url, assets)
        print(f'PASS: Python dependencies, {len(assets)} static assets, director checksums, submodule and character files')
        if args.url:
            print('PASS: HTTP health, director resources, embedding policy and private-path checks')
        print('Browser acceptance still required: WebGL editing, JSON import/export, PNG export and login via the chosen public IP / HTTPS origin.')
        return 0
    except (ValueError, OSError, KeyError, importlib.metadata.PackageNotFoundError, URLError) as error:
        print(f'FAIL: {error}', file=sys.stderr)
        return 1

if __name__ == '__main__':
    sys.exit(main())
