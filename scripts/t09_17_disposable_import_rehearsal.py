"""Apply a sanitized T09-17 export to a temporary disposable SQLite database twice."""

import os
import sys
import tempfile
from pathlib import Path

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from packages.legacy_importer import apply_artifacts
from packages.persistence.models import Base, CharacterCard, MemoryAtomRecord, Message, SessionRecord


def artifact_root() -> Path:
    configured = os.environ.get("T09_17_ARTIFACT_ROOT")
    if configured:
        return Path(configured)
    candidates = sorted(Path("/mnt/data/inaba-t09-16e/export/t09-17").glob("*/provenance.json"))
    if not candidates:
        raise RuntimeError("T09-17 export artifacts are unavailable")
    return candidates[-1].parent


def main() -> None:
    root = artifact_root()
    descriptor, database_path = tempfile.mkstemp(prefix="inaba-t09-17-", suffix=".sqlite3")
    os.close(descriptor)
    try:
        engine = create_engine(f"sqlite:///{database_path}")
        Base.metadata.create_all(engine)
        with Session(engine) as session:
            plan = apply_artifacts(session, root, dry_run=True)
            first = apply_artifacts(session, root, dry_run=False)
            session.commit()
            apply_artifacts(session, root, dry_run=False)
            session.commit()
            counts = [session.scalar(select(func.count(model.id))) for model in (CharacterCard, MemoryAtomRecord, SessionRecord, Message)]
        expected = [plan.cards, plan.memory_atoms, plan.sessions, plan.messages]
        if counts != expected or first.dry_run:
            raise RuntimeError("disposable import count or idempotency verification failed")
        print(
            f"Disposable import: PASS\nCards: {counts[0]}\nMemory atoms: {counts[1]}\n"
            f"Sessions: {counts[2]}\nMessages: {counts[3]}\nIdempotent reapply: PASS\nProduction changed: NO"
        )
    finally:
        Path(database_path).unlink(missing_ok=True)


if __name__ == "__main__":
    main()