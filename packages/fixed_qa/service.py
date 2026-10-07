import re
from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.persistence.models import FixedQAEntry, FixedQASet
from packages.schemas.fixed_qa import FixedQAImportRequest, FixedQAMatchRead, FixedQASummaryRead


SENSITIVE = re.compile(r"token|cookie|session|password|secret|authorization|private.?key|qq|group|user", re.IGNORECASE)
IDENTIFIER = re.compile(r"\d{5,}")


class FixedQAValidationError(ValueError):
    pass


class FixedQAService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def import_artifact(self, request: FixedQAImportRequest) -> FixedQASummaryRead:
        for entry in request.entries:
            self._validate_text(entry.question)
            self._validate_text(entry.answer)
            if entry.trigger:
                self._validate_text(entry.trigger)
        existing = self.session.scalar(select(FixedQASet).where(FixedQASet.character_key == request.character_key, FixedQASet.import_version == request.import_version))
        if existing is not None:
            raise FixedQAValidationError("Fixed QA import version already exists")
        qa_set = FixedQASet(character_key=request.character_key, name=f"{request.character_key} fixed QA", source=request.source, import_version=request.import_version, is_active=True, metadata_={"sensitive_fields_excluded": True, "qq_identifiers_excluded": True})
        self.session.add(qa_set)
        self.session.flush()
        self.session.add_all([FixedQAEntry(set_id=qa_set.id, character_key=request.character_key, question=entry.question.strip(), trigger=(entry.trigger or entry.question).strip(), answer=entry.answer.strip(), match_type=entry.match_type, priority=entry.priority, category=entry.category, is_active=entry.enabled, source_file="qqbot_sanitized", source_ref="artifact", metadata_={}) for entry in request.entries])
        self.session.commit()
        return self.summary(request.character_key)

    def summary(self, character_key: str) -> FixedQASummaryRead:
        entries = list(self.session.scalars(select(FixedQAEntry).where(FixedQAEntry.character_key == character_key)))
        return FixedQASummaryRead(character_key=character_key, entry_count=len(entries), active_count=sum(entry.is_active for entry in entries), match_types=dict(Counter(entry.match_type for entry in entries)), source_marker="fixed_qa")

    def match(self, character_key: str | None, message: str) -> FixedQAMatchRead:
        if not character_key:
            return FixedQAMatchRead(matched=False)
        entries = list(self.session.scalars(select(FixedQAEntry).join(FixedQASet).where(FixedQAEntry.character_key == character_key, FixedQAEntry.is_active.is_(True), FixedQASet.is_active.is_(True)).order_by(FixedQAEntry.priority.desc())))
        normalized = message.strip().casefold()
        for entry in entries:
            if entry.match_type == "exact" and normalized == entry.question.casefold():
                return FixedQAMatchRead(matched=True, answer=entry.answer, source_marker="fixed_qa")
        for entry in entries:
            if entry.match_type == "keyword" and entry.trigger.casefold() in normalized:
                return FixedQAMatchRead(matched=True, answer=entry.answer, source_marker="fixed_qa")
        return FixedQAMatchRead(matched=False)

    @staticmethod
    def _validate_text(value: str) -> None:
        if SENSITIVE.search(value) or IDENTIFIER.search(value):
            raise FixedQAValidationError("Fixed QA artifact contains a prohibited sensitive field")