"""External group routing configuration; channel credentials never enter SQLite."""
import json
import os
from pathlib import Path
import re
import uuid
from urllib.parse import urlsplit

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
    channels: list[str] = Field(min_length=1, max_length=4)
    email_recipients: list[str] = Field(default_factory=list, max_length=20)
    engineering_ids: list[str] = Field(default_factory=list, max_length=100)
    wechat_use_global: bool = True
    mobile_key_files: list[Path] = Field(default_factory=list,max_length=20)
    mobile_key_envs: list[str] = Field(default_factory=list,max_length=20)
    mobile_use_global: bool = False
    dingtalk_file: Path | None = None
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
        if any(channel not in ('email','wechat','mobile','dingtalk') for channel in value):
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

    @field_validator('wechat_key_envs','mobile_key_envs')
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


def validate_max_button_url(value):
    value=value.strip()
    if not value:
        return ''
    if any(c.isspace() or ord(c)<32 or c in '<>\\' for c in value):
        raise ValueError('Invalid URL')
    parsed=urlsplit(value)
    if parsed.scheme!='https' or not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise ValueError('HTTPS URL required')
    if not re.fullmatch(r'[A-Za-z0-9.:-]+',parsed.hostname) or parsed.port == 0:
        raise ValueError('Invalid host or port')
    return value


class MaxButtonUpdate(BaseModel):
    model_config=ConfigDict(extra='forbid',hide_input_in_errors=True)
    revision: str = Field(pattern=r'^[a-f0-9]{64}$')
    url: str = Field(max_length=2048)

    _validate_url = field_validator('url')(validate_max_button_url)


class GroupDocument(BaseModel):
    model_config = ConfigDict(extra='forbid')
    max_button_url: str = Field(default='',max_length=2048)
    _validate_url = field_validator('max_button_url')(validate_max_button_url)
    groups: list[NotificationGroup] = Field(default_factory=list,max_length=50)

    @model_validator(mode='after')
    def unique_groups(self):
        if len({group.id for group in self.groups})!=len(self.groups):
            raise ValueError('Duplicate group id')
        if len({(group.id.startswith('person-'),group.name.casefold()) for group in self.groups})!=len(self.groups):
            raise ValueError('Duplicate group name')
        return self


class GroupUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid', hide_input_in_errors=True)
    revision: str = Field(pattern=r'^[a-f0-9]{64}$')
    name: str = Field(min_length=1,max_length=80)
    enabled: bool = True
    mode: str = Field(default='mock',pattern=r'^(live|mock)$')
    channels: list[str] = Field(min_length=1,max_length=4)
    email_recipients: list[str] = Field(default_factory=list,max_length=20)
    engineering_ids: list[str] = Field(default_factory=list,max_length=100)
    wechat_use_global: bool = True
    wechat_sendkeys: SecretStr | None = Field(default=None,max_length=12000)
    clear_wechat_keys: bool = False
    mobile_use_global: bool = False
    mobile_sendkeys: SecretStr | None = Field(default=None,max_length=12000)
    clear_mobile_keys: bool = False
    dingtalk_token: SecretStr | None = Field(default=None,max_length=256)
    dingtalk_secret: SecretStr | None = Field(default=None,max_length=256)
    clear_dingtalk: bool = False


def people_mode():
    return os.getenv('KAKA_NOTIFICATION_ROUTING','people') != 'groups'


def group_config_path():
    path=Path(os.getenv('KAKA_NOTIFICATION_GROUPS_CONFIG') or ROOT/'.local/notification-groups.yaml')
    if not path.is_absolute(): raise ConfigurationUnavailable()
    return path


def load_document():
    path=group_config_path()
    try:
        if path.exists() and path.stat().st_size>262144: raise ConfigurationUnavailable()
        raw=path.read_bytes() if path.exists() else b''
        data=yaml.safe_load(raw) if raw else {}
        document=GroupDocument.model_validate(data)
        for group,original in zip(document.groups,data.get('groups',[])):
            if 'wechat' in group.channels and 'mobile_key_files' not in original:
                migrate_serverchan(path,group)
        return path,document,revision(raw)
    except (OSError,ValueError,yaml.YAMLError) as error:
        raise ConfigurationUnavailable() from error


def sendkey(value):
    from .notifications import serverchan_endpoint
    value=value.strip()
    if serverchan_endpoint(value) is None:
        raise InvalidGroupConfiguration()
    return value


def read_serverchan_key(path,kind,source):
    if kind=='envs':
        return sendkey(os.getenv(source,''))
    source=path.parent/source
    if source.stat().st_size>4096:
        raise InvalidGroupConfiguration()
    return sendkey(source.read_text(encoding='utf-8-sig'))


def migrate_serverchan(path,group):
    for kind in ('files','envs'):
        old=getattr(group,'wechat_key_'+kind)
        new=getattr(group,'mobile_key_'+kind)
        for source in old[:]:
            try:
                key=read_serverchan_key(path,kind,source)
            except (OSError,ValueError):
                continue
            if key.startswith('scx-'):
                old.remove(source)
                new.append(source)
    if group.wechat_use_global and os.getenv('SERVERCHAN_SENDKEY','').strip().startswith('scx-'):
        group.mobile_use_global=True
        group.wechat_use_global=False
    if 'mobile' not in group.channels and (group.mobile_use_global or group.mobile_key_files or group.mobile_key_envs):
        group.channels.append('mobile')
        if not (group.wechat_use_global or group.wechat_key_files or group.wechat_key_envs):
            group.channels.remove('wechat')


def serverchan_destinations(path,group,channel):
    keys=[]
    if getattr(group,channel+'_use_global'):
        raw=os.getenv('SERVERCHAN_SENDKEY','').strip()
        if raw and raw.startswith('scx-')==(channel=='mobile'):
            keys.append(sendkey(raw))
    for kind in ('files','envs'):
        keys.extend(read_serverchan_key(path,kind,source) for source in getattr(group,channel+'_key_'+kind))
    return list(dict.fromkeys(k for k in keys if k.startswith('scx-')==(channel=='mobile')))


def dingtalk_credentials(path,group):
    if not group.dingtalk_file:
        raise InvalidGroupConfiguration()
    source=path.parent/group.dingtalk_file
    if source.stat().st_size>4096:
        raise InvalidGroupConfiguration()
    data=json.loads(source.read_text(encoding='utf-8'))
    if not isinstance(data,dict):
        raise InvalidGroupConfiguration()
    return validate_dingtalk(data.get('token'),data.get('secret'))


def validate_dingtalk(token,secret):
    if not isinstance(token,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,256}',token):
        raise InvalidGroupConfiguration()
    if not isinstance(secret,str) or not re.fullmatch(r'(?:SEC[A-Za-z0-9_-]{1,253})?',secret):
        raise InvalidGroupConfiguration()
    return {'token':token,'secret':secret}


def public_group(path,group):
    public=group.model_dump(exclude={'wechat_key_files','wechat_key_envs','dingtalk_file','mobile_key_files','mobile_key_envs'})
    try:
        public['dingtalk_configured']=bool(dingtalk_credentials(path,group))
    except (OSError,ValueError):
        public['dingtalk_configured']=False
    try:
        keys=serverchan_destinations(path,group,'wechat') if 'wechat' in group.channels else []
        public.update(wechat_configured=bool(keys),wechat_recipient_count=len(keys))
    except (OSError,ValueError):
        public.update(wechat_configured=False,wechat_recipient_count=0)
    public['private_key_count']=len(group.wechat_key_files)+len(group.wechat_key_envs)
    return public


def public_document():
    path,document,stamp=load_document()
    return {'items':[public_group(path,group) for group in document.groups
                     if group.id.startswith('person-')==people_mode()],
            'people_mode':people_mode(),'max_button_url':document.max_button_url,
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
            if group_id and (not previous or group_id.startswith('person-')!=people_mode()):raise KeyError(group_id)
            candidate=previous.model_dump(mode='json') if previous else {'id':('person-' if people_mode() else '')+uuid.uuid4().hex}
            candidate.update(data.model_dump(exclude_unset=True,exclude={'revision','wechat_sendkeys','clear_wechat_keys','mobile_sendkeys','clear_mobile_keys','dingtalk_token','dingtalk_secret','clear_dingtalk'}))
            for channel in ('wechat','mobile'):
                supplied=getattr(data,channel+'_sendkeys')
                secret_text=supplied.get_secret_value() if supplied else ''
                clear=getattr(data,'clear_'+channel+'_keys')
                if secret_text and clear:
                    raise InvalidGroupConfiguration()
                if clear:
                    candidate.update({channel+'_key_files':[],channel+'_key_envs':[]})
                if secret_text:
                    keys=list(dict.fromkeys(sendkey(line) for line in secret_text.splitlines() if line.strip()))
                    if not keys or len(keys)>20 or any(k.startswith('scx-')!=(channel=='mobile') for k in keys):
                        raise InvalidGroupConfiguration()
                    files=[(path.parent/('.kaka-notification-'+uuid.uuid4().hex+'.secret'),key) for key in keys]
                    secrets.extend(files)
                    candidate.update({channel+'_key_files':[file.name for file,_ in files],channel+'_key_envs':[]})
            token=data.dingtalk_token.get_secret_value().strip() if data.dingtalk_token else ''
            signing=data.dingtalk_secret.get_secret_value().strip() if data.dingtalk_secret else ''
            if (data.clear_dingtalk and (token or signing)) or (signing and not token):
                raise InvalidGroupConfiguration()
            if data.clear_dingtalk:
                candidate['dingtalk_file']=None
            if token:
                credentials=validate_dingtalk(token,signing)
                file=path.parent/('.kaka-notification-'+uuid.uuid4().hex+'.secret')
                secrets.append((file,json.dumps(credentials)))
                candidate['dingtalk_file']=file.name
            if 'dingtalk' in data.channels and data.mode=='live' and not token:
                if not candidate.get('dingtalk_file'):
                    raise InvalidGroupConfiguration()
                dingtalk_credentials(path,previous)
            if people_mode():
                if len(data.email_recipients)>1 or ('email' in data.channels)!=bool(data.email_recipients):
                    raise InvalidGroupConfiguration()
                candidate.update(engineering_ids=[],wechat_use_global=False,mobile_use_global=False)
                for channel in ('wechat','mobile'):
                    sources=candidate.get(channel+'_key_files',[])
                    if len(sources)>1 or (channel in data.channels)!=bool(sources):
                        raise InvalidGroupConfiguration()
            group=NotificationGroup.model_validate(candidate)
            groups=[group if item.id==group.id else item for item in document.groups]
            if not previous:groups.append(group)
            updated=GroupDocument(groups=groups,max_button_url=document.max_button_url)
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


def save_max_button(data):
    path=group_config_path()
    try:
        if is_read_only(path):
            raise ConfigurationUnavailable()
        path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        with configuration_lock(path):
            _,document,stamp=load_document()
            if stamp!=data.revision:
                raise ConfigurationConflict()
            document.max_button_url=data.url
            text=yaml.safe_dump(document.model_dump(mode='json'),allow_unicode=True,sort_keys=False)
            if len(text.encode())>262144:
                raise InvalidGroupConfiguration()
            atomic_document(path,text)
            return {'url':data.url,'revision':revision(path.read_bytes())}
    except (OSError,yaml.YAMLError) as error:
        raise ConfigurationUnavailable() from error


def change_person(person_id,stamp,enabled):
    path=group_config_path()
    try:
        if not people_mode() or not person_id.startswith('person-'):
            raise KeyError(person_id)
        if is_read_only(path):
            raise ConfigurationUnavailable()
        path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        with configuration_lock(path):
            _,document,current=load_document()
            if current!=stamp:
                raise ConfigurationConflict()
            person=next((g for g in document.groups if g.id==person_id),None)
            if person is None:
                raise KeyError(person_id)
            if enabled is None:
                document.groups.remove(person)
            else:
                person.enabled=enabled
            atomic_document(path,yaml.safe_dump(document.model_dump(mode='json'),allow_unicode=True,sort_keys=False))
            return {'revision':revision(path.read_bytes())}
    except (OSError,yaml.YAMLError) as error:
        raise ConfigurationUnavailable() from error
