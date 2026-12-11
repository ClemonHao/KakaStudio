"""External group routing configuration; channel credentials never enter SQLite."""
import os
from pathlib import Path
import re
import uuid

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
import yaml

from .database import ROOT
from .email_configuration import (ConfigurationConflict, ConfigurationUnavailable,
    atomic_document, configuration_lock, is_read_only, revision)
from .email_notifications import mailbox


class InvalidGroupConfiguration(ValueError):
    pass


class NotificationGroup(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,64}$')
    name: str = Field(min_length=1, max_length=80)
    enabled: bool = True
    mode: str = Field(default='mock', pattern=r'^(live|mock)$')
    channels: list[str] = Field(min_length=1, max_length=2)
    email_recipients: list[str] = Field(default_factory=list, max_length=20)
    engineering_ids: list[str] = Field(default_factory=list, max_length=100)
    wechat_use_global: bool = True
    wechat_key_files: list[Path] = Field(default_factory=list, max_length=20)
    wechat_key_envs: list[str] = Field(default_factory=list, max_length=20)

    @field_validator('name')
    @classmethod
    def clean_name(cls, value):
        if not value.strip() or any(ord(c)<32 or ord(c)==127 for c in value):
            raise ValueError('Invalid group name')
        return value.strip()

    @field_validator('channels')
    @classmethod
    def channels_supported(cls, value):
        if any(channel not in ('email','wechat') for channel in value):
            raise ValueError('Unsupported channel')
        return list(dict.fromkeys(value))

    @field_validator('email_recipients')
    @classmethod
    def recipients(cls, value):
        return list(dict.fromkeys(mailbox(address) for address in value))

    @field_validator('engineering_ids')
    @classmethod
    def engineering_keys(cls, value):
        if any(not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}', key) for key in value):
            raise ValueError('Invalid engineering id')
        return list(dict.fromkeys(value))

    @field_validator('wechat_key_envs')
    @classmethod
    def environment_keys(cls, value):
        if any(not re.fullmatch(r'[a-zA-Z_][a-zA-Z0-9_]*', key) for key in value):
            raise ValueError('Invalid secret source')
        return value

    @model_validator(mode='after')
    def destinations_required(self):
        if 'email' in self.channels and not self.email_recipients:
            raise ValueError('Email recipients required')
        if len(self.wechat_key_envs)+len(self.wechat_key_files)>20:
            raise ValueError('Too many WeChat destinations')
        return self


class GroupDocument(BaseModel):
    model_config = ConfigDict(extra='forbid')
    groups: list[NotificationGroup] = Field(default_factory=list,max_length=50)

    @model_validator(mode='after')
    def unique_groups(self):
        if len({group.id for group in self.groups})!=len(self.groups):
            raise ValueError('Duplicate group id')
        if len({group.name.casefold() for group in self.groups})!=len(self.groups):
            raise ValueError('Duplicate group name')
        return self


class GroupUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid', hide_input_in_errors=True)
    revision: str = Field(pattern=r'^[a-f0-9]{64}$')
    name: str = Field(min_length=1,max_length=80)
    enabled: bool = True
    mode: str = Field(default='mock',pattern=r'^(live|mock)$')
    channels: list[str] = Field(min_length=1,max_length=2)
    email_recipients: list[str] = Field(default_factory=list,max_length=20)
    engineering_ids: list[str] = Field(default_factory=list,max_length=100)
    wechat_use_global: bool = True
    wechat_sendkeys: SecretStr | None = Field(default=None,max_length=12000)
    clear_wechat_keys: bool = False


def group_config_path():
    path=Path(os.getenv('KAKA_NOTIFICATION_GROUPS_CONFIG') or ROOT/'.local/notification-groups.yaml')
    if not path.is_absolute(): raise ConfigurationUnavailable()
    return path


def load_document():
    path=group_config_path()
    try:
        if path.exists() and path.stat().st_size>262144: raise ConfigurationUnavailable()
        raw=path.read_bytes() if path.exists() else b''
        document=GroupDocument.model_validate(yaml.safe_load(raw)) if raw else GroupDocument()
        return path,document,revision(raw)
    except (OSError,ValueError,yaml.YAMLError) as error:
        raise ConfigurationUnavailable() from error


def sendkey(value):
    if not re.fullmatch(r'SCT[A-Za-z0-9_-]{1,509}',value):
        raise InvalidGroupConfiguration()
    return value


def wechat_destinations(path,group):
    keys=[]
    if group.wechat_use_global:
        keys.append(sendkey(os.getenv('SERVERCHAN_SENDKEY','')))
    for source in group.wechat_key_files:
        source=source if source.is_absolute() else path.parent/source
        if source.stat().st_size>4096: raise InvalidGroupConfiguration()
        keys.append(sendkey(source.read_text(encoding='utf-8-sig').strip()))
    for variable in group.wechat_key_envs:
        keys.append(sendkey(os.getenv(variable,'')))
    return list(dict.fromkeys(keys))


def public_group(path,group):
    public=group.model_dump(exclude={'wechat_key_files','wechat_key_envs'})
    try:
        keys=wechat_destinations(path,group) if 'wechat' in group.channels else []
        public.update(wechat_configured=bool(keys),wechat_recipient_count=len(keys))
    except (OSError,ValueError):
        public.update(wechat_configured=False,wechat_recipient_count=0)
    public['private_key_count']=len(group.wechat_key_files)+len(group.wechat_key_envs)
    return public


def public_document():
    path,document,stamp=load_document()
    return {'items':[public_group(path,group) for group in document.groups],
            'revision':stamp,'read_only':is_read_only(path)}


def save_group(data,group_id=None):
    path=group_config_path();secrets=[];committed=False
    try:
        if is_read_only(path):raise ConfigurationUnavailable()
        path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        with configuration_lock(path):
            _,document,stamp=load_document()
            if stamp!=data.revision:raise ConfigurationConflict()
            previous=next((group for group in document.groups if group.id==group_id),None)
            if group_id and not previous:raise KeyError(group_id)
            candidate=previous.model_dump(mode='json') if previous else {'id':uuid.uuid4().hex}
            candidate.update(data.model_dump(exclude={'revision','wechat_sendkeys','clear_wechat_keys'}))
            secret_text=data.wechat_sendkeys.get_secret_value() if data.wechat_sendkeys else ''
            if secret_text and data.clear_wechat_keys:raise InvalidGroupConfiguration()
            if data.clear_wechat_keys:candidate.update(wechat_key_files=[],wechat_key_envs=[])
            if secret_text:
                keys=list(dict.fromkeys(sendkey(line.strip()) for line in secret_text.splitlines() if line.strip()))
                if not keys or len(keys)>20:raise InvalidGroupConfiguration()
                secrets=[(path.parent/('.kaka-notification-'+uuid.uuid4().hex+'.secret'),key) for key in keys]
                candidate.update(wechat_key_files=[file.name for file,_ in secrets],wechat_key_envs=[])
            group=NotificationGroup.model_validate(candidate)
            groups=[group if item.id==group.id else item for item in document.groups]
            if not previous:groups.append(group)
            updated=GroupDocument(groups=groups)
            text=yaml.safe_dump(updated.model_dump(mode='json'),allow_unicode=True,sort_keys=False)
            if len(text.encode())>262144:raise InvalidGroupConfiguration()
            for file,value in secrets:
                with os.fdopen(os.open(file,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'w',encoding='utf-8') as output:
                    output.write(value);output.flush();os.fsync(output.fileno())
            atomic_document(path,text)
            committed=True
            return {'group':public_group(path,group),'revision':revision(path.read_bytes())}
    except (OSError,yaml.YAMLError) as error:raise ConfigurationUnavailable() from error
    finally:
        if not committed:
            for file,_ in secrets:
                try:file.unlink(missing_ok=True)
                except OSError:pass
