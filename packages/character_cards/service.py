from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.persistence.models import CharacterCard, CharacterCardRevision, CharacterScopeBinding, User
from packages.schemas.character_card import CharacterCardPatch, CharacterCardRead, CharacterCardRevisionRead, CharacterCardWrite, CharacterScopeBindingRead, PromptSummary


class CharacterCardNotFoundError(LookupError):
    pass


class CharacterCardValidationError(ValueError):
    pass


SECRET_KEYS = {"api_key", "apikey", "secret", "token", "password", "authorization", "database_url"}
CARD_FIELDS = (
    "card_id", "name", "nickname", "creator", "version", "description", "personality", "scenario", "system_prompt",
    "post_history_instructions", "greetings", "greetings_group_only", "notes", "notes_multilingual", "tags", "message_examples",
    "metadata_", "extensions", "provider_override", "model_override", "speech_config", "vrm_config", "live2d_config", "status",
)


def summarize_prompt(value: str, updated_at: datetime | None) -> PromptSummary:
    return PromptSummary(length=len(value), sha256=hashlib.sha256(value.encode()).hexdigest(), updated_at=updated_at)


def mask_group_id(value: str | None) -> str | None:
    if value is None:
        return None
    return value if len(value) <= 4 else f"{value[:2]}***{value[-2:]}"


def message_examples_for_read(value: Any) -> list[str]:
    """Project legacy paired examples into the established string-only API shape."""
    if not isinstance(value, list):
        return []
    examples: list[str] = []
    for example in value:
        if isinstance(example, str):
            examples.append(example)
        elif isinstance(example, (list, tuple)):
            text = "\n".join(str(part).strip() for part in example if str(part).strip())
            if text:
                examples.append(text)
    return examples


def redact_character_data(value: Any, key: str = "") -> Any:
    if key.lower().replace("-", "_") in SECRET_KEYS:
        return "[redacted]"
    if isinstance(value, dict):
        return {str(item_key): redact_character_data(item_value, str(item_key)) for item_key, item_value in value.items()}
    if isinstance(value, list):
        return [redact_character_data(item) for item in value]
    if isinstance(value, str) and key.lower() in {"base_url", "url"} and "://" in value:
        return "[configured]"
    return value


class CharacterCardService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list(self, *, search: str | None = None, provider: str | None = None, model: str | None = None, status: str | None = None) -> list[CharacterCard]:
        statement = select(CharacterCard).order_by(CharacterCard.updated_at.desc())
        cards = list(self.session.scalars(statement))
        return [card for card in cards if (status is None or card.status == status) and (provider is None or card.provider_override == provider) and (model is None or card.model_override == model) and (search is None or search.lower() in " ".join([card.name, card.description, " ".join(card.tags)]).lower())]

    def get(self, card_id: str) -> CharacterCard:
        card = self.session.scalar(select(CharacterCard).where(CharacterCard.card_id == card_id))
        if card is None:
            raise CharacterCardNotFoundError(card_id)
        return card

    def create(self, request: CharacterCardWrite, actor: User) -> CharacterCard:
        if self.session.scalar(select(CharacterCard).where(CharacterCard.card_id == request.card_id)) is not None:
            raise CharacterCardValidationError("card_id already exists")
        card = CharacterCard(**self._write_values(request), created_by_user_id=actor.id, updated_by_user_id=actor.id)
        self.session.add(card)
        self.session.flush()
        self._revision(card, actor, "created")
        return card

    def update(self, card_id: str, request: CharacterCardPatch, actor: User) -> CharacterCard:
        card = self.get(card_id)
        if card.status == "archived":
            raise CharacterCardValidationError("archived cards cannot be updated")
        for key, value in self._write_values(request, partial=True).items():
            setattr(card, key, value)
        card.updated_by_user_id = actor.id
        self.session.flush()
        self._revision(card, actor, "updated")
        return card

    def publish(self, card_id: str, actor: User, note: str | None = None) -> CharacterCard:
        card = self._active(card_id)
        card.status = "published"
        card.updated_by_user_id = actor.id
        self._revision(card, actor, note or "published")
        return card

    def archive(self, card_id: str, actor: User, note: str | None = None) -> CharacterCard:
        card = self.get(card_id)
        card.status, card.archived_at, card.is_default_debug, card.is_default_bot = "archived", datetime.now(UTC), False, False
        card.updated_by_user_id = actor.id
        self._revision(card, actor, note or "archived")
        return card

    def rollback(self, card_id: str, revision_number: int, actor: User, note: str | None = None) -> CharacterCard:
        card = self.get(card_id)
        revision = self.session.scalar(select(CharacterCardRevision).where(CharacterCardRevision.card_id == card.id, CharacterCardRevision.revision_number == revision_number))
        if revision is None:
            raise CharacterCardNotFoundError("revision")
        for key, value in revision.snapshot.items():
            if key in CARD_FIELDS:
                setattr(card, key, value)
        card.updated_by_user_id = actor.id
        self._revision(card, actor, note or f"rollback to {revision_number}")
        return card

    def bind(self, *, scope: str, binding_type: str, target_id: str | None, card_id: str, active_session_id: str | None, actor: User) -> CharacterScopeBinding:
        card = self._active(card_id)
        if scope == "web-debug":
            for other in self.session.scalars(select(CharacterCard).where(CharacterCard.id != card.id, CharacterCard.is_default_debug.is_(True))):
                other.is_default_debug = False
        if scope == "bot-default":
            for other in self.session.scalars(select(CharacterCard).where(CharacterCard.id != card.id, CharacterCard.is_default_bot.is_(True))):
                other.is_default_bot = False
        binding = self.session.scalar(select(CharacterScopeBinding).where(CharacterScopeBinding.scope == scope))
        if binding is None:
            binding = CharacterScopeBinding(scope=scope, binding_type=binding_type, target_id=target_id, card_id=card.id, active_session_id=active_session_id, created_by_user_id=actor.id, updated_by_user_id=actor.id)
            self.session.add(binding)
        else:
            binding.binding_type, binding.target_id, binding.card_id, binding.active_session_id, binding.updated_by_user_id = binding_type, target_id, card.id, active_session_id, actor.id
        card.is_default_debug = scope == "web-debug"
        card.is_default_bot = scope == "bot-default"
        self.session.flush()
        return binding

    def to_read(self, card: CharacterCard) -> CharacterCardRead:
        return CharacterCardRead(id=card.id, card_id=card.card_id, name=card.name, nickname=card.nickname, creator=card.creator, version=card.version, description=card.description, personality=card.personality, scenario=card.scenario, greetings=card.greetings, greetings_group_only=card.greetings_group_only, notes=card.notes, notes_multilingual=card.notes_multilingual, tags=card.tags, message_examples=message_examples_for_read(card.message_examples), metadata=redact_character_data(card.metadata_), extensions=redact_character_data(card.extensions), provider_override=card.provider_override, model_override=card.model_override, speech_config=redact_character_data(card.speech_config), vrm_config=redact_character_data(card.vrm_config), live2d_config=redact_character_data(card.live2d_config), status=card.status, is_default_debug=card.is_default_debug, is_default_bot=card.is_default_bot, system_prompt=summarize_prompt(card.system_prompt, card.updated_at), post_history_instructions=summarize_prompt(card.post_history_instructions, card.updated_at), created_at=card.created_at, updated_at=card.updated_at, archived_at=card.archived_at)

    def revisions(self, card: CharacterCard) -> list[CharacterCardRevisionRead]:
        return [CharacterCardRevisionRead(revision_number=item.revision_number, created_at=item.created_at, note=item.note) for item in self.session.scalars(select(CharacterCardRevision).where(CharacterCardRevision.card_id == card.id).order_by(CharacterCardRevision.revision_number.desc()))]

    def binding_read(self, binding: CharacterScopeBinding) -> CharacterScopeBindingRead:
        card = self.session.get(CharacterCard, binding.card_id)
        return CharacterScopeBindingRead(scope=binding.scope, binding_type=binding.binding_type, target_id=mask_group_id(binding.target_id) if binding.binding_type == "qq-group" else binding.target_id, card_id=card.card_id if card else "unknown", active_session_id=binding.active_session_id, updated_at=binding.updated_at)

    def import_ccv3(self, raw: dict[str, Any], actor: User) -> CharacterCard:
        if raw.get("spec") != "chara_card_v3" or not isinstance(raw.get("data"), dict):
            raise CharacterCardValidationError("CCv3 requires spec=chara_card_v3 and data")
        data = raw["data"]
        known = {"name", "description", "personality", "scenario", "first_mes", "alternate_greetings", "mes_example", "creator_notes", "tags", "extensions", "creator", "character_version", "nickname", "post_history_instructions"}
        card_id = str(data.get("id") or data.get("name", "card").lower().replace(" ", "-")[:128])
        suffix = 1
        base = card_id
        while self.session.scalar(select(CharacterCard).where(CharacterCard.card_id == card_id)) is not None:
            suffix += 1; card_id = f"{base}-{suffix}"
        greetings = [item for item in [data.get("first_mes", ""), *(data.get("alternate_greetings") or [])] if isinstance(item, str) and item]
        request = CharacterCardWrite(card_id=card_id, name=str(data.get("name") or card_id), nickname=data.get("nickname"), creator=data.get("creator"), version=str(data.get("character_version") or raw.get("spec_version") or "3.0"), description=str(data.get("description") or ""), personality=str(data.get("personality") or ""), scenario=str(data.get("scenario") or ""), system_prompt=str(data.get("system_prompt") or ""), post_history_instructions=str(data.get("post_history_instructions") or ""), greetings=greetings, notes=str(data.get("creator_notes") or ""), tags=[str(item) for item in data.get("tags", [])], message_examples=[str(data.get("mes_example"))] if data.get("mes_example") else [], extensions=data.get("extensions") if isinstance(data.get("extensions"), dict) else {}, metadata={"ccv3_unknown": {key: value for key, value in data.items() if key not in known}})
        return self.create(request, actor)

    def export_ccv3(self, card: CharacterCard) -> dict[str, Any]:
        return {"spec": "chara_card_v3", "spec_version": "3.0", "data": {"name": card.name, "description": card.description, "personality": card.personality, "scenario": card.scenario, "first_mes": card.greetings[0] if card.greetings else "", "alternate_greetings": card.greetings[1:], "mes_example": "\n".join(card.message_examples), "creator_notes": card.notes, "tags": card.tags, "creator": card.creator, "character_version": card.version, "nickname": card.nickname, "system_prompt": card.system_prompt, "post_history_instructions": card.post_history_instructions, "extensions": card.extensions, **card.metadata_.get("ccv3_unknown", {})}}

    def _active(self, card_id: str) -> CharacterCard:
        card = self.get(card_id)
        if card.status == "archived":
            raise CharacterCardValidationError("archived cards cannot be bound or published")
        return card

    def _write_values(self, request: CharacterCardWrite | CharacterCardPatch, partial: bool = False) -> dict[str, Any]:
        values = request.model_dump(exclude_unset=partial)
        if "metadata" in values:
            values["metadata_"] = values.pop("metadata")
        return values

    def _revision(self, card: CharacterCard, actor: User, note: str) -> None:
        current = self.session.scalar(select(CharacterCardRevision.revision_number).where(CharacterCardRevision.card_id == card.id).order_by(CharacterCardRevision.revision_number.desc()).limit(1)) or 0
        snapshot = {field: getattr(card, field) for field in CARD_FIELDS}
        self.session.add(CharacterCardRevision(card_id=card.id, revision_number=current + 1, snapshot=snapshot, created_by_user_id=actor.id, note=note))
        self.session.flush()