"""Restricted journal metadata index, independent of the Core database."""

import json
import os
import re
import selectors
import sqlite3
import stat
import subprocess
import time
from contextlib import closing
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from uuid import UUID

UNIT = re.compile(r"[A-Za-z0-9_.@:-]{1,128}\.service\Z")
WORKER = re.compile(r"[A-Za-z0-9_.-]{1,64}\Z")
CURSOR = re.compile(r"[A-Za-z0-9=;_-]{1,1024}\Z")
MAX_ROWS = 10000
MAX_PAGES = 4096
MAX_BATCH = 500
MAX_OUTPUT = 2 * 1024 * 1024
RETENTION = timedelta(days=7)


def _check_path(path: Path, *, writer: bool = False) -> None:
    if not path.is_absolute():
        raise ValueError("Index path must be absolute")
    parent = path.parent.lstat()
    if not stat.S_ISDIR(parent.st_mode) or parent.st_mode & 0o027:
        raise ValueError("Index directory must not be public or group-writable")
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_mode & 0o137 or info.st_uid != parent.st_uid
            or info.st_gid != parent.st_gid or (writer and info.st_uid != os.geteuid())):
        raise ValueError("Index ownership or permissions are unsafe")


def open_writer(path: Path) -> sqlite3.Connection:
    parent = path.parent.lstat()
    if (not path.is_absolute() or not stat.S_ISDIR(parent.st_mode)
            or parent.st_uid != os.geteuid() or parent.st_mode & 0o027):
        raise ValueError("Index directory ownership or permissions are unsafe")
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        _check_path(path, writer=True)
    else:
        os.close(fd)
    _check_path(path, writer=True)
    db = sqlite3.connect(path, timeout=2)
    db.execute(f"PRAGMA max_page_count={MAX_PAGES}")
    db.execute("PRAGMA secure_delete=ON")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, unit TEXT NOT NULL, cursor TEXT NOT NULL,
            timestamp_us INTEGER NOT NULL, priority INTEGER, trace_id TEXT, job_id TEXT, worker_id TEXT,
            UNIQUE(unit, cursor)
        );
        CREATE INDEX IF NOT EXISTS events_unit_id ON events(unit, id);
        CREATE INDEX IF NOT EXISTS events_job ON events(job_id, id);
        CREATE INDEX IF NOT EXISTS events_trace ON events(trace_id, id);
        CREATE TABLE IF NOT EXISTS sources (
            unit TEXT PRIMARY KEY, cursor TEXT, last_success TEXT, state TEXT NOT NULL
        );
    """)
    return db


def open_reader(path: Path) -> sqlite3.Connection:
    _check_path(path)
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)
    db.row_factory = sqlite3.Row
    return db


def _uuid(value: object) -> str | None:
    try:
        return str(UUID(value)) if isinstance(value, str) else None
    except ValueError:
        return None


def _entry(unit: str, raw: dict) -> tuple | None:
    if raw.get("_SYSTEMD_UNIT") != unit:
        return None
    cursor = raw.get("__CURSOR")
    stamp = raw.get("__REALTIME_TIMESTAMP")
    if not isinstance(cursor, str) or not CURSOR.fullmatch(cursor):
        raise ValueError("Invalid journal cursor")
    if (not isinstance(stamp, str) or not stamp.isascii() or not stamp.isdigit()
            or len(stamp) > 18 or int(stamp) > 253402300799999999):
        raise ValueError("Invalid journal timestamp")
    priority = raw.get("PRIORITY")
    level = int(priority) if isinstance(priority, str) and priority in "01234567" and len(priority) == 1 else None
    worker = raw.get("WMTEWI_WORKER_ID")
    worker = sha256(worker.encode()).hexdigest() if isinstance(worker, str) and WORKER.fullmatch(worker) else None
    return (unit, cursor, int(stamp), level, _uuid(raw.get("WMTEWI_TRACE_ID")), _uuid(raw.get("WMTEWI_JOB_ID")), worker)


def read_journal(unit: str, cursor: str | None) -> list[dict]:
    args = [
        "/usr/bin/journalctl", "--no-pager", "--output=json", f"--unit={unit}",
        f"--lines={MAX_BATCH + 1}",
        "--output-fields=_SYSTEMD_UNIT,PRIORITY,WMTEWI_TRACE_ID,WMTEWI_JOB_ID,WMTEWI_WORKER_ID",
    ]
    if cursor:
        if not CURSOR.fullmatch(cursor):
            raise ValueError("Invalid saved cursor")
        args.append(f"--after-cursor={cursor}")
    process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    assert process.stdout is not None
    selector = selectors.DefaultSelector()
    selector.register(process.stdout, selectors.EVENT_READ)
    data = bytearray()
    deadline = time.monotonic() + 15
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not selector.select(remaining):
                raise TimeoutError("Journal collection timed out")
            chunk = os.read(process.stdout.fileno(), 8192)
            if not chunk:
                break
            data.extend(chunk)
            if len(data) > MAX_OUTPUT:
                raise ValueError("Journal batch exceeds output limit")
        if process.wait(timeout=max(deadline - time.monotonic(), 0.1)) != 0:
            raise RuntimeError("Journal collection failed")
    finally:
        selector.close()
        if process.poll() is None:
            process.kill()
            process.wait()
        process.stdout.close()
    records = [json.loads(line) for line in data.splitlines()]
    if len(records) > MAX_BATCH:
        raise ValueError("Journal batch saturated; cursor not advanced")
    if not all(isinstance(record, dict) for record in records):
        raise ValueError("Invalid journal record")
    return records


def collect_once(path: Path, unit: str) -> int:
    if not UNIT.fullmatch(unit):
        raise ValueError("Only a named systemd service unit is allowed")
    with closing(open_writer(path)) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
            state = db.execute("SELECT cursor FROM sources WHERE unit=?", (unit,)).fetchone()
            records = read_journal(unit, state[0] if state else None)
            entries = [item for record in records if (item := _entry(unit, record)) is not None]
            now = datetime.now(UTC)
            with db:
                db.executemany(
                    "INSERT OR IGNORE INTO events(unit,cursor,timestamp_us,priority,trace_id,job_id,worker_id) VALUES(?,?,?,?,?,?,?)",
                    entries,
                )
                db.execute("DELETE FROM events WHERE timestamp_us < ?", (int((now - RETENTION).timestamp() * 1_000_000),))
                db.execute("DELETE FROM events WHERE id NOT IN (SELECT id FROM events ORDER BY id DESC LIMIT ?)", (MAX_ROWS,))
                cursor = entries[-1][1] if entries else (state[0] if state else None)
                db.execute(
                    "INSERT INTO sources(unit,cursor,last_success,state) VALUES(?,?,?,'ok') "
                    "ON CONFLICT(unit) DO UPDATE SET cursor=excluded.cursor,last_success=excluded.last_success,state='ok'",
                    (unit, cursor, now.isoformat()),
                )
            return len(entries)
        except (OSError, ValueError, RuntimeError, TimeoutError, sqlite3.Error):
            db.rollback()
            with db:
                db.execute(
                    "INSERT INTO sources(unit,state) VALUES(?,'error') "
                    "ON CONFLICT(unit) DO UPDATE SET state='error'", (unit,),
                )
            raise
