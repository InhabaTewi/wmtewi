"""Summarise the ch16 soak evidence against the real R13-09 DB and synthetic OneBot sink (read-only)."""

from __future__ import annotations

import json
import statistics
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import r13_09_w01_real_acceptance as d
from r13_09_w01_lib import outbound_since, sql_json

EVIDENCE = Path(__file__).resolve().parents[1] / "reports" / "r13-09-windows-01" / "evidence"


def pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(round(q * (len(ordered) - 1))))], 3)


def stats(values: list[float]) -> dict:
    return {"n": len(values), "mean": round(statistics.fmean(values), 3) if values else None,
            "p50": pct(values, 0.5), "p95": pct(values, 0.95), "max": round(max(values), 3) if values else None}


def main() -> None:
    soak = json.loads((EVIDENCE / "ch16-soak.json").read_text(encoding="utf-8"))
    start, end = soak["started_at_epoch"], soak["ended_at_epoch"]
    start_iso = datetime.fromtimestamp(start, timezone.utc).isoformat()
    end_iso = datetime.fromtimestamp(end + 900, timezone.utc).isoformat()
    steps = soak["cases"][0]["steps"]
    bot = str(d.BOT)

    http = Counter(str(step.get("http", step.get("error"))) for step in steps)
    actions = Counter(step.get("body", {}).get("action") for step in steps)
    by_kind = Counter(step["kind"] for step in steps)
    client_latency = [step["elapsed_s"] for step in steps if step.get("body", {}).get("action") == "reply"]

    events = sql_json(f"""
        select coalesce(json_agg(json_build_object('raw', raw_event_id, 'user', channel_user_key, 'type', message_type,
               'group', group_id, 'target', outbound_target, 'status', status, 'out', outbound_status,
               'out_id', outbound_message_id, 'sent_at', extract(epoch from outbound_sent_at),
               'created', extract(epoch from created_at), 'provider', model_provider, 'session', chat_session_id,
               'failure', failure_category)), '[]')
        from channel_events where channel = 'qq' and created_at >= '{start_iso}' and created_at <= '{end_iso}';""")
    jobs = sql_json(f"""
        select coalesce(json_agg(json_build_object('status', status, 'type', job_type, 'error', error_code,
               'wait', extract(epoch from claimed_at - queued_at), 'run', extract(epoch from completed_at - claimed_at),
               'queued', extract(epoch from queued_at), 'claimed', extract(epoch from claimed_at),
               'retry', retry_count, 'worker', claimed_by_worker_id)), '[]')
        from inference_jobs where created_at >= '{start_iso}' and created_at <= '{end_iso}';""")

    sent = [e for e in events if e["out"] == "sent"]
    wrong_target = [e for e in sent if e["target"] != (e["group"] if e["type"] == "group" else e["user"])]
    per_raw = Counter(e["raw"] for e in events)
    out_ids = Counter(int(e["out_id"]) for e in sent if e["out_id"] is not None)
    stop = next((item for item in soak["soak_log"] if item["kind"] == "emergency_stop"), None)
    stop_window = (start + stop["t"] - stop["duration_s"], start + stop["t"]) if stop else None
    sent_during_stop = [e for e in sent if stop_window and stop_window[0] <= (e["sent_at"] or 0) <= stop_window[1]]
    self_replies = [e for e in events if e["user"] == bot and e["out"] == "sent"]
    private_sessions = {}
    for e in events:
        if e["type"] == "private" and e["session"]:
            private_sessions.setdefault(e["session"], set()).add(e["user"])
    shared_private = {k: sorted(v) for k, v in private_sessions.items() if len(v) > 1}
    group_sessions = {}
    for e in events:
        if e["type"] == "group" and e["session"]:
            group_sessions.setdefault(e["session"], set()).add(e["group"])
    shared_group = {k: sorted(v) for k, v in group_sessions.items() if len(v) > 1}

    baseline = min((int(e["out_id"]) for e in sent if e["out_id"] is not None), default=None)
    sink = outbound_since(baseline - 1) if baseline else []
    sink_in_window = [item for item in sink if item["message_id"] <= max(out_ids, default=0)]
    job_status = Counter(f"{j['type']}:{j['status']}:{j['error'] or ''}" for j in jobs)
    waits = [j["wait"] for j in jobs if j["wait"] is not None]
    runs = [j["run"] for j in jobs if j["run"] is not None]
    # Max jobs simultaneously waiting for a Worker claim, from queued/claimed timestamps.
    edges = sorted([(j["queued"], 1) for j in jobs if j["queued"]] +
                   [(j["claimed"], -1) for j in jobs if j["claimed"]])
    depth = peak_depth = 0
    for _, delta in edges:
        depth += delta
        peak_depth = max(peak_depth, depth)

    summary = {
        "duration_s": soak["duration_s"],
        "simulated_messages_posted": len(steps),
        "posted_by_kind": dict(by_kind),
        "http_status": dict(http),
        "http_500": http.get("500", 0), "http_503": http.get("503", 0),
        "ingress_actions": dict(actions),
        "ingress_actions_by_kind": {kind: dict(Counter(s.get("body", {}).get("action") for s in steps if s["kind"] == kind))
                                    for kind in by_kind},
        "channel_events": len(events),
        "channel_event_status": dict(Counter(e["status"] for e in events)),
        "outbound_status": dict(Counter(e["out"] for e in events)),
        "model_triggered_events": sum(1 for e in events if e["provider"]),
        "simulated_sends": len(sent),
        "sink_records_in_window": len(sink_in_window),
        "duplicate_raw_events": sum(1 for v in per_raw.values() if v > 1),
        "duplicate_outbound_ids": sum(1 for v in out_ids.values() if v > 1),
        "wrong_target_sends": len(wrong_target),
        "self_loop_replies": len(self_replies),
        "sent_during_emergency_stop": len(sent_during_stop),
        "emergency_stop": stop,
        "private_sessions_shared_by_users": shared_private,
        "group_sessions_shared_by_groups": shared_group,
        "inference_jobs": len(jobs),
        "inference_job_status": dict(job_status),
        "jobs_expired": sum(1 for j in jobs if j["status"] in {"EXPIRED", "expired"} or (j["error"] or "").lower().find("expire") >= 0),
        "jobs_workers": dict(Counter(j["worker"] for j in jobs)),
        "claim_wait_s": stats(waits),
        "model_run_s": stats(runs),
        "peak_unclaimed_queue_depth": peak_depth,
        "reply_client_latency_s": stats(client_latency),
        "gpu": soak["gpu"],
        "real_qq_platform_sends": 0,
        "real_qq_note": "ingress/outbound only go to the synthetic OneBot contract container; no NapCat/QQ login exists",
    }
    (EVIDENCE / "ch16-soak-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
