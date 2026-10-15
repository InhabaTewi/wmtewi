"""Tests for the single-instance lock used by the heartbeat-only worker.

The lock prevents duplicate workers (same worker_id on the same machine) which
is a requirement for the background heartbeat service: repeated starts must not
create a second heartbeat process.
"""

from scripts.windows_worker_heartbeat import SingleInstanceLock


def test_acquire_succeeds_on_free_lock(tmp_path):
    lock = SingleInstanceLock(tmp_path / "heartbeat.lock")
    assert lock.acquire() is True
    lock.release()


def test_second_instance_is_blocked(tmp_path):
    holder = SingleInstanceLock(tmp_path / "heartbeat.lock")
    assert holder.acquire() is True

    contender = SingleInstanceLock(tmp_path / "heartbeat.lock")
    assert contender.acquire() is False

    holder.release()


def test_lock_is_reacquirable_after_release(tmp_path):
    path = tmp_path / "heartbeat.lock"
    first = SingleInstanceLock(path)
    assert first.acquire() is True
    first.release()

    second = SingleInstanceLock(path)
    assert second.acquire() is True
    second.release()
