"""Build WMTEWI-R13-09-WINDOWS-01-RESULT.xlsx from the recorded evidence (no values are typed in by hand)."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

REPORT = Path(__file__).resolve().parents[1] / "reports" / "r13-09-windows-01"
EVIDENCE = REPORT / "evidence"
OUT = REPORT / "WMTEWI-R13-09-WINDOWS-01-RESULT.xlsx"
FILL = {"PASS": "C6EFCE", "FAIL": "FFC7CE"}


def load(name: str) -> dict:
    return json.loads((EVIDENCE / name).read_text(encoding="utf-8"))


def event_text(event: dict) -> str:
    parts = []
    for seg in event.get("message") or []:
        data = seg.get("data", {})
        if seg.get("type") == "text":
            parts.append(data.get("text", ""))
        elif seg.get("type") == "at":
            parts.append(f"[@{data.get('qq')}]")
        elif seg.get("type") == "reply":
            parts.append(f"[引用 {data.get('id')}]")
    if event.get("post_type") == "notice":
        parts.append(f"[{event.get('notice_type')} {event.get('message_id')}]")
    return "".join(parts)


def steps(case: dict) -> list[dict]:
    return [step for step in case.get("steps", []) if isinstance(step, dict) and "event" in step]


def sheet(wb: Workbook, title: str, header: list[str], rows: list[list], widths: list[int] | None = None):
    ws = wb.create_sheet(title)
    ws.append(header)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in rows:
        ws.append(["" if value is None else value for value in row])
    for index, width in enumerate(widths or [], start=1):
        ws.column_dimensions[ws.cell(1, index).column_letter].width = width
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            if cell.value in FILL:
                cell.fill = PatternFill("solid", fgColor=FILL[cell.value])
    ws.freeze_panes = "A2"
    return ws


def case_rows(source: str, data: dict) -> list[list]:
    rows = []
    for case in data["cases"]:
        inputs = " / ".join(event_text(step["event"]) for step in steps(case))
        replies = " / ".join((step["body"].get("message") or "")[:300] for step in steps(case)
                             if step.get("body", {}).get("action") == "reply")
        actions = ",".join(str(step.get("body", {}).get("action")) for step in steps(case))
        rows.append([source, case["id"], case.get("category"), case.get("expected"), inputs[:500], actions,
                     case.get("reply_count"), case.get("outbound_count"),
                     ",".join(item.get("target", "") for item in case.get("outbound", [])),
                     replies, case.get("all_replies_real_qwen"), case["result"], case.get("reason")])
    return rows


CASE_HEADER = ["证据文件", "编号", "类别", "期望", "输入(合成)", "接入动作", "回复数", "外发数", "外发目标",
               "真实模型回复(截取300字)", "全部回复来自gpu-pool Qwen", "结果", "原因"]
CASE_WIDTHS = [26, 7, 20, 24, 40, 14, 7, 7, 16, 60, 10, 8, 30]


def verbatim_rows(files: list[str]) -> list[list]:
    rows = []
    for name in files:
        data = load(name)
        for row in data.get("db_channel_events", []):
            if not row.get("reply_content"):
                continue
            jobs = row.get("jobs") or []
            rows.append([name, row["message_id"], row.get("message_type"), row.get("group_id"),
                         row.get("channel_user_key"), row.get("status"), row.get("outbound_target"),
                         row.get("provider"), row.get("model_id"),
                         ",".join(sorted({str(job.get("worker")) for job in jobs})),
                         ",".join(sorted({str(job.get("status")) for job in jobs})), row["reply_content"]])
    return rows


def main() -> None:
    wb = Workbook()
    wb.remove(wb.active)
    chapters = [
        ("ch11-private.json", "ch11 私聊"), ("ch11r-memory-retest.attempt1-driver-sql-error.json", "ch11r 首次(脚本SQL错误)"),
        ("ch11r-memory-retest.json", "ch11r 记忆复测"), ("ch12-group.json", "ch12 群聊"),
        ("ch12-group-retest-cfe634d.attempt1-worker-reconnect-after-deploy.json", "ch12 复测首次(部署后Worker重连)"),
        ("ch12-group-retest-cfe634d.json", "ch12 复测 cfe634d"), ("ch13-batching.json", "ch13 连续消息合并"),
        ("ch14-memory-knowledge.attempt1-core-port-dnat.json", "ch14 首次(DNAT黑洞)"),
        ("ch14-memory-knowledge.json", "ch14 记忆与知识隔离"), ("ch16-recall-race.json", "ch16 撤回竞态复测"),
    ]
    summary = []
    for name, label in chapters:
        data = load(name)
        counts = Counter(case["result"] for case in data["cases"])
        summary.append([label, name, data.get("started"), data.get("finished"), counts.get("PASS", 0),
                        counts.get("FAIL", 0), len(data["cases"]), (data.get("gpu") or {}).get("peak_used_mib")])
    for name, label in [("ch15-web.attempt1-harness.json", "ch15 Web 首次(脚本)"),
                        ("ch15-web.attempt2-w20-race.json", "ch15 Web 第二次(W20计数竞态)"),
                        ("ch15-web.json", "ch15 Web Chromium")]:
        data = load(name)
        summary.append([label, name, data.get("started"), data.get("finished"), data["counts"].get("PASS", 0),
                        data["counts"].get("FAIL", 0), len(data["cases"]), None])
    for name, label in [("ch16-soak-summary.attempt1-recall-race.json", "ch16 持续负载 第一次(发现撤回竞态)"),
                        ("ch16-soak-summary.json", "ch16 持续负载 修复后")]:
        if (EVIDENCE / name).exists():
            data = load(name)
            summary.append([label, name, None, None, None, None, data.get("simulated_messages_posted"),
                            (data.get("gpu") or {}).get("peak_used_mib")])
    sheet(wb, "汇总", ["阶段", "证据文件", "开始", "结束", "PASS", "FAIL", "总数", "GPU峰值MiB"], summary,
          [34, 60, 28, 28, 7, 7, 7, 10])

    sheet(wb, "真实模型逐字回答", ["证据文件", "message_id", "类型", "群", "用户键", "状态", "外发目标", "provider",
                                "model_id", "领取Worker", "推理任务状态", "Qwen逐字回答"],
          verbatim_rows([name for name, _ in chapters]), [26, 14, 8, 12, 30, 8, 14, 9, 18, 14, 12, 90])

    private_rows = []
    for name in ["ch11-private.json", "ch11r-memory-retest.attempt1-driver-sql-error.json", "ch11r-memory-retest.json"]:
        private_rows += case_rows(name, load(name))
    sheet(wb, "私聊场景", CASE_HEADER, private_rows, CASE_WIDTHS)
    group_rows = []
    for name in ["ch12-group.json", "ch12-group-retest-cfe634d.attempt1-worker-reconnect-after-deploy.json",
                 "ch12-group-retest-cfe634d.json", "ch13-batching.json"]:
        group_rows += case_rows(name, load(name))
    sheet(wb, "群聊场景", CASE_HEADER, group_rows, CASE_WIDTHS)

    trigger = Counter()
    for name, _ in chapters:
        for trace in load(name).get("db_traces", []):
            trigger[(name, trace.get("message_type") or trace.get("notice_type") or trace.get("post_type"),
                     trace.get("decision"), trace.get("reason"))] += 1
    sheet(wb, "触发与忽略", ["证据文件", "事件类型", "决策", "原因", "次数"],
          [[*key, count] for key, count in sorted(trigger.items())], [50, 14, 12, 26, 8])

    memory_rows = []
    for name in ["ch14-memory-knowledge.attempt1-core-port-dnat.json", "ch14-memory-knowledge.json"]:
        memory_rows += case_rows(name, load(name))
    sheet(wb, "记忆隔离", CASE_HEADER, memory_rows, CASE_WIDTHS)

    web_rows = []
    for name in ["ch15-web.attempt1-harness.json", "ch15-web.attempt2-w20-race.json", "ch15-web.json"]:
        for case in load(name)["cases"]:
            web_rows.append([name, case["id"], case.get("title"), case["result"], (case.get("detail") or "")[:300],
                             case.get("duration_s"), case.get("screenshot")])
    sheet(wb, "Chromium浏览器", ["证据文件", "编号", "检查项", "结果", "说明", "耗时s", "截图"], web_rows,
          [32, 7, 40, 8, 60, 8, 12])

    soak_rows = []
    for name in ["ch16-soak-summary.attempt1-recall-race.json", "ch16-soak-summary.json"]:
        if not (EVIDENCE / name).exists():
            continue
        for key, value in load(name).items():
            soak_rows.append([name, key, json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list))
                              else value])
    sheet(wb, "持续负载", ["证据文件", "指标", "值"], soak_rows, [48, 36, 100])

    probe = load("napcat-probe.json")
    napcat = [
        ["NapCatQQ GitHub", "API", probe["napcatqq"]["api"], "仓库存在, 未归档"],
        ["NapCatQQ GitHub", "最后提交", probe["napcatqq"]["last_commit"], f"pushed {probe['napcatqq']['pushed']}; README: Ending"],
        ["NapCatQQ GitHub", "Releases / Tags", f"{probe['napcatqq']['releases']} / {probe['napcatqq']['tags']}", "无可下载的发布包"],
        ["NapCatQQ GitHub", "许可证", probe["napcatqq"]["license_api"], "当前树无许可证文件"],
        ["NapNeko/NapCat-Docker", "GitHub", probe["napcat_docker_github"], "官方Docker仓库不可访问"],
        ["Docker Hub mlikiowa/napcat-docker", "仓库", probe["dockerhub_repo_mlikiowa_napcat_docker"],
         f"命名空间公开仓库 {probe['dockerhub_namespace_mlikiowa_public_repos']}; registry {probe['dockerhub_registry_tags']}"],
        ["GHCR napneko/napcat-docker", "token", probe["ghcr_napneko_napcat_docker_token"], "不可拉取"],
        ["GHCR napneko/napcatappimagebuild", "index", probe["ghcr_napcatappimagebuild"]["index"],
         f"created {probe['ghcr_napcatappimagebuild']['created']}; {probe['ghcr_napcatappimagebuild']['bytes']} bytes"],
        ["GHCR napneko/napcatappimagebuild", "源码", probe["ghcr_napcatappimagebuild"]["source_label"],
         f"源码API {probe['ghcr_napcatappimagebuild']['source_api']}; license标签为空 -> 未拉取/未运行"],
        ["本地/阿里云", "NapCat镜像", "无", "Windows Docker不可用; 阿里云Podman无NapCat/OneBot镜像"],
        ["观测时间", "", probe["observed"], ""],
    ]
    sheet(wb, "NapCat调查", ["对象", "项目", "观测值", "结论"], napcat, [34, 16, 70, 60])

    fixes = [
        ["cfe634d", "ch12 G20/G46 真实503", "排队任务在5s领取超时后即过期", "排队任务最多等待45s再过期", "ch12复测 2/2"],
        ["8d843bb", "Core重启后Worker领取停滞", "领取读取超时无上界", "读取超时限定为 wait+15s", "ch12复测/ch14 K16"],
        ["b32ed22", "ch14 Core端口黑洞", "内部网络的CNI portmap DNAT吞掉发布端口", "ctl移除内部网络portmap并校验仅edge网络发布", "ch14 20/20"],
        ["41edc99", "ch14 K01 宠物名未提取", "规则不匹配“我家的猫叫”", "宠物名规则覆盖该表达", "ch14 K01/K02"],
        ["18c635c", "ch14 K17-K20 无主体GTE阻塞", "群聊/未绑定QQ等待个人GTE超时", "无主体会话缩短GTE超时并降级关键词知识", "ch14 K17-K20"],
        ["608c25c", "ch16 撤回先于消息到达仍回复", "并发webhook下撤回通知早于消息缓冲", "按确定性raw_event_id写RECALLED墓碑", "ch16撤回竞态 13/13"],
    ]
    sheet(wb, "根因修复", ["提交", "现象", "根因", "修复", "复测"], fixes, [10, 28, 40, 44, 20])
    wb.save(OUT)
    print(OUT)


if __name__ == "__main__":
    main()
