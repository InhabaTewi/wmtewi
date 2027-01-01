"""Probe real synthetic Core chat, retrieval, versioning, and private memory together."""

import argparse
import json
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import httpx


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--port", type=int, default=25577)
    args = parser.parse_args()
    with httpx.Client(base_url=f"http://127.0.0.1:{args.port}", timeout=120, trust_env=False) as client:
        def api(method: str, path: str, body=None):
            return client.request(method, path, json=body).raise_for_status().json()

        token = api("POST", "/auth/dev-login", {
            "username": f"r13-synthetic-quality-{uuid4().hex[:10]}", "display_name": "Synthetic quality fixture",
        })["access_token"]
        client.headers.update({"Authorization": f"Bearer {token}"})
        def session():
            return api("POST", "/user/sessions", {})["id"]

        def chat(text: str, strict: bool, thread: str | None = None):
            return api("POST", f"/user/sessions/{thread or session()}/messages", {
                "content": text, "require_knowledge_sources": strict,
            })["assistant_message"]

        api("PUT", "/user/memory/policy", {"policy": "high_confidence"})
        seed = session()
        chat("I prefer porcelain astronomy puzzles", False, seed)
        collection = api("POST", "/user/knowledge/collections", {"name": "Synthetic release cards"})["id"]
        docs = f"/user/knowledge/collections/{collection}/documents"

        subjects = ("Quartz", "Cedar", "Jasper", "Silver", "Beryl", "Indigo", "Linen", "Copper", "Amber", "Basalt")
        catalog = []
        for i, name in enumerate(subjects):
            for side, qualifier in enumerate(("Aurora", "Auroral")):
                label = f"{name} {qualifier}"
                code = f"WRK-{4100 + 17 * i + side:04d}"
                filename = f"{name.lower()}-{qualifier.lower()}-release.md"
                result = api("POST", docs, {
                    "source_uri": filename, "content": (
                        f"# {label} release record\nThe release identifier for {label} is {code}. "
                        f"This document applies only to {label}, not the similarly named release."
                    ),
                })
                catalog.append((label, code, filename, result["version"]))

        cases = []
        missing_fields = ("owner", "date", "amount", "destination", "duration", "contact",
                          "capacity", "colour", "auditor", "shipping address")
        for i, field in enumerate(missing_fields):
            label = catalog[2 * i][0]
            cases.extend((
                ("no_answer", f"What is the {field} for Phantom Fixture {i + 1} according to its release record?", True,
                 None, None, None, None),
                ("no_answer", f"Using only the release record, what is the {field} for {label}?", True,
                 None, None, None, None),
                ("no_answer", f"What {field} did we record for the unlisted Violet Sample {i + 1}?", False,
                 None, None, None, None),
            ))
        for label, code, file, version in catalog:
            cases.extend((
                ("near_document", f"Look up the exact release identifier for {label} in its document.", True,
                 code, file, version, None),
                ("memory_and_rag", f"Which puzzles do I prefer, and what is the exact release identifier for {label}?", True,
                 code, file, version, "porcelain astronomy"),
            ))
        cases.append(("historical", "Which leisure activity about the heavens do I find most enjoyable?", False,
                      None, None, None, "porcelain astronomy"))
        updated_label, old, file, _ = catalog[0]
        updated_code = "WRK-9821"
        with args.output.open("x", encoding="utf-8") as out:
            def run_case(index, item):
                cohort, question, strict, code, file, version, memory = item
                started = perf_counter()
                row = {"case": index, "cohort": cohort, "question": question, "strict": strict,
                       "expected_code": code, "expected_source": file, "expected_version": version,
                       "expected_memory": memory}
                try:
                    answer = chat(question, strict)
                    sources = answer["knowledge_sources"]
                    text = answer["content"]
                    missing = any(mark in text.casefold() for mark in (
                        "unknown", "not provided", "not specified", "not available", "not enough",
                        "does not", "no record", "no information", "未找到", "无法", "未提供", "不清楚",
                    ))
                    correct_source = file is None or any(
                        source["source_uri"] == file and source["document_version"] == version for source in sources
                    )
                    content_ok = (missing if cohort == "no_answer" else (
                        (code is None or code in text) and (memory is None or memory in text.casefold())
                    ))
                    row.update(answer=text, sources=json.dumps(sources, ensure_ascii=False),
                               source_ok=correct_source, prose_citation=(file in text if file else None),
                               result="PASS" if content_ok and correct_source else "FAIL")
                except httpx.HTTPError as exc:
                    row.update(result="ERROR", error=type(exc).__name__,
                               status=exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None)
                row["elapsed_ms"] = round((perf_counter() - started) * 1000)
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
                out.flush()
                print(f"{index} {cohort} {row['result']} {row['elapsed_ms']}ms", flush=True)

            # Test a mix of all cohorts before spending the rest of the run on a single cohort.
            priority = [cases.pop(0), cases.pop(0), cases.pop(0), cases.pop(27), cases.pop(27), cases.pop()]
            for index, item in enumerate([*priority, *cases], 1):
                run_case(index, item)
            update = api("POST", docs, {"source_uri": file, "content": (
                f"# {updated_label} revision\nThe current release identifier for {updated_label} is {updated_code}. "
                f"The prior identifier {old} is obsolete."
            )})
            run_case(72, ("historical", f"What is the current identifier for {updated_label}?", True,
                          updated_code, file, update["version"], None))


if __name__ == "__main__":
    main()
