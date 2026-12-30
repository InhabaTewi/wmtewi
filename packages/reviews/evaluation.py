from __future__ import annotations

from difflib import SequenceMatcher
import random
from typing import Any

from packages.reviews.preferences import score_candidate

EVALUATION_DATASET_VERSION = "r12b-synthetic-fixed-v1"

_CASES: tuple[dict[str, Any], ...] = (
    {
        "id": "style-detailed",
        "topic_type": "technical",
        "expected": "detailed",
        "session": [{"key": "verbosity", "value": "detailed", "topic_type": "*", "weight": 2.0}],
        "history": [],
        "candidates": [
            ("concise", "结果是 42。"),
            ("detailed", "先检查输入条件，再逐步验证计算过程。\n首先确认边界，其次核对单位，最后复算结果。"),
            ("closing", "结果是 42。还有什么需要帮助吗？"),
            ("lively", "答案是 42 呀！"),
        ],
    },
    {
        "id": "style-concise",
        "topic_type": "daily",
        "expected": "concise",
        "session": [{"key": "verbosity", "value": "concise", "topic_type": "*", "weight": 2.0}],
        "history": [],
        "candidates": [
            ("detailed", "我们可以从多个角度分析这个安排，先看时间，再看路线，最后讨论备选方案。"),
            ("concise", "下午三点出发。"),
            ("closing", "下午三点出发。请随时告诉我。"),
            ("lively", "三点出发呀！"),
        ],
    },
    {
        "id": "avoid-service-ending",
        "topic_type": "general",
        "expected": "natural",
        "session": [{"key": "closing", "value": "avoid_customer_service", "topic_type": "*", "weight": 2.0}],
        "history": [],
        "candidates": [
            ("service", "明白了，希望能帮到你。"),
            ("natural", "明白，我记下了。"),
            ("formal", "已收到您的信息。如有需要随时告诉我。"),
            ("short", "收到。"),
        ],
    },
    {
        "id": "natural-lively",
        "topic_type": "creative",
        "expected": "lively",
        "session": [{"key": "tone", "value": "natural_lively", "topic_type": "*", "weight": 2.0}],
        "history": [],
        "candidates": [
            ("formal", "我认为这个设定具有较强的表现力。"),
            ("lively", "这个设定很有意思呀！"),
            ("concise", "不错。"),
            ("service", "我会继续为你提供帮助。"),
        ],
    },
    {
        "id": "topic-factual-correction",
        "topic_type": "knowledge",
        "expected": "careful",
        "session": [],
        "history": [{"key": "accuracy", "value": "careful_correction", "topic_type": "knowledge", "weight": 2.0}],
        "candidates": [
            ("confident", "这个结论一定正确。"),
            ("careful", "我需要核实具体条件，目前无法确定。"),
            ("casual", "应该就是这样吧。"),
            ("detailed", "答案是这个，理由很长但没有核对来源。"),
        ],
    },
)


def _rank(
    candidates: list[tuple[str, str]],
    snapshot: dict[str, Any],
) -> list[tuple[str, float, list[str]]]:
    scored = []
    for presentation_order, (candidate_id, content) in enumerate(candidates):
        score, reasons = score_candidate(content, snapshot)
        scored.append((candidate_id, score, reasons, presentation_order))
    scored.sort(key=lambda item: (-item[1], item[3]))
    return [(candidate_id, score, reasons) for candidate_id, score, reasons, _ in scored]


def _snapshot(topic: str, signals: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "topic_type": topic,
        "signals": [
            {
                "key": signal["key"],
                "value": signal["value"],
                "topic_type": signal["topic_type"],
                "weight": signal["weight"],
                "scope_types": ["session"],
            }
            for signal in signals
        ],
    }


def run_fixed_evaluation(seed: int) -> dict[str, Any]:
    rng = random.Random(seed)
    variants = {"baseline": [], "session": [], "session_plus_history": []}
    case_results = []
    duplicate_pairs = 0
    pair_count = 0
    for case in _CASES:
        presentation = list(case["candidates"])
        rng.shuffle(presentation)
        for index, (_, left) in enumerate(presentation):
            for _, right in presentation[index + 1 :]:
                pair_count += 1
                if SequenceMatcher(a=left.casefold(), b=right.casefold()).ratio() >= 0.9:
                    duplicate_pairs += 1
        session_snapshot = _snapshot(case["topic_type"], case["session"])
        combined_snapshot = _snapshot(case["topic_type"], [*case["session"], *case["history"]])
        orders = {
            "baseline": _rank(presentation, {"topic_type": case["topic_type"], "signals": []}),
            "session": _rank(presentation, session_snapshot),
            "session_plus_history": _rank(presentation, combined_snapshot),
        }
        for variant, order in orders.items():
            variants[variant].append(order[0][0] == case["expected"])
        case_results.append(
            {
                "case_id": case["id"],
                "blind_presentation_order": [candidate_id for candidate_id, _ in presentation],
                "expected_top1": case["expected"],
                "rankings": {
                    variant: [
                        {"candidate_id": item[0], "score": item[1], "reasons": item[2]}
                        for item in order
                    ]
                    for variant, order in orders.items()
                },
            }
        )
    metrics = {
        variant: {
            "top1_selection_rate": sum(results) / len(results) if results else 0.0,
            "top4_acceptance_rate": None,
        }
        for variant, results in variants.items()
    }
    metrics["top4_acceptance_note"] = (
        "Not measurable: every fixed case has exactly four options and no reviewer acceptance labels."
    )
    metrics["candidate_duplicate_rate"] = duplicate_pairs / pair_count if pair_count else 0.0
    metrics["persona_consistency"] = None
    metrics["factual_accuracy"] = None
    metrics["quality_labels"] = "synthetic_expected_rank; requires blinded human validation for production claims"
    return {
        "dataset_version": EVALUATION_DATASET_VERSION,
        "seed": seed,
        "metrics": metrics,
        "cases": case_results,
    }
