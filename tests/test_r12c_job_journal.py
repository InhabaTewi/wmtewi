from uuid import uuid4

import pytest

from apps.local_model_worker import r12c_job_journal as module
from apps.local_model_worker.r12c_job_journal import ExactJobJournal


@pytest.fixture
def journal(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "_require_private_directory", lambda path: None)
    monkeypatch.setattr(module, "_require_private_file", lambda path: None)
    return ExactJobJournal(tmp_path)


def test_attempt_is_durable_and_cannot_be_retried_after_restart(journal):
    job = uuid4()
    journal.record_attempt(job)
    restarted = ExactJobJournal(journal.directory)
    assert restarted.attempted() == {job}
    with pytest.raises(ValueError, match="already exists"):
        restarted.record_attempt(job)


def test_spool_requires_private_directory_and_valid_job_ids(journal, tmp_path):
    spool = tmp_path / "jobs.txt"
    first, second = uuid4(), uuid4()
    spool.write_text(f"{first}\n{second}\n", encoding="utf-8")
    assert journal.read_spool(spool) == [first, second]
    with pytest.raises(ValueError, match="identity directory"):
        journal.read_spool(tmp_path.parent / "jobs.txt")
    spool.write_text("not-a-job-id\n", encoding="utf-8")
    with pytest.raises(ValueError):
        journal.read_spool(spool)
