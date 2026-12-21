from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.local_model.service import LocalModelService
from packages.persistence.models import (
    R12ReviewCandidate,
    R12ReviewDecision,
    R12ReviewEvent,
    R12ReviewFeedback,
    R12TrainingDataset,
    R12TrainingSample,
    TrainingCandidate,
)
from packages.schemas.local_model import DatasetCreate
from packages.persistence.models import User

_PRIVATE_TEXT_PATTERNS = (
    re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE),
    re.compile(r"\b(?:sk|ghp|gho|github_pat)_[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\b1[3-9]\d{9}\b"),
)


def _system_prompt(event: R12ReviewEvent) -> str:
    messages = event.context_snapshot.get("messages", [])
    if isinstance(messages, list):
        for item in messages:
            if isinstance(item, dict) and item.get("role") == "system" and isinstance(item.get("content"), str):
                return item["content"]
    return ""


def _context_messages(event: R12ReviewEvent) -> list[dict[str, str]]:
    messages = event.context_snapshot.get("messages")
    if isinstance(messages, list):
        context_messages = [
            {"role": item["role"], "content": item["content"]}
            for item in messages
            if isinstance(item, dict)
            and isinstance(item.get("role"), str)
            and isinstance(item.get("content"), str)
        ]
        if any(message["role"] == "user" for message in context_messages):
            return context_messages
    return [{"role": "user", "content": event.input_text}]


def _chat_prompt(event: R12ReviewEvent) -> list[dict[str, str]]:
    transcript = [
        message for message in _context_messages(event)
        if message["role"] in {"user", "assistant"}
    ]
    first_user = next(
        (index for index, message in enumerate(transcript) if message["role"] == "user"),
        None,
    )
    if first_user is None:
        return [{"role": "user", "content": event.input_text}]

    normalized: list[dict[str, str]] = []
    for message in transcript[first_user:]:
        if normalized and normalized[-1]["role"] == message["role"]:
            normalized[-1]["content"] = f"{normalized[-1]['content']}\n{message['content']}"
        else:
            normalized.append(dict(message))
    return normalized


def _sample_source(event: R12ReviewEvent) -> dict[str, Any]:
    return {
        "kind": "r12_review",
        "persona_version": event.persona_version,
        "model_version": event.model_version,
        "generation_parameters": event.generation_parameters,
    }


def _quality_flags(text: str) -> list[str]:
    flags = ["requires_human_content_review"]
    if len(text.strip()) < 4:
        flags.append("too_short_for_training")
    if any(pattern.search(text) for pattern in _PRIVATE_TEXT_PATTERNS):
        flags.append("possible_personal_or_credential_data")
    return flags


def capture_training_samples(
    session: Session,
    *,
    event: R12ReviewEvent,
    feedback: R12ReviewFeedback,
    decision: R12ReviewDecision,
    selected_candidate: R12ReviewCandidate | None,
) -> list[R12TrainingSample]:
    samples: list[R12TrainingSample] = []
    final_text = (decision.final_text or "").strip()
    full_context = _context_messages(event)
    prompt_messages = _chat_prompt(event)
    if event.is_proactive:
        payload = {
            "intent": event.proactive_intent or event.input_text,
            "decision": "approved" if decision.send_requested else "silence_or_rejected",
            "chosen": final_text or None,
            "context": full_context,
            "source": _sample_source(event),
        }
        samples.append(
            R12TrainingSample(
                review_feedback_id=feedback.id,
                sample_type="proactive",
                status="pending_review",
                payload=payload,
                quality_flags=_quality_flags(final_text) if final_text else ["requires_human_decision_review"],
            )
        )
    elif decision.decision_kind == "not_send":
        samples.append(
            R12TrainingSample(
                review_feedback_id=feedback.id,
                sample_type="ranking",
                status="pending_review",
                payload={
                    "input": event.input_text,
                    "context": full_context,
                    "candidates": feedback.candidates_snapshot,
                    "decision": "reject_all",
                    "negative_label_scope": "whole_candidate_set_only",
                    "rubric": ["human_rejected_all_candidates"],
                    "source": _sample_source(event),
                },
                quality_flags=["no_individual_candidate_marked_negative"],
            )
        )
    elif final_text:
        sft_payload = {
            "messages": [*prompt_messages, {"role": "assistant", "content": final_text}],
            "context": full_context,
            "source": {
                "system_prompt": _system_prompt(event),
                **_sample_source(event),
                "review_feedback_id": str(feedback.id),
            },
        }
        samples.append(
            R12TrainingSample(
                review_feedback_id=feedback.id,
                sample_type="sft",
                status="pending_review",
                payload=sft_payload,
                quality_flags=_quality_flags(final_text),
            )
        )
        if decision.decision_kind == "edited" and selected_candidate is not None:
            rejected = selected_candidate.content.strip()
            if rejected and rejected != final_text:
                samples.append(
                    R12TrainingSample(
                        review_feedback_id=feedback.id,
                        sample_type="dpo",
                        status="pending_review",
                        payload={
                            "prompt": {
                                "messages": prompt_messages,
                                "context": full_context,
                                "system_prompt": _system_prompt(event),
                            },
                            "chosen": final_text,
                            "rejected": rejected,
                            "comparison_basis": "explicit_human_edit_of_selected_candidate",
                            "source": _sample_source(event),
                        },
                        quality_flags=_quality_flags(final_text),
                    )
                )
        if decision.decision_kind in {"candidate", "edited"} and selected_candidate is not None:
            ranking_payload = {
                "input": event.input_text,
                "context": full_context,
                "candidates": feedback.candidates_snapshot,
                "selected_candidate_id": str(selected_candidate.id),
                "selected_display_order": selected_candidate.display_order,
                "selection_status": (
                    "selected_then_revised" if decision.decision_kind == "edited" else "selected"
                ),
                "rubric": [
                    "human_selected_candidate",
                    *(
                        ["human_revised_selected_candidate"]
                        if decision.decision_kind == "edited"
                        else []
                    ),
                ],
                "source": _sample_source(event),
            }
            if decision.decision_kind == "edited":
                ranking_payload["human_edited_final"] = final_text
            samples.append(
                R12TrainingSample(
                    review_feedback_id=feedback.id,
                    sample_type="ranking",
                    status="pending_review",
                    payload=ranking_payload,
                    quality_flags=[
                        "unselected_candidates_are_not_negative_labels",
                        *(
                            ["selected_candidate_was_edited"]
                            if decision.decision_kind == "edited"
                            else []
                        ),
                    ],
                )
            )
    session.add_all(samples)
    session.flush()
    return samples


def training_sample_read(sample: R12TrainingSample) -> dict[str, Any]:
    payload = sample.payload
    content = payload.get("chosen") if isinstance(payload, dict) else None
    if content is None and isinstance(payload, dict):
        messages = payload.get("messages")
        if isinstance(messages, list) and messages:
            content = messages[-1].get("content") if isinstance(messages[-1], dict) else None
    return {
        "id": sample.id,
        "review_feedback_id": sample.review_feedback_id,
        "sample_type": sample.sample_type,
        "status": sample.status,
        "preview": content[:240] if isinstance(content, str) else None,
        "quality_flags": sample.quality_flags,
        "created_at": sample.created_at.isoformat(),
        "reviewed_at": sample.reviewed_at.isoformat() if sample.reviewed_at else None,
        "frozen_dataset_id": sample.frozen_dataset_id,
    }


def _canonical_jsonl(records: list[dict[str, Any]]) -> str:
    return "".join(
        json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
        for record in records
    )


def freeze_training_dataset(
    session: Session,
    *,
    dataset_kind: str,
    version: str,
    actor: User,
) -> R12TrainingDataset:
    if dataset_kind not in {"sft", "dpo", "proactive", "ranking"}:
        raise ValueError("unsupported_dataset_kind")
    if not version.strip() or len(version) > 128:
        raise ValueError("invalid_dataset_version")
    samples = list(
        session.scalars(
            select(R12TrainingSample)
            .where(
                R12TrainingSample.sample_type == dataset_kind,
                R12TrainingSample.status == "approved",
                R12TrainingSample.frozen_dataset_id.is_(None),
            )
            .order_by(R12TrainingSample.created_at, R12TrainingSample.id)
            .with_for_update()
        )
    )
    if not samples:
        raise ValueError("no_approved_samples")
    records = [sample.payload for sample in samples]
    content = _canonical_jsonl(records)
    checksum = hashlib.sha256(content.encode("utf-8")).hexdigest()
    dataset = R12TrainingDataset(
        dataset_kind=dataset_kind,
        version=version,
        status="frozen",
        sample_count=len(samples),
        sha256=checksum,
        manifest={
            "format": "jsonl",
            "jsonl_content": content,
            "sample_ids": [str(sample.id) for sample in samples],
            "source": "r12_review_approved_samples",
            "training_started": False,
        },
        created_by_user_id=actor.id,
    )
    session.add(dataset)
    session.flush()

    local_dataset_id = None
    if dataset_kind == "sft":
        rows = [sample.payload for sample in samples]
        validation_count = max(1, len(rows) // 5) if len(rows) > 1 else 0
        validation = rows[-validation_count:] if validation_count else []
        training = rows[:-validation_count] if validation_count else rows
        local_dataset = LocalModelService(session).create_dataset(
            DatasetCreate(
                name=f"R12-B SFT {version}",
                dataset_type="chat_sft",
                source="r12-review-approved",
                character_key="inaba_miyume",
                jsonl_content=_canonical_jsonl(training),
                dataset_version=version,
                validation_jsonl_content=_canonical_jsonl(validation),
            ),
            actor,
        )
        local_dataset_id = local_dataset.dataset_id
    elif dataset_kind == "dpo":
        local_dataset = LocalModelService(session).create_dataset(
            DatasetCreate(
                name=f"R12-B DPO {version}",
                dataset_type="preference_pair",
                source="r12-review-approved",
                character_key="inaba_miyume",
                jsonl_content=content,
            ),
            actor,
        )
        local_dataset_id = local_dataset.dataset_id

    dataset.local_model_dataset_id = local_dataset_id
    for sample in samples:
        sample.status = "frozen"
        sample.frozen_dataset_id = dataset.id
    session.flush()
    return dataset


def export_training_dataset(dataset: R12TrainingDataset) -> dict[str, Any]:
    content = str(dataset.manifest.get("jsonl_content", ""))
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    if digest != dataset.sha256:
        raise ValueError("dataset_checksum_mismatch")
    return {
        "id": dataset.id,
        "dataset_kind": dataset.dataset_kind,
        "version": dataset.version,
        "status": dataset.status,
        "sample_count": dataset.sample_count,
        "sha256": digest,
        "jsonl_content": content,
        "local_model_dataset_id": dataset.local_model_dataset_id,
        "created_at": dataset.created_at.isoformat(),
    }


def approve_training_sample(
    session: Session,
    *,
    sample_id: UUID,
    approved: bool,
    actor: User,
) -> R12TrainingSample:
    sample = session.scalar(
        select(R12TrainingSample)
        .where(R12TrainingSample.id == sample_id)
        .with_for_update()
    )
    if sample is None:
        raise LookupError("training_sample_not_found")
    if sample.status != "pending_review":
        raise ValueError("training_sample_not_pending")
    sample.status = "approved" if approved else "rejected"
    sample.reviewed_by_user_id = actor.id
    sample.reviewed_at = datetime.now(UTC)
    feedback = session.get(R12ReviewFeedback, sample.review_feedback_id)
    if feedback is not None and feedback.trace_id is not None and sample.sample_type == "sft":
        candidate = session.scalar(
            select(TrainingCandidate).where(TrainingCandidate.trace_id == feedback.trace_id)
        )
        if candidate is not None:
            candidate.approved = approved
            candidate.reason = "r12b_admin_approved" if approved else "r12b_admin_rejected"
    session.flush()
    return sample
