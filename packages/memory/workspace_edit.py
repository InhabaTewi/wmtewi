import hashlib
import json
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.memory.workspace import MemoryWorkspaceFilters, MemoryWorkspaceService, preview
from packages.persistence.models import MemoryAtomRecord, MemoryWorkspaceAuditEvent, MemoryWorkspaceRevision, User
from packages.schemas.memory_workspace_edit import MemoryAtomEditPayload


class MemoryWorkspaceEditError(Exception): pass
class MemoryWorkspaceConflictError(MemoryWorkspaceEditError): pass
class MemoryWorkspaceNotFoundError(MemoryWorkspaceEditError): pass


class MemoryWorkspaceEditService:
    editable_fields = ["semantic_type", "content", "importance", "confidence"]

    def __init__(self, session: Session): self.session = session

    def _snapshot(self, atom: MemoryAtomRecord) -> dict[str, object]:
        return {"id": str(atom.id), "semantic_type": atom.type, "scope": atom.scope, "session_id": atom.session_id, "source": atom.source_runtime_mode, "confirmed": atom.confirmed, "preview": preview(atom.content), "importance": atom.importance, "confidence": atom.confidence, "version": atom.version, "active": atom.valid_to is None, "deleted_at": atom.valid_to.isoformat() if atom.valid_to else None}

    def _hash(self, atom: MemoryAtomRecord) -> str:
        current = {"id": str(atom.id), "type": atom.type, "content": atom.content, "importance": atom.importance, "confidence": atom.confidence, "version": atom.version, "updated_at": atom.updated_at.isoformat() if atom.updated_at else None, "valid_to": atom.valid_to.isoformat() if atom.valid_to else None}
        return hashlib.sha256(json.dumps(current, sort_keys=True, default=str).encode()).hexdigest()

    def schema(self, view_type: str, record_id: str):
        if view_type != "atom": return {"edit_supported": False, "reason": "This view is a derived projection or has no D-4A safe write contract.", "editable_fields": [], "validation_rules": {}, "current_record_hash": None, "safe_current_payload": {}, "destructive": False}
        atom = self.session.get(MemoryAtomRecord, UUID(record_id))
        if not atom: raise MemoryWorkspaceNotFoundError()
        return {"edit_supported": True, "reason": None, "editable_fields": self.editable_fields, "validation_rules": {"semantic_type": "approved semantic type", "content": "1-2000 characters; secret-like values rejected", "importance": "0..1", "confidence": "0..1"}, "current_record_hash": self._hash(atom), "safe_current_payload": self._snapshot(atom), "destructive": False}

    def delete_schema(self, view_type: str, record_id: str):
        if view_type != "atom": return {"delete_supported": False, "reason": "This Memory Workspace view has no D-5A safe delete contract.", "view_type": view_type, "record_id": record_id, "current_record_hash": None, "safe_record_preview": {}, "requires_confirm": True, "confirm_phrase": "DELETE_MEMORY_RECORD", "destructive": True, "soft_delete": False}
        try: atom = self.session.get(MemoryAtomRecord, UUID(record_id))
        except ValueError as error: raise MemoryWorkspaceNotFoundError() from error
        if not atom: raise MemoryWorkspaceNotFoundError()
        if atom.valid_to is not None: return {"delete_supported": False, "reason": "This atom is already soft-deleted.", "view_type": "atom", "record_id": record_id, "current_record_hash": self._hash(atom), "safe_record_preview": self._snapshot(atom), "requires_confirm": True, "confirm_phrase": "DELETE_MEMORY_RECORD", "destructive": True, "soft_delete": True}
        return {"delete_supported": True, "reason": None, "view_type": "atom", "record_id": record_id, "current_record_hash": self._hash(atom), "safe_record_preview": self._snapshot(atom), "requires_confirm": True, "confirm_phrase": "DELETE_MEMORY_RECORD", "destructive": True, "soft_delete": True}

    def _audit(self, action: str, view_type: str, record_id: str | None, actor: User, result: str, reason: str | None = None, atom: MemoryAtomRecord | None = None, changed_fields: list[str] | None = None) -> None:
        self.session.add(MemoryWorkspaceAuditEvent(action=action, view_type=view_type, record_id=record_id, actor_user_id=actor.id, scope=atom.scope if atom else None, session_id=atom.session_id if atom else None, result=result, reason=reason, changed_fields=changed_fields or [], metadata_={}))

    def patch_atom(self, record_id: str, expected_hash: str, confirm: str, payload: MemoryAtomEditPayload, actor: User, reason: str | None):
        try: atom = self.session.get(MemoryAtomRecord, UUID(record_id))
        except ValueError as error: raise MemoryWorkspaceNotFoundError() from error
        if not atom: raise MemoryWorkspaceNotFoundError()
        if confirm != "EDIT_MEMORY_RECORD":
            self._audit("reject", "atom", record_id, actor, "rejected", "Confirmation phrase rejected.", atom)
            self.session.commit()
            raise MemoryWorkspaceEditError("Confirmation phrase rejected.")
        before_hash = self._hash(atom)
        if expected_hash != before_hash:
            self._audit("reject", "atom", record_id, actor, "rejected", "Record changed before edit.", atom)
            self.session.commit()
            raise MemoryWorkspaceConflictError()
        before = self._snapshot(atom)
        values = payload.model_dump(exclude_none=True)
        mapping = {"semantic_type": "type", "content": "content", "importance": "importance", "confidence": "confidence"}
        for key, value in values.items(): setattr(atom, mapping[key], value)
        atom.version += 1
        self.session.flush()
        after = self._snapshot(atom)
        after_hash = self._hash(atom)
        number = (self.session.scalar(select(MemoryWorkspaceRevision.revision_number).where(MemoryWorkspaceRevision.view_type == "atom", MemoryWorkspaceRevision.record_id == record_id).order_by(MemoryWorkspaceRevision.revision_number.desc()).limit(1)) or 0) + 1
        self.session.add(MemoryWorkspaceRevision(view_type="atom", record_id=record_id, revision_number=number, before_snapshot=before, after_snapshot=after, changed_fields=list(values), record_hash_before=before_hash, record_hash_after=after_hash, edited_by_user_id=actor.id, reason=reason, metadata_={}))
        self._audit("edit", "atom", record_id, actor, "success", reason, atom, list(values))
        self.session.commit()
        return after_hash, after

    def delete_atom(self, record_id: str, expected_hash: str, confirm: str, actor: User, reason: str | None):
        try: atom = self.session.get(MemoryAtomRecord, UUID(record_id))
        except ValueError as error: raise MemoryWorkspaceNotFoundError() from error
        if not atom: raise MemoryWorkspaceNotFoundError()
        if atom.valid_to is not None:
            self._audit("delete", "atom", record_id, actor, "rejected", "Atom already soft-deleted.", atom)
            self.session.commit()
            raise MemoryWorkspaceConflictError()
        if confirm != "DELETE_MEMORY_RECORD":
            self._audit("delete", "atom", record_id, actor, "rejected", "Confirmation phrase rejected.", atom)
            self.session.commit()
            raise MemoryWorkspaceEditError("Confirmation phrase rejected.")
        before_hash = self._hash(atom)
        if expected_hash != before_hash:
            self._audit("delete", "atom", record_id, actor, "rejected", "Record changed before delete.", atom)
            self.session.commit()
            raise MemoryWorkspaceConflictError()
        before = self._snapshot(atom)
        atom.valid_to = datetime.now(UTC)
        atom.version += 1
        self.session.flush()
        after = self._snapshot(atom)
        after_hash = self._hash(atom)
        number = (self.session.scalar(select(MemoryWorkspaceRevision.revision_number).where(MemoryWorkspaceRevision.view_type == "atom", MemoryWorkspaceRevision.record_id == record_id).order_by(MemoryWorkspaceRevision.revision_number.desc()).limit(1)) or 0) + 1
        self.session.add(MemoryWorkspaceRevision(view_type="atom", record_id=record_id, revision_number=number, before_snapshot=before, after_snapshot=after, changed_fields=["valid_to"], record_hash_before=before_hash, record_hash_after=after_hash, edited_by_user_id=actor.id, reason=reason, metadata_={"action": "delete", "soft_delete": True}))
        self._audit("delete", "atom", record_id, actor, "success", reason, atom, ["valid_to"])
        self.session.commit()
        return after_hash, after

    def clear_preview(self, *, view_type: str, scope: str | None, card_id: str | None, session_id: str | None, semantic_type: str | None, keyword: str | None, include_turns: bool, include_training_examples: bool):
        if view_type != "atom": return {"clear_supported": False, "preview_only": True, "matched_counts": {"atoms": 0, "turns": 0, "training_examples": 0}, "sample_records": [], "requires_confirm": True, "confirm_phrase": "CLEAR_MEMORY_RANGE", "reason": "Only atom range previews are supported in T09-11D-5A.", "target_stage": "T09-11D-5B"}
        filters = MemoryWorkspaceFilters(scope=scope, card_id=card_id, session_id=session_id, semantic_type=semantic_type, keyword=keyword, limit=5, page=1)
        workspace = MemoryWorkspaceService(self.session)
        atoms = workspace.atoms(filters)
        return {"clear_supported": True, "preview_only": True, "matched_counts": {"atoms": workspace.atom_count(filters), "turns": 0, "training_examples": 0}, "sample_records": [item.model_dump(mode="json") for item in atoms], "requires_confirm": True, "confirm_phrase": "CLEAR_MEMORY_RANGE", "reason": "Only preview is enabled in T09-11D-5A; range clear execution remains disabled.", "target_stage": "T09-11D-5B"}

    def revisions(self, view_type: str, record_id: str):
        return [{"revision_number": row.revision_number, "changed_fields": row.changed_fields, "record_hash_before": row.record_hash_before, "record_hash_after": row.record_hash_after, "edited_at": str(row.edited_at), "edited_by_user_id": str(row.edited_by_user_id) if row.edited_by_user_id else None, "reason": row.reason, "safe_before_snapshot": row.before_snapshot, "safe_after_snapshot": row.after_snapshot} for row in self.session.scalars(select(MemoryWorkspaceRevision).where(MemoryWorkspaceRevision.view_type == view_type, MemoryWorkspaceRevision.record_id == record_id).order_by(MemoryWorkspaceRevision.revision_number.desc())).all()]

    def audit(self, view_type: str | None, record_id: str | None, action: str | None, result: str | None, limit: int):
        statement = select(MemoryWorkspaceAuditEvent)
        if view_type: statement = statement.where(MemoryWorkspaceAuditEvent.view_type == view_type)
        if record_id: statement = statement.where(MemoryWorkspaceAuditEvent.record_id == record_id)
        if action: statement = statement.where(MemoryWorkspaceAuditEvent.action == action)
        if result: statement = statement.where(MemoryWorkspaceAuditEvent.result == result)
        return [{"action": row.action, "view_type": row.view_type, "record_id": row.record_id, "actor_user_id": str(row.actor_user_id) if row.actor_user_id else None, "scope": row.scope, "session_id": row.session_id, "result": row.result, "reason": row.reason, "changed_fields": row.changed_fields, "created_at": str(row.created_at)} for row in self.session.scalars(statement.order_by(MemoryWorkspaceAuditEvent.created_at.desc()).limit(limit)).all()]