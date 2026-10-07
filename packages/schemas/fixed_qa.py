from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class FixedQAEntryImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=512)
    answer: str = Field(min_length=1, max_length=2048)
    match_type: Literal["exact", "keyword"]
    trigger: str | None = Field(default=None, max_length=256)
    priority: int = Field(default=0, ge=0, le=1000)
    category: str = Field(default="general", max_length=64)
    enabled: bool = True


class FixedQAImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    import_version: str = Field(min_length=1, max_length=64)
    source: Literal["qqbot_sanitized"]
    character_key: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    entries: list[FixedQAEntryImport] = Field(min_length=1, max_length=256)
    sensitive_fields_excluded: Literal[True]
    qq_identifiers_excluded: Literal[True]


class FixedQASummaryRead(BaseModel):
    character_key: str
    entry_count: int
    active_count: int
    match_types: dict[str, int]
    source_marker: Literal["fixed_qa"]


class FixedQAMatchRead(BaseModel):
    matched: bool
    answer: str | None = None
    source_marker: Literal["fixed_qa"] | None = None