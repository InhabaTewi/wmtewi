"""Candidate-only Core entrypoint; never use for production deployment."""

import os
from pathlib import Path


def _required(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"Missing required candidate configuration: {name}")
    return value


def configure_candidate_process() -> tuple[str, int]:
    if os.environ.get("CANDIDATE_MODE") != "1":
        raise RuntimeError("Candidate entrypoint requires CANDIDATE_MODE=1")
    database_url = _required("CANDIDATE_DATABASE_URL")
    neo4j_uri = _required("CANDIDATE_NEO4J_URI")
    neo4j_user = _required("CANDIDATE_NEO4J_USER")
    password_path = Path(_required("CANDIDATE_NEO4J_PASSWORD_FILE"))
    if not password_path.is_file() or not password_path.read_text().strip():
        raise RuntimeError("Candidate Neo4j password file is unavailable")
    if "localhost" not in database_url and "127.0.0.1" not in database_url:
        raise RuntimeError("Candidate database must be loopback-only")
    if "localhost" not in neo4j_uri and "127.0.0.1" not in neo4j_uri:
        raise RuntimeError("Candidate Neo4j must be loopback-only")
    os.environ["DATABASE_URL"] = database_url
    os.environ["QQ_OUTBOUND_ENABLED"] = "false"
    return neo4j_uri, int(os.environ.get("CANDIDATE_BIND_PORT", "1526"))


def main() -> None:
    neo4j_uri, port = configure_candidate_process()
    from neo4j import GraphDatabase

    password = Path(os.environ["CANDIDATE_NEO4J_PASSWORD_FILE"]).read_text().strip()
    driver = GraphDatabase.driver(neo4j_uri, auth=(os.environ["CANDIDATE_NEO4J_USER"], password))
    from apps.control_api.main import app
    from packages.candidate_runtime import configure_candidate_runtime
    import uvicorn

    configure_candidate_runtime(driver)
    uvicorn.run(app, host="127.0.0.1", port=port)


if __name__ == "__main__":
    main()