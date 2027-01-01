"""Loopback-only real-model acceptance Core. Requires a new synthetic SQLite file."""

import argparse
import os
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import uvicorn
from fastapi import Depends
from pydantic import BaseModel
from sqlalchemy import insert
from sqlalchemy.orm import Session


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--gte-key-file", type=Path, required=True)
    parser.add_argument("--port", type=int, default=25473)
    parser.add_argument("--llm-port", type=int, default=25471)
    parser.add_argument("--embedding-port", type=int, default=25472)
    parser.add_argument("--restart", action="store_true")
    args = parser.parse_args()
    database = args.database.resolve()
    if database.exists() != args.restart:
        parser.error("Pass a new database path for setup, or --restart for that same test database")
    if not database.name.startswith("r13-07-synthetic-") or database.suffix != ".sqlite":
        parser.error("Use an explicitly named synthetic SQLite database")
    if any(not 1024 <= port <= 65535 for port in (args.port, args.llm_port, args.embedding_port)):
        parser.error("Invalid loopback listen port")
    os.environ.pop("WEB_POOL_WORKER_ID", None)
    os.environ.update(
        APP_ENV="test",
        DATABASE_URL="sqlite:///" + database.as_posix(),
        ENABLE_DEV_AUTH="true",
        GRAPH_MEMORY_BACKEND="in_memory",
        QQ_OUTBOUND_ENABLED="false",
        PERSONAL_GTE_ENABLED="true",
        WEB_LOCAL_CONTEXT_TOKENS="8192",
    )
    from apps.control_api import dependencies
    from apps.control_api.main import app
    from packages.knowledge.embedding import ExternalOpenAIEmbeddingProvider
    from packages.knowledge.maintenance import GTEGate
    from packages.knowledge.service import KnowledgeService
    from packages.persistence.models import Base, GTEMaintenanceGate
    from packages.persona.repository import PersonaRepository
    from packages.providers.external_openai import ExternalOpenAIProvider
    from packages.providers.router import ProviderRouter
    from packages.schemas.persona import PersonaPackage

    engine = dependencies.SessionLocal.kw["bind"]
    if engine is None or engine.dialect.name != "sqlite" or Path(engine.url.database or "").resolve() != database:
        raise RuntimeError("Acceptance Core is not bound to the requested isolated SQLite file")
    dependencies.settings.web_pool_worker_id = None
    if not args.restart:
        Base.metadata.create_all(engine)
        with dependencies.SessionLocal() as session:
            session.execute(insert(GTEMaintenanceGate).values(id=1, enabled=False))
            PersonaRepository(session).upsert_version(PersonaPackage(
                persona_id="inaba", version="r13-07-synthetic", display_name="Acceptance fixture",
                system_prompt=(
                    "This is an isolated synthetic acceptance profile, not the live character. "
                    "Answer concisely using supplied evidence. If the question asks for a lookup or source "
                    "that is absent, say UNKNOWN. For a sourced answer, include the exact filename."
                ),
            ))
            session.commit()

    gte_key = args.gte_key_file.read_text(encoding="ascii").strip()
    local_llm = f"http://127.0.0.1:{args.llm_port}/v1"
    model_id = httpx.get(local_llm + "/models", timeout=5, trust_env=False).raise_for_status().json()["data"][0]["id"]

    class AcceptanceQwen(ExternalOpenAIProvider):
        async def generate(self, messages: list[dict[str, str]], response_schema: type[BaseModel],
                           trace_id: str) -> BaseModel:
            return await self.generate_with_chat_template_kwargs(
                messages, response_schema, trace_id, chat_template_kwargs={"enable_thinking": False},
            )

    async def router() -> AsyncIterator[ProviderRouter]:
        async with httpx.AsyncClient(trust_env=False, timeout=90) as client:
            provider = AcceptanceQwen(
                base_url=local_llm, api_key="loopback-acceptance", model_id=model_id,
                client=client, max_retries=0,
            )
            yield ProviderRouter(external=None, local=provider, mode="local_worker")

    async def knowledge(
        session: Session = Depends(dependencies.get_session),
    ) -> AsyncIterator[KnowledgeService]:
        async with httpx.AsyncClient(trust_env=False, timeout=10) as client:
            provider = ExternalOpenAIEmbeddingProvider(
                base_url=f"http://127.0.0.1:{args.embedding_port}/v1", api_key=gte_key,
                model_id=KnowledgeService.GTE_INSTRUCT_MODEL, client=client, max_retries=0,
                gate=GTEGate(engine, allow_sqlite=True),
            )
            yield KnowledgeService(session, provider)

    app.dependency_overrides[dependencies.get_provider_router] = router
    app.dependency_overrides[dependencies.get_knowledge_service] = knowledge
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
