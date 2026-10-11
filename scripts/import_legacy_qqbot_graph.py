#!/usr/bin/env python3
"""Import legacy qqbot relationship edges into the Core memory graph."""

from __future__ import annotations

import argparse
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from packages.persistence.models import MemoryAtomRecord, MemoryLink


IMPORT_NAMESPACE = "https://wmtewi.space/import/legacy-qqbot-graph/"


def node_id(value: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"{IMPORT_NAMESPACE}node/{value}"))


def normalized_relation(value: str) -> str:
    relation = re.sub(r"[^0-9A-Za-z_\-\u4e00-\u9fff]", "_", value.strip())
    return (relation or "related_to")[:64]


def import_edges(session: Session, records: list[dict[str, object]], *, dry_run: bool) -> dict[str, int]:
    summary = {"edges_seen": 0, "nodes_created": 0, "edges_created": 0, "skipped": 0}
    now = datetime.now(UTC)
    for record in records:
        subject = record.get("subject")
        predicate = record.get("predicate")
        object_ = record.get("object")
        if not all(isinstance(value, str) and value.strip() for value in (subject, predicate, object_)):
            raise ValueError("legacy relationship is missing subject, predicate, or object")
        summary["edges_seen"] += 1
        source_id = node_id(subject)
        target_id = node_id(object_)
        relation = normalized_relation(predicate)

        for identifier, value in ((source_id, subject), (target_id, object_)):
            if session.get(MemoryAtomRecord, identifier) is not None:
                continue
            summary["nodes_created"] += 1
            if not dry_run:
                session.add(
                    MemoryAtomRecord(
                        id=identifier,
                        type="stable_fact",
                        subject_id=value,
                        persona_id="inaba",
                        content=value,
                        scope="legacy-qqbot-graph",
                        importance=0.5,
                        confidence=1.0,
                        confirmed=True,
                        source_runtime_mode="import",
                        created_at=now,
                        updated_at=now,
                    )
                )
        existing = session.scalar(
            select(MemoryLink).where(
                MemoryLink.source_id == source_id,
                MemoryLink.target_id == target_id,
                MemoryLink.relation == relation,
            )
        )
        if existing is not None:
            summary["skipped"] += 1
        else:
            summary["edges_created"] += 1
            if not dry_run:
                session.add(MemoryLink(source_id=source_id, target_id=target_id, relation=relation))
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not args.database_url:
        raise ValueError("DATABASE_URL is required")
    records = json.loads(args.source.read_text(encoding="utf-8"))
    if not isinstance(records, list):
        raise ValueError("legacy relationships file must contain a JSON list")
    engine = create_engine(args.database_url)
    with Session(engine) as session:
        summary = import_edges(session, records, dry_run=args.dry_run)
        if not args.dry_run:
            session.commit()
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()