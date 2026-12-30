from datetime import UTC, datetime
from uuid import uuid4

from packages.context_builder.builder import ContextBuilder, SAFETY_TOOL_POLICY
from packages.persona.repository import PersonaRepository
from packages.schemas.chat import ChatEvent
from packages.schemas.persona import PersonaPackage


def test_context_messages_follow_required_order(session) -> None:
    PersonaRepository(session).upsert_version(
        PersonaPackage(
            persona_id="inaba",
            version="inaba-1",
            display_name="Inaba",
            system_prompt="Persona instructions.",
        )
    )
    event = ChatEvent(
        event_id=uuid4(),
        trace_id=uuid4(),
        channel="web",
        session_id="session-1",
        user_id="user-1",
        text="Hello",
        timestamp=datetime.now(UTC),
    )

    messages = ContextBuilder.to_messages(ContextBuilder(session).build(event, "api"), event)

    assert "Persona instructions." in messages[0]["content"]
    assert SAFETY_TOOL_POLICY in messages[0]["content"]
    assert messages[-1] == {"role": "user", "content": "Hello"}


def _web_event(channel: str = "web") -> ChatEvent:
    return ChatEvent(
        event_id=uuid4(),
        trace_id=uuid4(),
        channel=channel,
        session_id="session-1",
        user_id="user-1",
        text="Hello",
        timestamp=datetime.now(UTC),
    )


def _activate(repo: PersonaRepository, persona_id: str, version: str, prompt: str) -> None:
    repo.upsert_version(
        PersonaPackage(
            persona_id=persona_id,
            version=version,
            display_name=version,
            system_prompt=prompt,
        ),
        activate=True,
    )


def test_web_channel_appends_active_web_addon(session) -> None:
    repo = PersonaRepository(session)
    _activate(repo, "inaba", "inaba-core-4", "CORE-PROMPT")
    _activate(repo, "inaba-web", "inaba-web-4", "WEB-ADDON")

    context = ContextBuilder(session).build(_web_event(), "local")

    assert context.persona_system_prompt == "CORE-PROMPT\n\nWEB-ADDON"
    assert context.persona_version == "inaba-core-4 + inaba-web-4"


def test_web_channel_without_addon_uses_core_only(session) -> None:
    PersonaRepository(session).upsert_version(
        PersonaPackage(
            persona_id="inaba",
            version="inaba-core-4",
            display_name="inaba-core-4",
            system_prompt="CORE-ONLY",
        )
    )
    context = ContextBuilder(session).build(_web_event(), "local")
    assert context.persona_system_prompt == "CORE-ONLY"
    assert context.persona_version == "inaba-core-4"


def test_non_web_channel_does_not_append_addon(session) -> None:
    repo = PersonaRepository(session)
    _activate(repo, "inaba", "inaba-core-4", "CORE-PROMPT")
    _activate(repo, "inaba-web", "inaba-web-4", "WEB-ADDON")

    context = ContextBuilder(session).build(_web_event("qq"), "local")

    assert context.persona_system_prompt == "CORE-PROMPT"
    assert context.persona_version == "inaba-core-4"