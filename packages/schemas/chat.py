from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from packages.schemas.memory import MemoryAtom, MemoryCandidate

DEFAULT_CHAT_PERSONA_ID = "inaba"


class KnowledgeSource(BaseModel):
    id: UUID
    document_id: UUID
    source_uri: str | None = None
    document_version: int | None = None
    ordinal: int | None = None


class KnowledgeChunk(KnowledgeSource):
    content: str
    score: float | None = None


class BehaviorExample(BaseModel):
    id: UUID
    input_text: str
    output_text: str


class SessionSummaryEntry(BaseModel):
    source_message_id: UUID
    content: str


class ToolCall(BaseModel):
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ChatEvent(BaseModel):
    event_id: UUID
    trace_id: UUID
    channel: Literal["qq", "web", "bilibili", "voice"]
    session_id: str
    user_id: str
    text: str
    timestamp: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)


class ChatRequest(BaseModel):
    persona_id: str = DEFAULT_CHAT_PERSONA_ID
    card_id: str | None = None
    channel: Literal["qq", "web", "bilibili", "voice"]
    session_id: str
    user_id: str
    text: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    generation_id: UUID | None = None
    require_knowledge_sources: bool = False


class CancelGenerationRequest(BaseModel):
    generation_id: UUID


class CancelGenerationResult(BaseModel):
    session_id: str
    generation_id: UUID | None = None
    cancelled: bool


class ChatResult(BaseModel):
    trace_id: UUID
    runtime_mode: Literal["local", "api"]
    provider: str
    response: "AgentResponse"
    knowledge_sources: list[KnowledgeSource] = Field(default_factory=list)


class AgentContext(BaseModel):
    persona_version: str
    persona_system_prompt: str
    recent_messages: list[dict[str, Any]]
    session_summary: list[SessionSummaryEntry] = Field(default_factory=list)
    memory_retrieval_ms: int | None = None
    memories: list[MemoryAtom]
    knowledge_chunks: list[KnowledgeChunk]
    behavior_examples: list[BehaviorExample]
    runtime_mode: Literal["local", "api"]


class AgentResponse(BaseModel):
    speech: str
    emotion: str | None = None
    expression: str | None = None
    actions: list[ToolCall] = Field(default_factory=list)
    memory_candidates: list[MemoryCandidate] = Field(default_factory=list)
