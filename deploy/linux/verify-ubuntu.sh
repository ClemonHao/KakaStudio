#!/bin/bash
# Disposable Linux container verification only. Never run this on a live server.
set -eu
if [ ! -f /.dockerenv ] || [ ! -d /source ]; then
    echo "Only run in a disposable verification container with /source." >&2
    exit 1
fi
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3 python3-venv nginx systemd > /tmp/packages.log
python3 -m venv /tmp/kaka-venv
/tmp/kaka-venv/bin/pip install -q -r /source/backend/requirements.txt pytest
/tmp/kaka-venv/bin/pip check
mkdir -p /srv/kakastudio/backend/.venv/bin /srv/kakastudio/backend/.local
ln -s /tmp/kaka-venv/bin/python /srv/kakastudio/backend/.venv/bin/python
useradd --system kaka
systemd-analyze verify /source/deploy/linux/kaka-web.service /source/deploy/linux/kaka-admin.service
cp /source/deploy/linux/nginx-ip.conf /etc/nginx/sites-enabled/kaka
rm /etc/nginx/sites-enabled/default
nginx -t
cd /source/backend
PYTHONDONTWRITEBYTECODE=1 /tmp/kaka-venv/bin/python -m pytest -p no:cacheprovider tests -q
KAKA_DB_PATH=/tmp/kaka-test.sqlite3 KAKA_EMAIL_CONFIG=/tmp/email.yaml KAKA_NOTIFICATION_GROUPS_CONFIG=/tmp/groups.yaml PYTHONDONTWRITEBYTECODE=1 /tmp/kaka-venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 4173 --workers 1 --proxy-headers --forwarded-allow-ips 127.0.0.1 --no-access-log > /tmp/kaka-server.log 2>&1 &
nginx
/tmp/kaka-venv/bin/python - <<'PY'
import time
import urllib.request
for attempt in range(30):
    try:
        with urllib.request.urlopen('http://127.0.0.1/api/health', timeout=2) as response:
            print(response.read().decode())
        break
    except OSError:
        if attempt == 29:
            raise
        time.sleep(1)
PY
/tmp/kaka-venv/bin/python scripts/check-deployment.py --url http://127.0.0.1
uname -m
