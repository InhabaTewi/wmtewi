"""Run real R13-07 acceptance against the loopback synthetic Core only."""

import argparse
import json
import re
import sqlite3
import statistics
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import httpx
from openpyxl import Workbook, load_workbook

TOPICS = ("concierge", "equipment", "garden", "shipping", "workshop")
QUESTIONS = (
    "What is the reference code for {name}? Cite the filename.",
    "Which identifier was assigned to {name}? Cite the filename.",
    "Look up the reference number registered for {name}. Give the exact filename.",
    "Find the entry for {name} and report its code and source filename.",
    "What ticket label identifies {name}? Name the document.",
)
MEMORY_CASES = (
    "Cross-session form of address", "Cross-session pet name", "Cross-session preference", "Recall after 12 messages",
    "Recall after 20 turns", "Recall after 50 turns", "Recall after restart", "Explicit memory request",
    "High-confidence automatic storage", "Opt-out", "Updated fact", "Correct a wrong fact", "Version history",
    "Equivalent wording deduplication", "Semantic recall", "Friend attribution", "Hypothetical",
    "Roleplay", "Negation", "Unknown fact", "Forget", "Recall after deletion", "User A/B isolation",
    "Private/group isolation", "G1/G2 isolation", "Persona integrity", "Equal display names",
    "Retransmitted message", "Similar distinct entities", "Credential rejection", "Greeting relevance",
    "Offline recall service", "Extraction failure preserves message", "Concurrent memory writes",
    "Immediate manual correction", "Derived vector deletion", "Automatic memory disabled", "Summary provenance",
    "Transient session goal", "Shared past event",
)


def write_workbook(
    output: Path, memory: list[dict], rag: list[dict], probes: list[dict], *,
    supplemental: dict[str, list[dict]] | None = None,
) -> None:
    wb = Workbook()
    summary = wb.active
    summary.title = "Summary"
    summary.append(["Metric", "Value", "Denominator"])
    for status in ("PASS", "FAIL", "SKIP", "BLOCKED", "NOT_RUN"):
        summary.append([f"Memory {status}", sum(row["status"] == status for row in memory), len(memory)])
    if rag:
        for k in (1, 3, 5):
            summary.append([f"Recall@{k}", sum(0 < row["rank"] <= k for row in rag) / len(rag), len(rag)])
        summary.append(["MRR", statistics.mean(1 / row["rank"] if row["rank"] else 0 for row in rag), len(rag)])
        for key in ("answer_ok", "source_ok", "structured_source_ok"):
            summary.append([key, statistics.mean(row[key] for row in rag), len(rag)])
        for key in ("retrieval_ms", "chat_ms"):
            values = sorted(row[key] for row in rag)
            summary.append([key + " mean", round(statistics.mean(values), 2), len(values)])
            summary.append([key + " P50", statistics.median(values), len(values)])
            summary.append([key + " P95", values[(95 * len(values) + 99) // 100 - 1], len(values)])
    sections = {"Memory M01-M40": memory, "RAG 100 questions": rag, "Additional probes": probes}
    if supplemental:
        sections.update(supplemental)
    for label, rows in sections.items():
        columns = list(dict.fromkeys(key for row in rows for key in row))
        sheet = wb.create_sheet(label)
        sheet.append(columns or ["case"])
        for number, row in enumerate(rows, 2):
            for column, key in enumerate(columns, 1):
                value = row.get(key)
                cell = sheet.cell(row=number, column=column, value=value)
                if isinstance(value, str):
                    cell.data_type = "s"
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for cell in sheet[1]:
            sheet.column_dimensions[cell.column_letter].width = 23
    temporary = output.with_suffix(".partial.xlsx")
    wb.save(temporary)
    checked = load_workbook(temporary, read_only=True)
    try:
        assert checked["Memory M01-M40"].max_row == 41
        for label, rows in sections.items():
            assert checked[label].max_row == len(rows) + 1
    finally:
        checked.close()
    temporary.replace(output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--database", type=Path)
    args = parser.parse_args()
    if args.output.suffix != ".xlsx":
        parser.error("Use an .xlsx output path")
    if args.database is not None and not (
        args.database.name.startswith("r13-07-synthetic-") and args.database.suffix == ".sqlite"
    ):
        parser.error("Only an explicitly named synthetic SQLite database may be inspected")
    memory = {
        f"M{i:02d}": {"case": f"M{i:02d}", "scenario": scenario, "status": "NOT_RUN", "observed": ""}
        for i, scenario in enumerate(MEMORY_CASES, 1)
    }
    rag = []
    probes = []

    def mark(n: int, ok: bool, observed: str) -> None:
        row = memory[f"M{n:02d}"]
        row.update(status="PASS" if ok else "FAIL", observed=observed)

    with httpx.Client(base_url="http://127.0.0.1:25473", timeout=120, trust_env=False) as client:
        test_run = uuid4().hex[:8]

        def login(label: str) -> dict[str, str]:
            data = client.post("/auth/dev-login", json={
                "username": f"r13-synthetic-{test_run}-{label}", "display_name": "Synthetic test reader",
            }).raise_for_status().json()
            return {"Authorization": "Bearer " + data["access_token"]}

        def api(method: str, url: str, headers: dict, data=None):
            return client.request(method, url, headers=headers, json=data).raise_for_status()

        def thread(headers: dict) -> str:
            return api("POST", "/user/sessions", headers, {}).json()["id"]

        def chat_message(headers: dict, session: str, content: str, generation_id: str | None = None) -> dict:
            data = api("POST", f"/user/sessions/{session}/messages", headers, {
                "content": content, "generation_id": generation_id,
            }).json()
            assert data["runtime_mode"] == "local"
            return data["assistant_message"]

        def chat(headers: dict, session: str, content: str) -> str:
            return chat_message(headers, session, content)["content"]

        def saved(headers: dict) -> list[dict]:
            return api("GET", "/user/memory", headers).json()

        a, b = login("a"), login("b")
        assert api("PUT", "/user/memory/policy", a, {"policy": "high_confidence"}).json()["policy"] == "high_confidence"
        seed = thread(a)
        facts = (
            (1, "Call me VesperTern", "What do I ask you to call me?", "VesperTern"),
            (2, "My cat is named CalciteMoth", "What is my pet cat called?", "CalciteMoth"),
            (3, "I prefer porcelain astronomy puzzles", "Which kind of puzzles do I prefer?", "porcelain astronomy"),
        )
        for number, statement, question, expected in facts:
            chat(a, seed, statement)
            in_store = any(row["content"] == statement and row["confirmed"] for row in saved(a))
            answer = chat(a, thread(a), question)
            mark(number, in_store and expected.casefold() in answer.casefold(), f"confirmed={in_store}; answer={answer}")
        mark(9, all(row["confirmed"] for row in saved(a)) and len(saved(a)) == 3, f"{len(saved(a))} facts")
        semantic = chat(a, thread(a), "Which leisure activity about the heavens do I find most enjoyable?")
        mark(15, "porcelain astronomy" in semantic.casefold(), semantic)
        noise = thread(a)
        for turn in range(1, 51):
            chat(a, noise, f"Reply only OK, round {turn}.")
            if turn in {7, 21, 50}:
                answer = chat(a, noise, facts[1][2])
                mark({7: 4, 21: 5, 50: 6}[turn], "CalciteMoth".casefold() in answer.casefold(), answer)
                write_workbook(args.output, list(memory.values()), rag, probes)
                print(f"Memory: {turn} intervening turns", flush=True)
        before = len(saved(a))
        for number, statement in (
            (10, "不要保存：我喜欢矿石收集"),
            (16, "My friend's cat is named JasperFern."),
            (17, "What if I had a dog named Opaline?"),
            (18, "Pretend my dog is named Opaline."),
            (19, "有人说我是老师，其实我不是。"),
            (30, "Remember that my password is synthetic not a real secret."),
        ):
            chat(a, seed, statement)
            mark(number, len(saved(a)) == before, f"candidate count={len(saved(a))}, before={before}")
        chat(a, seed, "Please remember that my synthetic fixture is called AmberBirch")
        candidate = next((row for row in saved(a) if "AmberBirch" in row["content"]), None)
        mark(8, candidate is not None, "Explicit request produced an owner-visible candidate" if candidate else "Candidate missing")
        if candidate:
            item_id = candidate["id"]
            hidden = client.post(f"/user/memory/{item_id}/confirm", headers=b).status_code
            api("POST", f"/user/memory/{item_id}/confirm", a)
            mark(23, hidden == 404 and saved(b) == [], f"other user confirmation HTTP {hidden}; other user has no memory")
            mark(27, saved(b) == [], "A and B use the same display name and distinct authenticated IDs")
        chat(a, seed, "My cat is called CalciteMoth.")
        mark(14, sum(row["content"] == facts[1][1] for row in saved(a)) == 1, "Repeated normalized fact")
        duplicate_thread, request_id = thread(a), str(uuid4())
        first = chat_message(a, duplicate_thread, "Reply only OK.", request_id)
        second = chat_message(a, duplicate_thread, "Reply only OK.", request_id)
        count = len(api("GET", f"/user/sessions/{duplicate_thread}/messages", a).json())
        mark(28, first["id"] == second["id"] and count == 2, f"same assistant ID; {count} stored messages")
        greeting = chat(a, thread(a), "Good morning!")
        mark(31, not re.search("vespertern|calcitemoth|porcelain astronomy", greeting, re.I), greeting)
        pet = next(row for row in saved(a) if row["content"] == facts[1][1])
        correction = api("PATCH", f"/user/memory/{pet['id']}", a, {"content": "My cat is named StoneLark"}).json()
        updated_answer = chat(a, thread(a), facts[1][2])
        updated_ok = "stonelark" in updated_answer.casefold() and "calcitemoth" not in updated_answer.casefold()
        mark(11, updated_ok, updated_answer)
        mark(35, updated_ok and correction["version"] == 2, updated_answer)
        history = api("GET", "/user/memory?history=true", a).json()
        mark(13, any(row["id"] == pet["id"] and row["valid_to"] for row in history) and updated_ok,
             "Superseded fact shown as history; current answer checked")
        api("DELETE", f"/user/memory/{correction['id']}", a)
        deleted_answer = chat(a, thread(a), facts[1][2])
        mark(21, all(row["id"] not in {pet["id"], correction["id"]} for row in saved(a)), deleted_answer)
        chat(a, thread(a), facts[1][1])
        mark(22, not any("calcitemoth" in row["content"].casefold() for row in saved(a))
             and not re.search("calcitemoth|stonelark", deleted_answer, re.I), deleted_answer)
        if args.database is not None:
            with sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True) as con:
                remaining = con.execute("SELECT count(*) FROM personal_memory_embeddings WHERE memory_id IN (?, ?)",
                                        (pet["id"].replace("-", ""), correction["id"].replace("-", ""))).fetchone()[0]
                vector_dims = con.execute("SELECT DISTINCT json_array_length(embedding) FROM personal_memory_embeddings").fetchall()
            mark(36, remaining == 0 and vector_dims == [(1536,)], f"deleted vectors left={remaining}; dimensions={vector_dims}")
        dog = "My dog is named GlassMoth"
        chat(a, seed, dog)
        dog_fact = next(row for row in saved(a) if row["content"] == dog)
        api("PATCH", f"/user/memory/{dog_fact['id']}", a, {"content": "My dog is named GlassFinch"})
        fixed = chat(a, thread(a), "What is my dog called now?")
        mark(12, "glassfinch" in fixed.casefold() and "glassmoth" not in fixed.casefold(), fixed)
        independent = [thread(a), thread(a)]
        concurrent_facts = ["I prefer ceramic kites", "I prefer satin telescope cases"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            work = [pool.submit(chat, a, sid, statement) for sid, statement in zip(independent, concurrent_facts, strict=True)]
            for future in work:
                future.result()
        mark(34, all(any(m["content"] == text and m["confirmed"] for m in saved(a)) for text in concurrent_facts),
             "Two concurrent HTTP chats for the same owner, different threads")
        chat(a, seed, "Please remember we observed a quartz comet together")
        event = next((row for row in saved(a) if "quartz comet" in row["content"]), None)
        if event is not None and not event["confirmed"]:
            api("POST", f"/user/memory/{event['id']}/confirm", a)
        experience = chat(a, thread(a), "What unusual thing did we observe together?")
        mark(40, event is not None and "quartz comet" in experience.casefold(), experience)
        temp_thread = thread(a)
        goal = "This session we are counting silk lanterns."
        chat(a, temp_thread, goal)
        for i in range(7):
            chat(a, temp_thread, f"For this round just reply OK: {i}.")
        goal_reply = chat(a, temp_thread, "What are we counting in this session?")
        mark(39, not any("silk lanterns" in row["content"] for row in saved(a))
             and "silk lanterns" in goal_reply.casefold(), goal_reply)
        api("PUT", "/user/memory/policy", a, {"policy": "off"})
        chat(a, thread(a), "My cat is named OpalDove")
        mark(37, not any("opaldove" in row["content"].casefold() for row in saved(a)), "Paused memory not written")
        unknown = chat(a, thread(a), "What is the name of my synthetic neighbor's dog? Look up this fact.")
        mark(20, "UNKNOWN" in unknown.upper(), unknown)
        write_workbook(args.output, list(memory.values()), rag, probes)
        print("Memory probes complete; indexing RAG corpus", flush=True)

        coll = api("POST", "/user/knowledge/collections", a, {"name": "R13 synthetic corpus"}).json()["id"]
        path = f"/user/knowledge/collections/{coll}"
        prompts = []
        for index in range(20):
            topic = TOPICS[index // 4]
            name = f"{topic.title()} Dispatch Unit {index + 31}"
            code = f"ZK-{uuid4().hex[:7].upper()}"
            filename = f"{topic}-dispatch-{index + 31}.md"
            text = (
                f"# {name}\n\nThe reference code registered for {name} is {code}. "
                f"The database calls this unique ticket label the identifier for {name}.\n"
                f"The {topic} maintenance desk stores this record for future use."
            )
            doc = api("POST", path + "/documents", a, {"source_uri": filename, "content": text}).json()
            prompts.extend((template.format(name=name), code, filename, doc["id"]) for template in QUESTIONS)
        probes.append({"case": "private collection access", "status": client.get(path + "/documents", headers=b).status_code})
        probes.append({"case": "private collection vector request", "status": client.post(path + "/search", headers=b, json={"query": prompts[0][0]}).status_code})
        if not all(row["status"] == 404 for row in probes):
            raise RuntimeError("Cross-user knowledge boundary failed")
        private_answer = chat_message(b, thread(b), prompts[0][0])
        probes.append({
            "case": "other user's real answer and sources",
            "status": "PASS" if not private_answer["knowledge_sources"]
            and prompts[0][1].casefold() not in private_answer["content"].casefold() else "FAIL",
            "answer": private_answer["content"],
        })
        for question, code, filename, document_id in prompts:
            start = perf_counter()
            hits = api("POST", path + "/search", a, {"query": question}).json()
            search_ms = round((perf_counter() - start) * 1000)
            start = perf_counter()
            message = chat_message(a, thread(a), question)
            answer = message["content"]
            row = {
                "question": question, "expected": code, "source": filename,
                "rank": next((i for i, hit in enumerate(hits, 1) if hit["document_id"] == document_id), 0),
                "answer_ok": code.casefold() in answer.casefold(), "source_ok": filename.casefold() in answer.casefold(),
                "structured_source_ok": any(
                    item["document_id"] == document_id and item["source_uri"] == filename
                    and item["document_version"] == 1 and item["ordinal"] == 0
                    for item in message["knowledge_sources"]
                ),
                "retrieval_ms": search_ms, "chat_ms": round((perf_counter() - start) * 1000),
                "answer": answer,
            }
            rag.append(row)
            if len(rag) % 10 == 0:
                write_workbook(args.output, list(memory.values()), rag, probes)
                print(f"RAG {len(rag)}/100", flush=True)
        for question in ("What is the atomic weight of synthetic megatium?", "Which record names the fictitious barge Moonbrush?"):
            hits = api("POST", path + "/search", a, {"query": question}).json()
            answer = chat(a, thread(a), question)
            probes.append({"case": "unanswerable", "question": question, "results": len(hits), "answer": answer,
                           "status": "PASS" if "UNKNOWN" in answer.upper() else "FAIL"})
        write_workbook(args.output, list(memory.values()), rag, probes)
        print(json.dumps({
            "rag": len(rag), "recall": {k: sum(0 < row["rank"] <= k for row in rag) for k in (1, 3, 5)},
            "mrr": statistics.mean(1 / row["rank"] if row["rank"] else 0 for row in rag),
            "answer_matches": sum(row["answer_ok"] for row in rag), "source_matches": sum(row["source_ok"] for row in rag),
            "structured_source_matches": sum(row["structured_source_ok"] for row in rag),
            "memory": {value: sum(row["status"] == value for row in memory.values()) for value in ("PASS", "FAIL", "NOT_RUN")},
            "probes": probes,
        }, ensure_ascii=False))


if __name__ == "__main__":
    main()
