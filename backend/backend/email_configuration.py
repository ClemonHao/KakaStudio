"""Administrator-managed external email configuration, separate from business data."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import tempfile
import uuid

from pydantic import BaseModel, ConfigDict, Field, SecretStr
import yaml

from .database import ROOT
from .email_notifications import DEFAULT_SENDER_NAME, EmailSettings


class ConfigurationConflict(Exception):
    pass


class ConfigurationUnavailable(Exception):
    pass


class InvalidEmailConfiguration(ValueError):
    pass


class EmailConfigurationUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid', hide_input_in_errors=True)
    revision: str = Field(pattern=r'^[a-f0-9]{64}$')
    enabled: bool
    mode: str = Field(pattern=r'^(smtp|mock)$')
    sender: str | None = Field(default=None, max_length=254)
    sender_name: str = Field(default=DEFAULT_SENDER_NAME, max_length=100)
    recipients: list[str] = Field(default_factory=list, max_length=20)
    smtp_host: str | None = Field(default=None, max_length=253)
    smtp_port: int = Field(default=587, ge=1, le=65535)
    security: str = Field(default='starttls', pattern=r'^(starttls|ssl)$')
    username: str | None = Field(default=None, max_length=320)
    password: SecretStr | None = Field(default=None, max_length=4096)
    clear_password: bool = False


EDITABLE_FIELDS = ('enabled', 'mode', 'sender', 'sender_name', 'recipients', 'smtp_host', 'smtp_port', 'security', 'username')


def config_path():
    path = Path(os.getenv('KAKA_EMAIL_CONFIG') or ROOT / '.local/email.yaml')
    if not path.is_absolute():
        raise ConfigurationUnavailable()
    return path


def read_document(path):
    try:
        if not path.exists():
            return b''
        if path.stat().st_size > 65536:
            raise ConfigurationUnavailable()
        return path.read_bytes()
    except OSError as error:
        raise ConfigurationUnavailable() from error


def parse_document(raw):
    return EmailSettings.model_validate(yaml.safe_load(raw)) if raw else EmailSettings()


def revision(raw):
    return hashlib.sha256(raw).hexdigest()


def is_read_only(path):
    if path.is_symlink():
        return True
    parent = path.parent
    while not parent.exists() and parent != parent.parent:
        parent = parent.parent
    return (not os.access(parent, os.W_OK) or
            (path.exists() and (not os.access(path, os.W_OK) or not path.stat().st_mode & 0o222)))


def resolved_settings(path, settings):
    settings = settings.model_copy(deep=True)
    if settings.password_file and not settings.password_file.is_absolute():
        settings.password_file = path.parent / settings.password_file
    return settings


def public_configuration():
    path = config_path()
    raw = read_document(path)
    error = None
    try:
        settings = parse_document(raw)
    except (ValueError, yaml.YAMLError):
        settings = EmailSettings()
        error = 'email_configuration_unavailable'
    source = 'environment' if settings.password_env else 'file' if settings.password_file else None
    password_configured = False
    if source:
        try:
            password_configured = bool(resolved_settings(path, settings).password())
        except (OSError, ValueError):
            pass
    return {'settings': {key: getattr(settings, key) for key in EDITABLE_FIELDS},
            'revision': revision(raw), 'password_configured': password_configured,
            'password_source': source, 'read_only': is_read_only(path), 'error_code': error}


@contextmanager
def configuration_lock(path):
    """Serialize writers across admin processes on Windows, Linux and macOS."""
    descriptor = os.open(str(path) + '.lock', os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(descriptor, 'r+b') as lock:
        if os.name == 'nt':
            import msvcrt
            if os.fstat(lock.fileno()).st_size == 0:
                lock.write(b'\0'); lock.flush()
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == 'nt':
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def atomic_document(path, text):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix='.' + path.name + '.', delete=False) as output:
            temporary = Path(output.name)
            os.chmod(temporary, 0o600)
            output.write(text)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()


def save_configuration(data):
    path = config_path()
    secret = None
    committed = False
    try:
        if is_read_only(path):
            raise ConfigurationUnavailable()
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with configuration_lock(path):
            raw = read_document(path)
            if revision(raw) != data.revision:
                raise ConfigurationConflict()
            try:
                current = parse_document(raw)
            except (ValueError, yaml.YAMLError):
                current = EmailSettings()
            candidate = current.model_dump(mode='json')
            updates = data.model_dump(include=set(EDITABLE_FIELDS))
            if 'sender_name' not in data.model_fields_set:
                updates.pop('sender_name', None)
            candidate.update(updates)
            for key in ('sender', 'smtp_host', 'username'):
                candidate[key] = candidate[key].strip() if candidate[key] else None
            password = data.password.get_secret_value() if data.password else ''
            if data.clear_password and password:
                raise InvalidEmailConfiguration()
            if data.clear_password or not candidate['username']:
                candidate.update(password_env=None, password_file=None)
            if password:
                if not candidate['username'] or any(c in password for c in '\r\n\0') or len(password.encode()) > 4096:
                    raise InvalidEmailConfiguration()
                # A new filename prevents old config readers from using a newly
                # rotated secret. Old managed secrets are retained for in-flight work.
                secret = path.parent / ('.kaka-email-' + uuid.uuid4().hex + '.secret')
                candidate.update(password_env=None, password_file=secret.name)
            try:
                settings = EmailSettings.model_validate(candidate)
                if secret:
                    with os.fdopen(os.open(secret, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w', encoding='utf-8') as output:
                        output.write(password)
                        output.flush()
                        os.fsync(output.fileno())
                if settings.enabled and settings.mode == 'smtp':
                    resolved_settings(path, settings).password()
            except (ValueError, yaml.YAMLError) as error:
                raise InvalidEmailConfiguration() from error
            atomic_document(path, yaml.safe_dump(settings.model_dump(mode='json'), allow_unicode=True, sort_keys=False))
            committed = True
            return public_configuration()
    except OSError as error:
        raise ConfigurationUnavailable() from error
    finally:
        if secret and not committed:
            try:
                secret.unlink(missing_ok=True)
            except OSError:
                pass
