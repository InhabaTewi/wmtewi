from __future__ import annotations
import json
from datetime import UTC, datetime
from typing import Any
from sqlalchemy import select
from sqlalchemy.orm import Session
from packages.persistence.models import CharacterCard, DialogueConfigRevision, DialogueProviderConfig, DialogueProviderProfile, DialogueSharedConfig, User
from packages.schemas.shared_config import ProfilePatch, ProfileRead, ProfileWrite, ProviderConfigPatch, ProviderConfigRead, SharedConfigPatch, SharedConfigRead

class ConfigError(ValueError): pass

def mask(value: str | None) -> str | None:
    if not value: return value
    return f'{value[:2]}***' if len(value) > 2 else '***'
def mask_url(value: str | None) -> str | None:
    if not value: return value
    if '@' in value or '?' in value: return '[configured]'
    return value.split('://')[0] + '://[configured]' if '://' in value else '[configured]'

class SharedConfigService:
    def __init__(self, session: Session): self.session = session
    def shared(self) -> DialogueSharedConfig:
        config = self.session.scalar(select(DialogueSharedConfig).limit(1))
        if config is None:
            profile = DialogueProviderProfile(profile_id='default', name='Default', is_active=True, status='active')
            self.session.add(profile); self.session.flush()
            config = DialogueSharedConfig(active_profile_id=profile.id)
            self.session.add(config); self.session.flush()
        return config
    def read_shared(self, config: DialogueSharedConfig | None = None) -> SharedConfigRead:
        item = config or self.shared(); profile = self.session.get(DialogueProviderProfile, item.active_profile_id) if item.active_profile_id else None
        return SharedConfigRead(history_limit=item.history_limit, default_provider=item.default_provider, default_model=item.default_model, default_display_model_id=item.default_display_model_id, provider_mode=item.provider_mode, fallback_policy=item.fallback_policy, timeout_config=item.timeout_config, retry_config=item.retry_config, embedding_provider=item.embedding_provider, embedding_model=item.embedding_model, embedding_dimension=item.embedding_dimension, memory_config=item.memory_config, airi_modules=item.airi_modules, active_profile_id=profile.profile_id if profile else None)
    def update_shared(self, request: SharedConfigPatch, actor: User) -> DialogueSharedConfig:
        item=self.shared()
        for key, value in request.model_dump(exclude_unset=True).items(): setattr(item,key,value)
        item.updated_by_user_id=actor.id; self.revision('shared_config', item.id, self.read_shared(item).model_dump(), actor); return item
    def profiles(self) -> list[ProfileRead]:
        return [self.read_profile(item) for item in self.session.scalars(select(DialogueProviderProfile).order_by(DialogueProviderProfile.name))]
    def read_profile(self,item: DialogueProviderProfile)->ProfileRead: return ProfileRead(profile_id=item.profile_id,name=item.name,description=item.description,is_active=item.is_active,status=item.status,created_at=item.created_at,updated_at=item.updated_at,archived_at=item.archived_at)
    def profile(self,profile_id:str)->DialogueProviderProfile:
        item=self.session.scalar(select(DialogueProviderProfile).where(DialogueProviderProfile.profile_id==profile_id))
        if item is None: raise ConfigError('profile not found')
        return item
    def create_profile(self,r:ProfileWrite,a:User)->DialogueProviderProfile:
        if self.session.scalar(select(DialogueProviderProfile).where(DialogueProviderProfile.profile_id==r.profile_id)): raise ConfigError('profile_id already exists')
        item=DialogueProviderProfile(**r.model_dump(),created_by_user_id=a.id,updated_by_user_id=a.id); self.session.add(item); self.session.flush(); self.revision('provider_profile',item.id,self.read_profile(item).model_dump(),a); return item
    def update_profile(self, profile_id: str, request: ProfilePatch, actor: User) -> DialogueProviderProfile:
        item = self.profile(profile_id)
        if item.status == 'archived': raise ConfigError('archived profiles cannot update')
        for key, value in request.model_dump(exclude_unset=True).items(): setattr(item, key, value)
        item.updated_by_user_id = actor.id; self.revision('provider_profile', item.id, self.read_profile(item).model_dump(), actor); return item
    def copy_profile(self, source_profile_id: str, request: ProfileWrite, actor: User) -> DialogueProviderProfile:
        source = self.profile(source_profile_id); item = self.create_profile(request, actor)
        for config in self.session.scalars(select(DialogueProviderConfig).where(DialogueProviderConfig.profile_id == source.id)):
            self.session.add(DialogueProviderConfig(profile_id=item.id, provider_id=config.provider_id, label=config.label, default_model=config.default_model, model_catalog=config.model_catalog, base_url=config.base_url, base_url_secret_ref=config.base_url_secret_ref, api_key_secret_ref=config.api_key_secret_ref, api_key_env=config.api_key_env, model_env=config.model_env, disabled=config.disabled, requires_base_url=config.requires_base_url, supports_custom_key=config.supports_custom_key, metadata_=config.metadata_))
        return item
    def activate(self,profile_id:str,a:User)->DialogueProviderProfile:
        item=self.profile(profile_id)
        if item.status=='archived': raise ConfigError('archived profiles cannot activate')
        for other in self.session.scalars(select(DialogueProviderProfile).where(DialogueProviderProfile.is_active.is_(True))): other.is_active=False; other.status='draft'
        item.is_active=True; item.status='active'; self.shared().active_profile_id=item.id; self.revision('provider_profile',item.id,self.read_profile(item).model_dump(),a); return item
    def archive(self,profile_id:str,a:User)->DialogueProviderProfile:
        item=self.profile(profile_id)
        if item.is_active: raise ConfigError('activate another profile before archive')
        if len(list(self.session.scalars(select(DialogueProviderProfile).where(DialogueProviderProfile.status!='archived'))))<=1: raise ConfigError('cannot archive last profile')
        item.status='archived'; item.archived_at=datetime.now(UTC); self.revision('provider_profile',item.id,self.read_profile(item).model_dump(),a); return item
    def configs(self,profile_id:str)->list[ProviderConfigRead]: self.profile(profile_id); return [self.read_config(x) for x in self.session.scalars(select(DialogueProviderConfig).join(DialogueProviderProfile).where(DialogueProviderProfile.profile_id==profile_id))]
    def read_config(self,x:DialogueProviderConfig)->ProviderConfigRead: return ProviderConfigRead(provider_id=x.provider_id,label=x.label,default_model=x.default_model,model_catalog=x.model_catalog,base_url=mask_url(x.base_url),base_url_secret_ref=mask(x.base_url_secret_ref),api_key_secret_ref=mask(x.api_key_secret_ref),api_key_env=x.api_key_env,model_env=x.model_env,disabled=x.disabled,requires_base_url=x.requires_base_url,supports_custom_key=x.supports_custom_key,metadata=x.metadata_ or {},key_status='configured' if x.api_key_env or x.api_key_secret_ref else 'missing')
    def update_config(self,pid:str,provider_id:str,r:ProviderConfigPatch,a:User)->DialogueProviderConfig:
        p=self.profile(pid); x=self.session.scalar(select(DialogueProviderConfig).where(DialogueProviderConfig.profile_id==p.id,DialogueProviderConfig.provider_id==provider_id))
        if x is None: x=DialogueProviderConfig(profile_id=p.id,provider_id=provider_id); self.session.add(x)
        values=r.model_dump(exclude_unset=True); values['metadata_']=values.pop('metadata') if 'metadata' in values else x.metadata_
        if values.get('base_url') and ('@' in values['base_url'] or '?' in values['base_url']): raise ConfigError('base_url cannot contain credentials or query')
        for k,v in values.items(): setattr(x,k,v)
        self.session.flush(); self.revision('provider_config',x.id,self.read_config(x).model_dump(),a); return x
    def resolve(self,card_id:str|None=None)->dict[str,Any]:
        s=self.shared(); card=self.session.scalar(select(CharacterCard).where(CharacterCard.card_id==card_id)) if card_id else None
        provider=card.provider_override if card and card.provider_override else s.default_provider
        model=card.model_override if card and card.model_override else s.default_model
        return {'provider':{'value':provider,'source':'card_override' if card and card.provider_override else 'shared_config' if provider else 'missing'},'model':{'value':model,'source':'card_override' if card and card.model_override else 'shared_config' if model else 'missing'},'history_limit':{'value':s.history_limit,'source':'shared_config'},'embedding_dimension':{'value':s.embedding_dimension,'source':'shared_config'},'provider_mode':{'value':s.provider_mode,'source':'shared_config'}}
    def runtime_summary(self) -> dict[str, Any]:
        shared = self.read_shared(); active = shared.active_profile_id
        return {'provider_mode': shared.provider_mode, 'active_profile': active, 'active_provider': shared.default_provider or 'not_configured', 'fallback_policy': shared.fallback_policy, 'worker_summary': 'unknown', 'queue_summary': 'unknown', 'embedding_provider': shared.embedding_provider or 'not_configured', 'embedding_model': shared.embedding_model or 'not_configured', 'embedding_dimension': shared.embedding_dimension, 'cloud_provider_status': 'not_configured', 'local_worker_status': 'unknown', 'knowledge_pgvector_status': 'unknown', 'last_health_state': 'unknown'}
    def revision(self,t:str,i, snapshot:dict,a:User):
        number=(self.session.scalar(select(DialogueConfigRevision.revision_number).where(DialogueConfigRevision.target_type==t,DialogueConfigRevision.target_id==i).order_by(DialogueConfigRevision.revision_number.desc()).limit(1)) or 0)+1
        self.session.add(DialogueConfigRevision(target_type=t,target_id=i,revision_number=number,snapshot=json.loads(json.dumps(snapshot, default=str)),created_by_user_id=a.id))
