from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.memory.service import MemoryService
from packages.persistence.models import CharacterCard, Message
from packages.persistence.ordering import message_order_desc
from packages.persona.repository import PersonaRepository
from packages.schemas.chat import AgentContext, BehaviorExample, ChatEvent, KnowledgeChunk

SAFETY_TOOL_POLICY = "Follow safety policy. Use tools only when explicitly authorized."


# Channel add-ons are stored as separate active personas (e.g. "inaba-web") and
# appended after the core persona at runtime. Only channels wired in this round are
# listed; QQ/voice add-ons remain candidate configs and are intentionally excluded.
CHANNEL_ADDON_PERSONA_IDS: dict[str, str] = {
    "web": "inaba-web",
}


class ContextBuilder:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.personas = PersonaRepository(session)
        self.memory = MemoryService(session)

    def build(
        self,
        event: ChatEvent,
        runtime_mode: str,
        persona_id: str = "inaba",
        card_id: str | None = None,
        knowledge_chunks: list[KnowledgeChunk] | None = None,
        behavior_examples: list[BehaviorExample] | None = None,
    ) -> AgentContext:
        persona = self.personas.get_active(persona_id)
        if persona is None:
            raise LookupError("No active Inaba persona")
        addon = None
        addon_persona_id = CHANNEL_ADDON_PERSONA_IDS.get(event.channel)
        if addon_persona_id is not None:
            addon = self.personas.get_active(addon_persona_id)
        card = self.session.scalar(select(CharacterCard).where(CharacterCard.card_id == card_id)) if card_id else None
        if card is not None and card.status == "archived":
            card = None
        messages = list(
            reversed(
                self.session.scalars(
                    select(Message)
                    .where(Message.session_id == event.session_id)
                    .order_by(*message_order_desc())
                    .limit(12)
                ).all()
            )
        )
        version_label = f"{persona.version} · {card.name}" if card is not None else persona.version
        system_prompt = _card_prompt(persona.system_prompt, card)
        if addon is not None:
            system_prompt = f"{system_prompt}\n\n{addon.system_prompt}"
            version_label = f"{version_label} + {addon.version}"
        return AgentContext(
            persona_version=version_label,
            persona_system_prompt=system_prompt,
            recent_messages=[{"role": message.role, "content": message.content} for message in messages],
            memories=self.memory.by_context(
                persona_id=persona_id,
                subject_id=event.user_id,
                session_id=event.session_id,
            ),
            knowledge_chunks=knowledge_chunks or [],
            behavior_examples=behavior_examples or [],
            runtime_mode=runtime_mode,
        )

    @staticmethod
    def to_messages(context: AgentContext, event: ChatEvent) -> list[dict[str, str]]:
        system_sections = [
            f"Persona version: {context.persona_version}\n{context.persona_system_prompt}",
            SAFETY_TOOL_POLICY,
            *(f"Memory: {memory.content}" for memory in context.memories),
            *(f"Knowledge: {chunk.content}" for chunk in context.knowledge_chunks),
        ]
        if context.runtime_mode == "api":
            system_sections.extend(
                f"Example input: {example.input_text}\nExample output: {example.output_text}"
                for example in context.behavior_examples
            )
        messages = [{"role": "system", "content": "\n\n".join(system_sections)}]
        messages.extend(context.recent_messages)
        messages.append({"role": "user", "content": event.text})
        return messages


def _card_prompt(persona_prompt: str, card: CharacterCard | None) -> str:
    if card is None:
        return persona_prompt
    sections = [persona_prompt, f"Selected character card: {card.name}"]
    if card.system_prompt:
        sections.append(card.system_prompt)
    if card.description:
        sections.append(f"Character description: {card.description}")
    if card.personality:
        sections.append(f"Character personality: {card.personality}")
    if card.scenario:
        sections.append(f"Character scenario: {card.scenario}")
    if card.post_history_instructions:
        sections.append(card.post_history_instructions)
    return "\n\n".join(sections)