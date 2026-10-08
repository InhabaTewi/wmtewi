import os

import pytest

from apps.control_api.candidate_main import configure_candidate_process


def _candidate_environment(monkeypatch, password_file) -> None:
    monkeypatch.setenv("CANDIDATE_MODE", "1")
    monkeypatch.setenv("CANDIDATE_DATABASE_URL", "postgresql+psycopg://candidate@127.0.0.1:15432/candidate")
    monkeypatch.setenv("CANDIDATE_NEO4J_URI", "bolt://127.0.0.1:17687")
    monkeypatch.setenv("CANDIDATE_NEO4J_USER", "neo4j")
    monkeypatch.setenv("CANDIDATE_NEO4J_PASSWORD_FILE", str(password_file))


def test_candidate_entrypoint_requires_explicit_mode(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("CANDIDATE_MODE", raising=False)
    with pytest.raises(RuntimeError, match="CANDIDATE_MODE"):
        configure_candidate_process()


def test_candidate_entrypoint_requires_complete_loopback_configuration(monkeypatch, tmp_path) -> None:
    password_file = tmp_path / "password"
    password_file.write_text("candidate-only")
    _candidate_environment(monkeypatch, password_file)
    monkeypatch.delenv("CANDIDATE_DATABASE_URL")
    with pytest.raises(RuntimeError, match="CANDIDATE_DATABASE_URL"):
        configure_candidate_process()
    _candidate_environment(monkeypatch, password_file)
    monkeypatch.setenv("CANDIDATE_NEO4J_URI", "bolt://remote.invalid:7687")
    with pytest.raises(RuntimeError, match="loopback"):
        configure_candidate_process()


def test_candidate_entrypoint_rejects_empty_password_file(monkeypatch, tmp_path) -> None:
    password_file = tmp_path / "password"
    password_file.write_text("")
    _candidate_environment(monkeypatch, password_file)
    with pytest.raises(RuntimeError, match="password file"):
        configure_candidate_process()


def test_candidate_entrypoint_sets_candidate_environment(monkeypatch, tmp_path) -> None:
    password_file = tmp_path / "password"
    password_file.write_text("candidate-only")
    _candidate_environment(monkeypatch, password_file)
    uri, port = configure_candidate_process()
    assert uri.startswith("bolt://127.0.0.1")
    assert port == 1526
    assert os.environ["QQ_OUTBOUND_ENABLED"] == "false"