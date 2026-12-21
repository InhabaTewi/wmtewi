from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Any

from sqlalchemy import select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from packages.persistence.models import (
    R12PreferenceAnalysis,
    R12PreferenceConfig,
    R12PreferenceEvidence,
    R12PreferenceScope,
    R12PreferenceVersion,
    R12ReviewCandidate,
    R12ReviewDecision,
    R12ReviewEvent,
    R12ReviewFeedback,
)

RANKER_VERSION = "r12b-rules-v2"
MIN_PREFERENCE_OBSERVATIONS = 2
SESSION_PREFERENCE_TTL = timedelta(days=30)
PROFILE_PREFERENCE_TTL = timedelta(days=180)
GLOBAL_SCOPE_KEY = sha256(b"r12b:global:approved-persona-rules").hexdigest()
GLOBAL_APPROVABLE_SIGNAL_KEYS = frozenset({"verbosity", "tone", "closing"})

_CUSTOMER_SERVICE_ENDINGS = (
    "还有什么需要帮助",
    "还有什么问题",
    "希望能帮到你",
    "如有需要随时",
    "请随时告诉我",
)
_LIVELY_MARKERS = ("哈哈", "呀", "呢", "～", "！", "✨", "😊", "😄")
_CORRECTION_MARKERS = ("更正", "不是", "并非", "实际是", "应为", "说错了", "纠正")


@dataclass(frozen=True)
class PreferenceSignal:
    key: str
    value: str
    topic_type: str
    confidence: float
    evidence_type: str
    reason: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "value": self.value,
            "topic_type": self.topic_type,
            "confidence": self.confidence,
            "evidence_type": self.evidence_type,
            "reason": self.reason,
        }


def classify_topic(text: str) -> str:
    value = text.casefold()
    if any(token in value for token in ("python", "代码", "函数", "api", "程序", "报错", "bug", "数据库")):
        return "technical"
    if any(token in value for token in ("故事", "角色", "文案", "创作", "写一段", "诗")):
        return "creative"
    if any(token in value for token in ("今天", "明天", "日常", "安排", "计划", "聊天")):
        return "daily"
    if any(token in value for token in ("为什么", "怎么", "如何", "是什么", "哪一个", "区别")):
        return "knowledge"
    return "general"


def _scope_key(scope_type: str, identity: str) -> str:
    return sha256(f"r12b:{scope_type}:{identity}".encode("utf-8")).hexdigest()


def _scope_descriptors(event: R12ReviewEvent) -> list[tuple[str, str, timedelta | None]]:
    descriptors: list[tuple[str, str, timedelta | None]] = [
        ("session", event.session_id, SESSION_PREFERENCE_TTL)
    ]
    payload = event.source_payload if isinstance(event.source_payload, dict) else {}
    speaker_id = payload.get("user_id")
    if speaker_id is None:
        return descriptors
    if event.message_type == "group":
        descriptors.append(
            ("group_user", f"{event.target_id}:{speaker_id}", PROFILE_PREFERENCE_TTL)
        )
    else:
        descriptors.append(("user", str(speaker_id), PROFILE_PREFERENCE_TTL))
    return descriptors


def _signal(
    key: str,
    value: str,
    topic_type: str,
    confidence: float,
    evidence_type: str,
    reason: str,
) -> PreferenceSignal:
    return PreferenceSignal(key, value, topic_type, confidence, evidence_type, reason)


def analyze_feedback(
    event: R12ReviewEvent,
    feedback: R12ReviewFeedback,
    decision: R12ReviewDecision,
    selected_candidate: R12ReviewCandidate | None,
) -> tuple[str, list[PreferenceSignal]]:
    topic = classify_topic(event.input_text)
    signals: list[PreferenceSignal] = []
    if event.is_proactive:
        if decision.decision_kind in {"silence", "not_send"}:
            signals.append(_signal("proactive", "suppress", topic, 0.9, "explicit_silence", "proactive_rejected"))
        elif decision.send_requested and decision.final_text:
            signals.extend(_text_style_signals(decision.final_text, topic, 0.55, "approved_proactive"))
            signals.append(_signal("proactive", "approved", topic, 0.7, "explicit_approval", "proactive_approved"))
        return topic, signals

    if decision.decision_kind == "not_send":
        signals.append(
            _signal("candidate_set", "rejected_all", topic, 0.75, "explicit_rejection", "all_candidates_rejected")
        )
        return topic, signals
    if decision.decision_kind == "training_only":
        return topic, signals

    final_text = (decision.final_text or "").strip()
    if not final_text:
        return topic, signals

    if decision.decision_kind == "edited" and selected_candidate is not None:
        original = selected_candidate.content.strip()
        if len(final_text) < len(original) * 0.75:
            signals.append(_signal("verbosity", "concise", "*", 0.9, "explicit_edit", "edited_reply_shorter"))
        elif len(final_text) > len(original) * 1.25:
            signals.append(_signal("verbosity", "detailed", "*", 0.9, "explicit_edit", "edited_reply_longer"))
        if _has_service_ending(original) and not _has_service_ending(final_text):
            signals.append(
                _signal("closing", "avoid_customer_service", "*", 0.95, "explicit_edit", "removed_service_ending")
            )
        if any(marker in final_text for marker in _CORRECTION_MARKERS):
            signals.append(
                _signal("accuracy", "careful_correction", topic, 0.9, "explicit_edit", "fact_correction_marker")
            )
        evidence_type = "explicit_edit"
        confidence = 0.8
    elif decision.decision_kind == "candidate":
        evidence_type = "candidate_choice"
        confidence = 0.35
    else:
        evidence_type = "free_text"
        confidence = 0.4

    signals.extend(_text_style_signals(final_text, "*", confidence, evidence_type))
    return topic, _deduplicate_signals(signals)


def _text_style_signals(
    text: str,
    topic: str,
    confidence: float,
    evidence_type: str,
) -> list[PreferenceSignal]:
    normalized = text.strip()
    lowered = normalized.casefold()
    signals: list[PreferenceSignal] = []
    if len(normalized) <= 52:
        signals.append(_signal("verbosity", "concise", topic, confidence, evidence_type, "short_accepted_reply"))
    elif len(normalized) >= 140 or "\n" in normalized or any(
        marker in normalized for marker in ("首先", "其次", "具体来说", "例如：")
    ):
        signals.append(_signal("verbosity", "detailed", topic, confidence, evidence_type, "detailed_accepted_reply"))
    if any(marker in normalized for marker in _LIVELY_MARKERS):
        signals.append(_signal("tone", "natural_lively", topic, confidence, evidence_type, "colloquial_style"))
    if _has_service_ending(lowered):
        signals.append(_signal("closing", "customer_service", topic, confidence, evidence_type, "service_ending_present"))
    return signals


def _has_service_ending(text: str) -> bool:
    lowered = text.casefold().rstrip("。.!！?？~～ ")
    return any(lowered.endswith(ending) for ending in _CUSTOMER_SERVICE_ENDINGS)


def _deduplicate_signals(signals: list[PreferenceSignal]) -> list[PreferenceSignal]:
    unique: dict[tuple[str, str, str], PreferenceSignal] = {}
    for signal in signals:
        key = (signal.key, signal.value, signal.topic_type)
        current = unique.get(key)
        if current is None or signal.confidence > current.confidence:
            unique[key] = signal
    return list(unique.values())


def _ensure_scope(
    session: Session,
    scope_type: str,
    key: str,
    expires_at: datetime | None,
) -> R12PreferenceScope:
    scope = session.scalar(
        select(R12PreferenceScope)
        .where(R12PreferenceScope.scope_type == scope_type, R12PreferenceScope.scope_key == key)
        .with_for_update()
    )
    if scope is not None:
        if expires_at is not None:
            scope.expires_at = expires_at
        return scope
    scope = R12PreferenceScope(
        scope_type=scope_type,
        scope_key=key,
        current_version=0,
        expires_at=expires_at,
    )
    try:
        with session.begin_nested():
            session.add(scope)
            session.flush()
    except IntegrityError:
        scope = session.scalar(
            select(R12PreferenceScope)
            .where(R12PreferenceScope.scope_type == scope_type, R12PreferenceScope.scope_key == key)
            .with_for_update()
        )
        if scope is None:
            raise
    return scope


def _apply_signals(
    state: dict[str, Any],
    signals: list[PreferenceSignal],
) -> dict[str, Any]:
    updated = deepcopy(state)
    topics = updated.setdefault("topics", {})
    for signal in signals:
        topic_state = topics.setdefault(signal.topic_type, {})
        values = topic_state.setdefault(signal.key, {})
        previous = values.get(signal.value, {"weight": 0.0, "observations": 0})
        values[signal.value] = {
            "weight": round(min(8.0, float(previous.get("weight", 0.0)) + signal.confidence), 4),
            "observations": int(previous.get("observations", 0)) + 1,
        }
    return updated


def _append_version(
    session: Session,
    scope: R12PreferenceScope,
    state: dict[str, Any],
    *,
    source_feedback_id=None,
    actor_user_id=None,
    restored_from_version: int | None = None,
) -> R12PreferenceVersion:
    previous_version = scope.current_version
    if previous_version:
        previous = session.scalar(
            select(R12PreferenceVersion)
            .where(
                R12PreferenceVersion.scope_id == scope.id,
                R12PreferenceVersion.version == previous_version,
            )
            .with_for_update()
        )
        if previous is not None:
            previous.status = "superseded"
    version = previous_version + 1
    row = R12PreferenceVersion(
        scope_id=scope.id,
        version=version,
        status="current",
        state=state,
        source_feedback_id=source_feedback_id,
        restored_from_version=restored_from_version,
        created_by_user_id=actor_user_id,
    )
    session.add(row)
    session.flush()
    scope.current_version = version
    return row


def apply_feedback_preferences(
    session: Session,
    event: R12ReviewEvent,
    feedback: R12ReviewFeedback,
    decision: R12ReviewDecision,
    selected_candidate: R12ReviewCandidate | None,
) -> R12PreferenceAnalysis:
    existing = session.scalar(
        select(R12PreferenceAnalysis).where(R12PreferenceAnalysis.review_feedback_id == feedback.id)
    )
    if existing is not None:
        return existing

    topic, signals = analyze_feedback(event, feedback, decision, selected_candidate)
    analysis_payload = {
        "signals": [signal.as_dict() for signal in signals],
        "scope_policy": "session_plus_user_or_group_user",
        "analysis_version": "rules-v1",
    }
    analysis = R12PreferenceAnalysis(
        review_feedback_id=feedback.id,
        topic_type=topic,
        analysis=analysis_payload,
    )
    session.add(analysis)
    session.flush()
    if not signals:
        return analysis

    now = datetime.now(UTC)
    for scope_type, identity, ttl in _scope_descriptors(event):
        scope = _ensure_scope(
            session,
            scope_type,
            _scope_key(scope_type, identity),
            now + ttl if ttl is not None else None,
        )
        current = session.scalar(
            select(R12PreferenceVersion).where(
                R12PreferenceVersion.scope_id == scope.id,
                R12PreferenceVersion.version == scope.current_version,
            )
        ) if scope.current_version else None
        updated_state = _apply_signals(current.state if current is not None else {}, signals)
        version = _append_version(
            session,
            scope,
            updated_state,
            source_feedback_id=feedback.id,
        )
        session.add_all(
            R12PreferenceEvidence(
                review_feedback_id=feedback.id,
                scope_id=scope.id,
                preference_version_id=version.id,
                signal_key=signal.key,
                signal_value=signal.value,
                topic_type=signal.topic_type,
                confidence=signal.confidence,
                evidence_type=signal.evidence_type,
            )
            for signal in signals
        )
    session.flush()
    return analysis


def current_preference_config(session: Session) -> R12PreferenceConfig | None:
    return session.get(R12PreferenceConfig, 1)


def preference_snapshot(session: Session, event: R12ReviewEvent) -> dict[str, Any]:
    descriptors = [
        (scope_type, _scope_key(scope_type, identity))
        for scope_type, identity, _ in _scope_descriptors(event)
    ]
    descriptors.append(("global", GLOBAL_SCOPE_KEY))
    identities = [(scope_type, scope_key) for scope_type, scope_key in descriptors]
    scopes = list(
        session.scalars(
            select(R12PreferenceScope).where(
                tuple_(R12PreferenceScope.scope_type, R12PreferenceScope.scope_key).in_(identities)
            )
        )
    ) if identities else []
    now = datetime.now(UTC)
    versions: list[dict[str, Any]] = []
    aggregated: dict[tuple[str, str, str], dict[str, Any]] = {}
    topic = classify_topic(event.input_text)
    scope_weights = {"session": 1.0, "user": 0.8, "group_user": 0.8, "global": 0.6}
    for scope in scopes:
        expiry = scope.expires_at
        if expiry is not None and expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=UTC)
        if expiry is not None and expiry <= now:
            continue
        current = session.scalar(
            select(R12PreferenceVersion).where(
                R12PreferenceVersion.scope_id == scope.id,
                R12PreferenceVersion.version == scope.current_version,
            )
        )
        if current is None:
            continue
        versions.append({"scope_type": scope.scope_type, "version": current.version})
        state_topics = current.state.get("topics", {})
        for topic_key in ("*", topic):
            for signal_key, values in state_topics.get(topic_key, {}).items():
                for signal_value, record in values.items():
                    observations = int(record.get("observations", 0))
                    if observations < MIN_PREFERENCE_OBSERVATIONS:
                        continue
                    aggregate_key = (signal_key, signal_value, topic_key)
                    item = aggregated.setdefault(
                        aggregate_key,
                        {"weight": 0.0, "observations": 0, "scope_types": set()},
                    )
                    item["weight"] += float(record.get("weight", 0.0)) * scope_weights.get(scope.scope_type, 0.0)
                    item["observations"] += observations
                    item["scope_types"].add(scope.scope_type)
    signals = [
        {
            "key": key,
            "value": value,
            "topic_type": signal_topic,
            "weight": round(item["weight"], 4),
            "observations": item["observations"],
            "scope_types": sorted(item["scope_types"]),
        }
        for (key, value, signal_topic), item in aggregated.items()
    ]
    return {
        "topic_type": topic,
        "is_proactive": event.is_proactive,
        "scope_versions": versions,
        "signals": signals,
    }


def preference_instruction(snapshot: dict[str, Any]) -> str:
    selected: dict[str, tuple[float, str]] = {}
    for item in snapshot.get("signals", []):
        key = item.get("key")
        value = item.get("value")
        if not isinstance(key, str) or not isinstance(value, str):
            continue
        old_weight, old_value = selected.get(key, (0.0, ""))
        weight = float(item.get("weight", 0.0))
        if weight > old_weight:
            selected[key] = (weight, value)
    instructions = {
        ("verbosity", "concise"): "优先简洁，避免重复铺陈。",
        ("verbosity", "detailed"): "在问题需要时提供清晰、较完整的解释。",
        ("tone", "natural_lively"): "表达自然活泼，避免僵硬模板语气。",
        ("closing", "avoid_customer_service"): "避免客服式结尾和套话。",
        ("accuracy", "careful_correction"): "对当前话题尤其注意事实核实；不确定时明确说明。",
        ("proactive", "suppress"): "除非被明确询问，避免主动发言；保持沉默也是有效选择。",
        ("candidate_set", "rejected_all"): "上一轮候选均被拒绝，请重新构思表达角度，避免复用相同措辞。",
    }
    lines = [
        instruction
        for (key, value), instruction in instructions.items()
        if (key, value) != ("proactive", "suppress") or snapshot.get("is_proactive") is True
        if selected.get(key, (0.0, ""))[1] == value
    ]
    return "\n".join(lines)


def _signal_strength(snapshot: dict[str, Any], key: str, values: set[str]) -> str | None:
    weights: dict[str, float] = {}
    for item in snapshot.get("signals", []):
        if item.get("key") == key and item.get("value") in values:
            value = str(item["value"])
            weights[value] = weights.get(value, 0.0) + float(item.get("weight", 0.0))
    if not weights:
        return None
    ranked = sorted(weights.items(), key=lambda item: (-item[1], item[0]))
    if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
        return None
    return ranked[0][0]


def score_candidate(content: str, snapshot: dict[str, Any], *, enabled: bool = True) -> tuple[float, list[str]]:
    if not enabled:
        return 0.0, ["ranking_disabled"]
    score = 0.0
    reasons: list[str] = []
    verbosity = _signal_strength(snapshot, "verbosity", {"concise", "detailed"})
    length = len(content.strip())
    is_detailed = length >= 140 or "\n" in content or any(
        marker in content for marker in ("首先", "其次", "具体来说", "例如：")
    )
    is_concise = length <= 52
    if verbosity == "concise" and is_concise:
        score += 2.0
        reasons.append("preference_concise")
    elif verbosity == "detailed" and is_detailed:
        score += 2.0
        reasons.append("preference_detailed")

    tone = _signal_strength(snapshot, "tone", {"natural_lively"})
    if tone == "natural_lively" and any(marker in content for marker in _LIVELY_MARKERS):
        score += 1.0
        reasons.append("preference_natural_lively")

    closing = _signal_strength(snapshot, "closing", {"avoid_customer_service", "customer_service"})
    has_closing = _has_service_ending(content)
    if closing == "avoid_customer_service" and not has_closing:
        score += 1.5
        reasons.append("avoids_customer_service_ending")
    elif closing == "customer_service" and has_closing:
        score += 0.5
        reasons.append("preferred_closing")

    accuracy = _signal_strength(snapshot, "accuracy", {"careful_correction"})
    if accuracy == "careful_correction" and any(
        marker in content for marker in ("可能", "不确定", "需要核实", "根据目前信息")
    ):
        score += 0.75
        reasons.append("topic_fact_careful")
    return score, reasons


def rank_candidates(
    candidates: list[R12ReviewCandidate],
    snapshot: dict[str, Any],
    *,
    enabled: bool = True,
) -> list[R12ReviewCandidate]:
    for candidate in candidates:
        score, reasons = score_candidate(candidate.content, snapshot, enabled=enabled)
        candidate.preference_score = score
        candidate.ranking_reasons = reasons
        candidate.ranker_version = RANKER_VERSION
    ranked = sorted(
        candidates,
        key=lambda item: (not item.is_valid, -(item.preference_score or 0.0), item.source_order),
    )
    for display_order, candidate in enumerate(ranked, start=1):
        candidate.display_order = display_order
    return ranked


def approve_global_signal(
    session: Session,
    *,
    feedback: R12ReviewFeedback,
    signal_key: str,
    signal_value: str,
    actor_user_id,
) -> R12PreferenceVersion:
    if signal_key not in GLOBAL_APPROVABLE_SIGNAL_KEYS:
        raise ValueError("global_signal_not_approvable")
    analysis = session.scalar(
        select(R12PreferenceAnalysis).where(R12PreferenceAnalysis.review_feedback_id == feedback.id)
    )
    if analysis is None:
        raise ValueError("preference_analysis_not_found")
    selected_signal = next(
        (
            item
            for item in analysis.analysis.get("signals", [])
            if item.get("key") == signal_key and item.get("value") == signal_value
        ),
        None,
    )
    if selected_signal is None:
        raise ValueError("global_signal_not_suggested")
    scope = _ensure_scope(session, "global", GLOBAL_SCOPE_KEY, None)
    current = session.scalar(
        select(R12PreferenceVersion).where(
            R12PreferenceVersion.scope_id == scope.id,
            R12PreferenceVersion.version == scope.current_version,
        )
    ) if scope.current_version else None
    global_signal = PreferenceSignal(
        key=signal_key,
        value=signal_value,
        topic_type="*",
        confidence=min(0.75, float(selected_signal.get("confidence", 0.5))),
        evidence_type="admin_approved_global",
        reason="approved_global_rule",
    )
    version = _append_version(
        session,
        scope,
        _apply_signals(current.state if current is not None else {}, [global_signal]),
        source_feedback_id=feedback.id,
        actor_user_id=actor_user_id,
    )
    session.add(
        R12PreferenceEvidence(
            review_feedback_id=feedback.id,
            scope_id=scope.id,
            preference_version_id=version.id,
            signal_key=signal_key,
            signal_value=signal_value,
            topic_type="*",
            confidence=global_signal.confidence,
            evidence_type="admin_approved_global",
        )
    )
    session.flush()
    return version


def rollback_preference_scope(
    session: Session,
    *,
    scope_type: str,
    scope_key: str,
    target_version: int,
    actor_user_id,
) -> R12PreferenceVersion:
    scope = session.scalar(
        select(R12PreferenceScope)
        .where(
            R12PreferenceScope.scope_type == scope_type,
            R12PreferenceScope.scope_key == scope_key,
        )
        .with_for_update()
    )
    if scope is None:
        raise LookupError("preference_scope_not_found")
    target = session.scalar(
        select(R12PreferenceVersion).where(
            R12PreferenceVersion.scope_id == scope.id,
            R12PreferenceVersion.version == target_version,
        )
    )
    if target is None:
        raise LookupError("preference_version_not_found")
    return _append_version(
        session,
        scope,
        deepcopy(target.state),
        actor_user_id=actor_user_id,
        restored_from_version=target_version,
    )


def revoke_preference_scope(
    session: Session,
    *,
    scope_type: str,
    scope_key: str,
    actor_user_id,
) -> R12PreferenceVersion:
    scope = session.scalar(
        select(R12PreferenceScope)
        .where(
            R12PreferenceScope.scope_type == scope_type,
            R12PreferenceScope.scope_key == scope_key,
        )
        .with_for_update()
    )
    if scope is None:
        raise LookupError("preference_scope_not_found")
    return _append_version(session, scope, {"topics": {}}, actor_user_id=actor_user_id)


def config_snapshot(session: Session) -> dict[str, Any]:
    row = current_preference_config(session)
    if row is None:
        return {
            "ranking_enabled": True,
            "prompt_adaptation_enabled": True,
            "ranker_version": RANKER_VERSION,
        }
    return {
        "ranking_enabled": row.ranking_enabled,
        "prompt_adaptation_enabled": row.prompt_adaptation_enabled,
        "ranker_version": RANKER_VERSION,
    }


def ensure_config(session: Session) -> R12PreferenceConfig:
    row = session.get(R12PreferenceConfig, 1)
    if row is None:
        row = R12PreferenceConfig(
            id=1,
            ranking_enabled=True,
            prompt_adaptation_enabled=True,
            ranker_version=RANKER_VERSION,
        )
        session.add(row)
        session.flush()
    return row
