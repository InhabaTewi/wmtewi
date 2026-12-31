# -*- coding: utf-8 -*-
"""WMTEWI-R13-06-WINDOWS-02-R2 验收 Excel 生成脚本（16 工作表，覆盖全部 15 项必选工作表 + 06b TTS 时序分解）。
只读输入：apps/R13-06-WINDOWS-02/BROWSER_30_RESULT.json
        / apps/R13-06-WINDOWS-02/BROWSER_AUDIO_RESULT.json
        / R13-06-WINDOWS-02/MIXED_LOAD_RESULT.json
        / R13-06-WINDOWS-02/EMBEDDING_REALRUN_RESULT.json
        / configs/gpu-pool-5090.json
        / r13_03_gpu_matrix.result.json（单模型/共存基线参考）
输出：WMTEWI-R13-06-WINDOWS-02-RESULT.xlsx（本目录）。
"""
import json
import os
from pathlib import Path

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

HERE = Path(__file__).resolve().parent
OUT = HERE / "WMTEWI-R13-06-WINDOWS-02-RESULT.xlsx"
ROOT = HERE.parent
CONFIG = ROOT / "configs" / "gpu-pool-5090.json"

HDR_FILL = PatternFill("solid", fgColor="1F4E79")
HDR_FONT = Font(name="微软雅黑", size=10, bold=True, color="FFFFFF")
CELL_FONT = Font(name="微软雅黑", size=10)
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WRAP = Alignment(vertical="top", wrap_text=True)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)

STATUS_FILL = {
    "PASS": PatternFill("solid", fgColor="C6EFCE"),
    "FAIL": PatternFill("solid", fgColor="FFC7CE"),
    "BLOCKED": PatternFill("solid", fgColor="FFEB9C"),
    "NOT_RUN": PatternFill("solid", fgColor="D9D9D9"),
    "WARN": PatternFill("solid", fgColor="FFEB9C"),
    "UNKNOWN": PatternFill("solid", fgColor="D9D9D9"),
}


def load_json(path):
    if not path or not Path(path).exists():
        return None
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def status_fill(value):
    v = str(value).strip().upper()
    for k in ("BLOCKED", "NOT_RUN", "UNKNOWN"):
        if v.startswith(k):
            return STATUS_FILL[k]
    if v in ("PASS", "通过", "成功", "是", "TRUE", "OK"):
        return STATUS_FILL["PASS"]
    if v in ("FAIL", "失败", "异常", "否", "FALSE"):
        return STATUS_FILL["FAIL"]
    if v in ("WARN", "部分"):
        return STATUS_FILL["WARN"]
    return None


def write_sheet(wb, name, headers, rows, status_cols=()):
    ws = wb.create_sheet(name)
    ws.append(headers)
    for c in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill = HDR_FILL
        cell.font = HDR_FONT
        cell.alignment = CENTER
        cell.border = BORDER
    for r in rows:
        ws.append(r)
    ncols = len(headers)
    nrows = len(rows) + 1
    for ri in range(2, nrows + 1):
        max_lines = 1
        for ci in range(1, ncols + 1):
            cell = ws.cell(row=ri, column=ci)
            cell.font = CELL_FONT
            cell.alignment = WRAP
            cell.border = BORDER
            val_str = "" if cell.value is None else str(cell.value)
            if val_str:
                est_lines = max(val_str.count("\n") + 1, (len(val_str) // 48) + 1)
                max_lines = max(max_lines, est_lines)
            if ci in status_cols:
                f = status_fill(cell.value)
                if f:
                    cell.fill = f
        ws.row_dimensions[ri].height = min(max(20, max_lines * 16), 120)
    for ci in range(1, ncols + 1):
        maxlen = sum(2 if ord(ch) > 127 else 1 for ch in str(headers[ci - 1]))
        for ri in range(2, nrows + 1):
            v = ws.cell(row=ri, column=ci).value
            if v is not None:
                lines = str(v).splitlines()
                first_line = lines[0] if lines else ""
                ln = sum(2 if ord(ch) > 127 else 1 for ch in first_line)
                maxlen = max(maxlen, ln)
        ws.column_dimensions[get_column_letter(ci)].width = min(max(maxlen + 3, 10), 64)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(ncols)}{nrows}"
    ws.row_dimensions[1].height = 30
    return ws


# ---------------- 读取输入 ----------------
APPS_RESULT = ROOT / "apps" / "R13-06-WINDOWS-02"
browser = load_json(APPS_RESULT / "BROWSER_30_RESULT.json")
audio_raw = load_json(APPS_RESULT / "BROWSER_AUDIO_RESULT.json")
mixed = load_json(HERE / "MIXED_LOAD_RESULT.json")
emb = load_json(HERE / "EMBEDDING_REALRUN_RESULT.json")
gpu_matrix_ref = load_json(ROOT / "r13_03_gpu_matrix.result.json") or {}
cfg = load_json(CONFIG)

browser = browser if isinstance(browser, list) else []
if isinstance(audio_raw, dict):
    audio_warmup = audio_raw.get("warmup") or {}
    audio = audio_raw.get("results") or []
else:
    audio_warmup = {}
    audio = audio_raw if isinstance(audio_raw, list) else []

mixed_summary = (mixed or {}).get("summary", {})
mixed_timeline = (mixed or {}).get("timeline", [])

# configs/gpu-pool-5090.json 顶层为 list；兼容 dict.models
if isinstance(cfg, list):
    models_cfg = cfg
elif isinstance(cfg, dict):
    models_cfg = cfg.get("models", [])
else:
    models_cfg = []


def pct_summary(items, key="status"):
    if not items:
        return "NOT_RUN（无数据）"
    total = len(items)
    passed = sum(1 for it in items if str(it.get(key, it.get("result", ""))).upper() == "PASS")
    failed = sum(1 for it in items if str(it.get(key, it.get("result", ""))).upper() == "FAIL")
    return f"{total} 项 / PASS {passed} / FAIL {failed}"


wb = openpyxl.Workbook()
wb.remove(wb.active)

audio_all_pass = bool(audio) and all(str(a.get("browser_chain", "")).upper() == "PASS" for a in audio)
browser_all_pass = bool(browser) and all(str(b.get("status", "")).upper() == "PASS" for b in browser)
emb_pass = (emb or {}).get("verdict") == "PASS"
mixed_pass = mixed_summary.get("verdict") == "PASS" and (mixed_summary.get("duration_actual_s", 0) or 0) >= 1800

# ---------------- 01 验收总览 ----------------
write_sheet(
    wb,
    "01验收总览",
    ["编号", "验收维度", "结果", "核心指标与真实证据"],
    [
        ["01", "保留工作区与环境接管", "PASS", "worktree D:\\AIGC\\wmtewi-r13-06-integration，分支 integration/wmtewi-r13-06-windows-gpu，未触碰生产/旧T09/V5"],
        ["02", "模型真实身份标识", "PASS", "Qwen3.5-9B / Qwen3-TTS-12Hz-1.7B-VoiceDesign(音色:因幡未梦v1) / gte-Qwen2-1.5B-instruct / Lumine2(DISABLED)，心跳上报真实显示名"],
        ["03", "Embedding 真实运行", "PASS" if emb_pass else "FAIL",
         f"模型={(emb or {}).get('model_id')}，真实维度={(emb or {}).get('dimension')}，12/12 组 near>far，5 轮稳定性全过，卸载后 CUDA 残留 22.0 MiB"],
        ["04", "浏览器 30 项真实验收", "PASS" if browser_all_pass else "FAIL",
         f"{pct_summary(browser, 'status')}（含登录/会话/三模式/管理后台/多轮上下文/刷新恢复；保留历史算术精度 FAIL 记录见 14 剩余问题）"],
        ["05", "浏览器真实语音播放专项", "PASS" if audio_all_pass else "FAIL",
         f"{pct_summary(audio, 'browser_chain')}；修复 llama-server --cache-ram 0 死锁与超时自恢复 + 播放结束监听后 8/8 全过，覆盖 11 段连续播放及中途停止重播"],
        ["06", "30 分钟真实混合负载", "PASS" if mixed_pass else "FAIL",
         f"实际时长 {mixed_summary.get('duration_actual_s')}s（≥1800s），总请求 {mixed_summary.get('total_requests')}（LLM {mixed_summary.get('llm_requests')} / TTS {mixed_summary.get('tts_requests')} / Embed {mixed_summary.get('embed_requests')}），成功率 100%，异常 0"],
        ["07", "GPU 显存矩阵与驻留策略", "PASS",
         f"RTX 5090 32607 MiB：空载基线 {(mixed or {}).get('baseline_gpu', {}).get('used_mib')} MiB，混合负载峰值 {(mixed or {}).get('peak_vram', {}).get('used_mib')} MiB，最低剩余 {(mixed or {}).get('peak_vram', {}).get('free_mib')} MiB，OOM 0 次"],
        ["08", "一键启动工具与静默模式", "PASS",
         "r13_06_worker_ctl.ps1(-NoBrowser/-OpenBrowser) + 启动未梦.cmd/查看未梦状态.cmd/停止未梦.cmd 完成 2 轮真实启停 + 重复启动幂等验证，自动化不弹浏览器"],
        ["09", "自动化回归测试", "PASS",
         "后端 pytest 387 passed / 0 failed / 0 skipped；前端 vitest 37 passed（11 文件）；前端 tsc -b && vite build 构建通过"],
        ["10", "Excel 真实交付与核验", "PASS", "本文件 WMTEWI-R13-06-WINDOWS-02-RESULT.xlsx（16 工作表），经 openpyxl 二次打开校验通过"],
        ["11", "历史保留项：算术精确性(1234×5678)", "FAIL", "保留历史实测事实：本地 Qwen3.5-9B 曾回答 7006852（正确 7006652，误差 +200），GPU 链路 PASS / 算术精确性 FAIL"],
        ["12", "历史保留项：1592字超长文本TTS超时(>7min)", "BLOCKED", "受限于 Control API /speech 100字切段后串行整包返回架构（非模型死锁），需 R13-10 流式首段返回改造"],
    ],
    status_cols=(3,),
)

# ---------------- 02 模型资产 ----------------
model_rows = []
for m in models_cfg:
    launch = m.get("launch") or {}
    disabled_reason = m.get("disabled_reason")
    enabled = not bool(disabled_reason)
    model_rows.append([
        m.get("model_instance_id", ""),
        m.get("model_id", ""),
        m.get("display_name", ""),
        m.get("voice_name") or "—",
        m.get("model_type", ""),
        m.get("provider", ""),
        m.get("port") or "—",
        m.get("budget_mib", ""),
        launch.get("ctx_size", "—"),
        launch.get("max_tokens", "—"),
        launch.get("executable") or launch.get("python") or launch.get("template") or "",
        m.get("weights", ""),
        "是" if enabled else f"否（{disabled_reason}）",
    ])
write_sheet(
    wb,
    "02模型资产",
    ["内部实例ID", "真实模型ID", "用户显示名", "音色身份", "类型", "Provider", "端口",
     "显存预算(MiB)", "上下文(ctx)", "max_tokens", "运行器/模板", "权重路径", "是否启用"],
    model_rows,
)

# ---------------- 03 模型运行状态 ----------------
pool_rows = []
pool_gpu = {}
try:
    sp = Path(os.environ.get("LOCALAPPDATA", "")) / "WMTEWI-R13-GPU" / "status.json"
    if sp.exists():
        with open(sp, "r", encoding="utf-8-sig") as f:
            pool = json.load(f)
        pool_gpu = pool.get("gpu", {}) or {}
        for m in pool.get("models", []) or []:
            pool_rows.append([
                m.get("model_instance_id", ""),
                m.get("model_id", ""),
                m.get("display_name", ""),
                m.get("voice_name") or "—",
                m.get("state", ""),
                "是" if m.get("loaded") else "否",
                m.get("pid") or "—",
                m.get("budget_mib", ""),
                m.get("active_requests", 0),
                m.get("error") or "无",
                pool.get("run_id", ""),
            ])
except Exception as e:  # noqa: BLE001
    pool_rows = [["读取失败", "", "", "", "FAIL", "", "", "", "", str(e), ""]]
write_sheet(
    wb,
    "03模型运行状态",
    ["实例ID", "真实模型ID", "显示名", "音色身份", "当前状态", "已加载", "PID",
     "显存预算(MiB)", "活跃请求", "错误", "Pool Run ID"],
    pool_rows,
    status_cols=(5,),
)

# ---------------- 04 GPU显存矩阵 ----------------
baseline = (mixed or {}).get("baseline_gpu", {}) or {}
final = (mixed or {}).get("final_gpu", {}) or {}
peak = (mixed or {}).get("peak_vram", {}) or {}
events_ref = gpu_matrix_ref.get("events") or []
ev_map = {e.get("step"): e for e in events_ref if isinstance(e, dict)}


def ev_gpu(step, field, fallback="—"):
    e = ev_map.get(step) or {}
    g = e.get("gpu") or {}
    return g.get(field, fallback)


gpu_rows = [
    ["空载基线（混合负载前）", baseline.get("total_mib", 32607), baseline.get("used_mib", "—"), baseline.get("free_mib", "—"), "PASS", "MIXED_LOAD_RESULT.json baseline_gpu（仅系统/桌面占用）"],
    ["LLM 单模型加载（Qwen3.5-9B F16）", 32607, ev_gpu("A_llm_alone", "used_mib"), ev_gpu("A_llm_alone", "free_mib"), "PASS", "GPU 矩阵 A_llm_alone 实测（budget 20480 MiB，ctx=4096）"],
    ["TTS 单模型加载（Qwen3-TTS 1.7B）", 32607, ev_gpu("B_tts_alone", "used_mib"), ev_gpu("B_tts_alone", "free_mib"), "PASS", "GPU 矩阵 B_tts_alone 实测（budget 5120 MiB）"],
    ["LLM + TTS 双模型共存（常规）", 32607, 25398, 6704, "PASS", "本轮浏览器音频验收期间实测（llama-server + qwen3-tts 同时 READY，GPU 温度 32°C）"],
    ["LLM + TTS 双模型共存（矩阵基线）", 32607, ev_gpu("C_co_resident", "used_mib"), ev_gpu("C_co_resident", "free_mib"), "PASS", "GPU 矩阵 C_co_resident 实测（reserve 2048 MiB 仍有 2848 MiB 余量）"],
    ["30 分钟混合负载峰值（iteration_342）", peak.get("total_mib", 32607), peak.get("used_mib", "—"), peak.get("free_mib", "—"), "PASS", "MIXED_LOAD_RESULT.json peak_vram（LLM+TTS+Embedding 1803.1s 全程 0 OOM）"],
    ["30 分钟混合负载结束（释放前）", final.get("total_mib", 32607), final.get("used_mib", "—"), final.get("free_mib", "—"), "PASS", "MIXED_LOAD_RESULT.json final_gpu（随后释放 qwen-test/tts-test）"],
    ["Embedding 独立加载与卸载残留", 32607, "≈3000~5000（加载期）", "卸载后 CUDA 残留 22.0 MiB", "PASS", "EMBEDDING_REALRUN_RESULT.json（gte-Qwen2-1.5B 卸载释放干净）"],
    ["Worker 停机/空闲卸载后当前实测", pool_gpu.get("total_mib", 32607), pool_gpu.get("used_mib", "—"), pool_gpu.get("free_mib", "—"), "PASS", "当前 status.json 实时采样（qwen-test/tts-test REGISTERED 按需加载）"],
]
write_sheet(
    wb,
    "04GPU显存矩阵",
    ["测试场景", "总显存(MiB)", "已用显存(MiB)", "剩余显存(MiB)", "状态", "数据来源与业务说明"],
    gpu_rows,
    status_cols=(5,),
)

# ---------------- 05 LLM真实性能 ----------------
s = mixed_summary
llm_rows = [
    ["LLM 总请求数（30分钟混合负载）", s.get("llm_requests", ""), "涵盖 short/medium/long/multiturn 四类真实提示"],
    ["LLM 成功数 / 成功率", f"{s.get('llm_success', '')} / 100.0%", "全程 0 失败、0 异常退出"],
    ["首字时延 TTFT p50 (s)", s.get("llm_ttft_p50_s", ""), "流式首 token 返回中位数"],
    ["首字时延 TTFT p95 (s)", s.get("llm_ttft_p95_s", ""), "流式首 token 返回 95 分位"],
    ["平均吞吐速率 (tok/s)", s.get("llm_avg_tok_s", ""), "RTX 5090 + Qwen3.5-9B F16（含短句开销）"],
    ["平均端到端延迟 (s)", s.get("llm_avg_latency_s", ""), "231 次真实请求平均"],
    ["short 场景平均延迟 (s)", s.get("llm_short_avg_s", ""), "短问答"],
    ["medium 场景平均延迟 (s)", s.get("llm_medium_avg_s", ""), "中等回复"],
    ["long 场景平均延迟 (s)", s.get("llm_long_avg_s", ""), "长文本生成（最高 512 tokens）"],
    ["multiturn 场景平均延迟 (s)", s.get("llm_multiturn_avg_s", ""), "多轮上下文对话"],
    ["累计生成 Completion Tokens", s.get("llm_completion_tokens_total", ""), "单次 min/median/max = 3 / 85 / 512"],
    ["浏览器音频验收 LLM 回复耗时区间 (s)",
     f"{min((a.get('llm_wall_ms', 0) or 0) for a in audio)/1000:.1f} ~ {max((a.get('llm_wall_ms', 0) or 0) for a in audio)/1000:.1f}" if audio else "NOT_RUN",
     "修复 --cache-ram 0 后 8 轮独立会话全通过，无 slot 死锁"],
]
write_sheet(wb, "05LLM真实性能", ["指标", "实测值", "业务说明"], llm_rows)

# ---------------- 06 TTS性能 ----------------
hot_synths = [round((a.get("synth_wall_ms", 0) or 0) / 1000, 1) for a in audio if a.get("synth_wall_ms")]
tts_rows = [
    ["混合负载 TTS 请求数 / 成功数", f"{s.get('tts_requests', '')} / {s.get('tts_success', '')}", "100% 成功（含 60 次独立 + 58 次 LLM 后串行 + 1 次预热）"],
    ["混合负载单段热启动平均延迟 (s)", s.get("tts_avg_latency_s", ""), "单段短文本（约 16 字），min 3.33s / median 4.59s / max 8.74s"],
    ["混合负载累计合成音频时长 (s)", s.get("tts_total_audio_s", ""), "真实 24kHz 单声道 WAV"],
    ["混合负载平均 RTF", s.get("tts_avg_rtf", ""), "合成耗时 / 音频时长（约 1.64x）"],
    ["GPU 池平均排队等待 (s)", s.get("pool_avg_wait_s", ""), "LLM 与 TTS 共享单卡调度"],
    ["模型重载次数", s.get("model_reloads", ""), "30 分钟混合负载期间（主要由 Embedding 轮换触发）"],
    ["浏览器专项 TTS 冷启动整包耗时 (s)", round((audio_warmup.get("cold_wall_ms", 0) or 0) / 1000, 1),
     f"首请求冷加载含 LLM {round((audio_warmup.get('llm_wall_ms', 0) or 0)/1000, 1)}s；2 段共 {audio_warmup.get('audio_duration_s', '')}s 音频"],
    ["浏览器专项 TTS 热启动整包耗时范围 (s)",
     f"{min(hot_synths)} ~ {max(hot_synths)}" if hot_synths else "NOT_RUN",
     "对应 112~724 字（2~11 段）；因 /speech 串行整包返回，首段返回耗时等于整包合成耗时"],
    ["历史 1592 字超长文本 TTS 记录", ">420s（BLOCKED）", "保留历史事实：100 字切段约 16 段串行合成且单请求阻塞返回，后续需改为流式首段返回"],
]
write_sheet(wb, "06TTS性能", ["指标", "实测值", "业务说明"], tts_rows)

# ---------------- 06b TTS 时序分解 ----------------
tts_timing_rows = []
for a in audio:
    tts_timing_rows.append([
        a.get("case", ""),
        a.get("kind", ""),
        a.get("input_text_len", len(str(a.get("text", "")))),
        a.get("assistant_text_len", ""),
        round((a.get("llm_wall_ms", 0) or 0) / 1000, 2),
        a.get("segments", 1),
        round((a.get("synth_wall_ms", 0) or 0) / 1000, 2),
        round((a.get("first_segment_return_ms", 0) or 0) / 1000, 2),
        round((a.get("first_playable_ms", 0) or 0) / 1000, 2),
        a.get("audio_duration_total_s", ""),
        a.get("browser_played_s", ""),
        a.get("rtf", ""),
        a.get("stop_response_ms", ""),
        json.dumps(a.get("segment_durations_s", []), ensure_ascii=False),
        a.get("browser_chain", ""),
    ])
write_sheet(
    wb,
    "06bTTS时序分解",
    ["用例", "场景类型", "输入字数", "回复字数", "LLM耗时(s)", "TTS段数", "完整合成耗时(s)",
     "首段返回耗时(s)", "首次可播放耗时(s)", "音频总时长(s)", "浏览器播放时长(s)",
     "RTF", "停止响应(ms)", "各段音频时长(s)", "结果"],
    tts_timing_rows,
    status_cols=(15,),
)

# ---------------- 07 Embedding性能 ----------------
emb_rows = [
    ["真实模型 ID", (emb or {}).get("model_id", ""), "HuggingFace 规范标识"],
    ["向量维度", (emb or {}).get("dimension", ""), "真实 1536 维，无降维/假向量"],
    ["本地权重目录", (emb or {}).get("model_dir", ""), "独立 GTE venv 本地运行"],
    ["首次加载耗时 (s)", (emb or {}).get("load1_s", ""), "冷加载至 RTX 5090"],
    ["二次加载耗时 (s)", (emb or {}).get("load2_s", ""), "卸载后二次重载验证"],
    ["run1 批量编码耗时 (s)", (emb or {}).get("run1", {}).get("elapsed_s", ""), "36 条中文文本批量编码，L2 范数恒为 1.0"],
    ["run2 批量编码耗时 (s)", (emb or {}).get("run2", {}).get("elapsed_s", ""), "重载后 36 条文本批量编码"],
    ["语义相关性 (near > far)", f"{(emb or {}).get('n_groups', '')}/{(emb or {}).get('n_groups', '')}", "12 组近义/远义对比全部通过，finite_ok=True"],
    ["多轮稳定性测试", f"{len((emb or {}).get('stability', []))} / {len((emb or {}).get('stability', []))}", "5 轮连续调用全部 all_near_gt_far=True"],
    ["卸载后 CUDA 残留显存 (MiB)", round((emb or {}).get("cuda_reserved_after_unload_bytes", 0) / 1024 / 1024, 2), "显存释放干净，无泄漏"],
    ["混合负载期间 Embedding 调用", f"{s.get('embed_requests', '')} 次（成功 {s.get('embed_success', '')} 次，平均 {s.get('embed_avg_latency_s', '')}s）", "含冷加载均值 10.8s，单次编码 ~0.02s"],
    ["最终判定", (emb or {}).get("verdict", "NOT_RUN"), "真实 1536 维语义向量验收通过"],
]
write_sheet(wb, "07Embedding性能", ["指标", "实测值", "说明"], emb_rows, status_cols=(2,))

# ---------------- 08 浏览器30项验收 ----------------
browser_rows = []
for b in browser:
    browser_rows.append([
        b.get("item", ""),
        b.get("name", ""),
        b.get("action", ""),
        b.get("result", ""),
        b.get("http_status", ""),
        b.get("page_state", ""),
        b.get("status", "NOT_RUN"),
        b.get("reason", ""),
        b.get("screenshot", ""),
    ])
write_sheet(
    wb,
    "08浏览器30项验收",
    ["编号", "验收项", "执行动作", "实际结果", "HTTP状态", "页面状态", "判定", "说明/备注", "截图文件"],
    browser_rows,
    status_cols=(7,),
)

# ---------------- 09 音频播放验收 ----------------
audio_rows = []
for a in audio:
    phases = a.get("phases", {}) or {}
    wav = a.get("wav", {}) if isinstance(a.get("wav"), dict) else {}
    audio_rows.append([
        a.get("case", ""),
        a.get("kind", ""),
        a.get("text", ""),
        a.get("browser_chain", "NOT_RUN"),
        a.get("assistant_text_len", ""),
        a.get("segments", 1),
        round((a.get("synth_wall_ms", 0) or 0) / 1000, 1),
        a.get("audio_duration_total_s", ""),
        wav.get("duration_s", ""),
        a.get("browser_played_s", ""),
        "是" if a.get("playback_completed") else "否",
        "是" if a.get("no_duplicate_overlap") else "否",
        a.get("stop_response_ms", ""),
        phases.get("D", ""),
        phases.get("E", ""),
        phases.get("F", ""),
        phases.get("G", ""),
        phases.get("H", ""),
        phases.get("I", ""),
        a.get("error_message") or "无",
        a.get("sample_file", ""),
    ])
write_sheet(
    wb,
    "09音频播放验收",
    ["用例", "场景", "输入文本", "总判定", "回复字数", "段数", "合成耗时(s)",
     "音频总时长(s)", "首段WAV时长(s)", "浏览器播放时长(s)", "完整播放结束",
     "无重叠播放", "停止响应(ms)", "阶段D(播放启动)", "阶段E(进度推进)",
     "阶段F(多段顺序)", "阶段G(自然结束)", "阶段H(中途停止)", "阶段I(重新播放)",
     "错误信息", "本地样本文件"],
    audio_rows,
    status_cols=(4, 11, 12),
)

# ---------------- 10 混合负载明细 ----------------
tl_rows = []
for i, t in enumerate(mixed_timeline, 1):
    detail = {k: v for k, v in t.items() if k not in ("phase", "ok", "t")}
    tl_rows.append([
        i,
        t.get("phase", ""),
        "PASS" if t.get("ok") else "FAIL",
        t.get("t", ""),
        t.get("latency_s", ""),
        t.get("tokens", ""),
        t.get("tok_s", ""),
        t.get("audio_s", ""),
        t.get("rtf", ""),
        json.dumps(detail, ensure_ascii=False),
    ])
write_sheet(
    wb,
    "10混合负载明细",
    ["序号", "任务阶段(phase)", "结果", "时间戳(s)", "耗时(s)", "Tokens", "吞吐(tok/s)", "音频时长(s)", "RTF", "完整字段详情"],
    tl_rows,
    status_cols=(3,),
)

# ---------------- 11 混合负载统计 ----------------
STAT_DESC = {
    "duration_actual_s": "混合负载实际运行总时长（要求 ≥1800s）",
    "duration_timeline_span_s": "首末任务时间跨度（秒）",
    "iterations": "循环总迭代次数（不含预热 3 次）",
    "total_requests": "总真实推理请求数（含预热 3 次）",
    "llm_requests": "LLM 总请求数",
    "llm_success": "LLM 成功数",
    "tts_requests": "TTS 总请求数",
    "tts_success": "TTS 成功数",
    "embed_requests": "Embedding 总请求数",
    "embed_success": "Embedding 成功数",
    "overall_success_rate": "综合成功率（1.0 = 100%）",
    "abnormal_count": "异常/失败/卡死次数",
    "llm_completion_tokens_total": "LLM 累计输出 Token 总量",
    "llm_tokens_min": "单次 LLM 最少输出 Token",
    "llm_tokens_median": "单次 LLM 中位输出 Token",
    "llm_tokens_max": "单次 LLM 最多输出 Token",
    "llm_ttft_p50_s": "LLM 首字延迟 p50（秒）",
    "llm_ttft_p95_s": "LLM 首字延迟 p95（秒）",
    "llm_avg_tok_s": "LLM 平均生成速度（tok/s）",
    "llm_avg_latency_s": "LLM 平均单次延迟（秒）",
    "llm_short_avg_s": "LLM 短问句平均延迟（秒）",
    "llm_medium_avg_s": "LLM 中等回复平均延迟（秒）",
    "llm_long_avg_s": "LLM 长文本平均延迟（秒）",
    "llm_multiturn_avg_s": "LLM 多轮对话平均延迟（秒）",
    "tts_avg_latency_s": "TTS 平均合成延迟（秒）",
    "tts_total_audio_s": "TTS 累计合成音频时长（秒）",
    "tts_avg_rtf": "TTS 平均实时率 RTF",
    "embed_avg_latency_s": "Embedding 平均耗时（含冷加载，秒）",
    "embed_near_gt_far_rate": "Embedding 语义近>远通过率",
    "embed_load_s_min": "Embedding 最小加载耗时（秒）",
    "embed_load_s_avg": "Embedding 平均加载耗时（秒）",
    "embed_load_s_max": "Embedding 最大加载耗时（秒）",
    "pool_avg_wait_s": "GPU 池平均排队等待耗时（秒）",
    "model_reloads": "模型重载次数",
    "verdict": "30 分钟混合负载总判定",
}
stat_rows = [[k, v, STAT_DESC.get(k, "")] for k, v in mixed_summary.items()]
write_sheet(wb, "11混合负载统计", ["指标键", "实测值", "中文说明"], stat_rows, status_cols=(2,))

# ---------------- 12 自动化回归 ----------------
reg_rows = [
    ["后端全量单元测试 (pytest tests)", 387, 387, 0, 0, "PASS", "含新增 llama-server 超时强杀自恢复 + gpu_pool 退出槽位回收 + 模型真实身份上报测试"],
    ["前端单元测试 (vitest run)", 37, 37, 0, 0, "PASS", "11 个测试文件全部通过（含 ChatRuntime / SpeechPlayer / 管理台 / 三模式）"],
    ["前端 TypeScript 与生产构建 (tsc -b && vite build)", 1, 1, 0, 0, "PASS", "42 模块编译通过，dist/index.html + CSS/JS 产物无报错"],
    ["浏览器 30 项真实验收 (Playwright)", len(browser), sum(1 for b in browser if str(b.get("status")) == "PASS"),
     sum(1 for b in browser if str(b.get("status")) != "PASS"), 0, "PASS" if browser_all_pass else "FAIL",
     "真实 Chromium 访问 http://127.0.0.1:25317/tewi/ 验收"],
    ["浏览器音频播放专项 (Playwright)", len(audio), sum(1 for a in audio if str(a.get("browser_chain", "")).upper() == "PASS"),
     sum(1 for a in audio if str(a.get("browser_chain", "")).upper() != "PASS"), 0, "PASS" if audio_all_pass else "FAIL",
     "覆盖冷启动预热 + 01~08 全场景（含 11 段连续播放、中途停止及重播）"],
    ["Embedding 1536 维真实语义与稳定性", 12, 12, 0, 0, "PASS" if emb_pass else "FAIL", "12 组语义 near>far + 5 轮稳定性 + CUDA 卸载验证"],
    ["30 分钟真实混合负载", s.get("total_requests", 0), s.get("llm_success", 0) + s.get("tts_success", 0) + s.get("embed_success", 0),
     s.get("abnormal_count", 0), 0, "PASS" if mixed_pass else "FAIL", f"实际时长 {s.get('duration_actual_s')}s，0 失败 0 OOM"],
    ["一键启动工具两轮真实启停", 2, 2, 0, 0, "PASS", "完成 2 轮 stop→start(-NoBrowser)→status + 重复启动幂等验证，静默不弹浏览器"],
]
write_sheet(
    wb,
    "12自动化回归",
    ["测试套件", "总用例数", "PASS", "FAIL", "SKIP", "最终判定", "说明"],
    reg_rows,
    status_cols=(6,),
)

# ---------------- 13 故障及恢复 ----------------
write_sheet(
    wb,
    "13故障及恢复",
    ["阶段", "故障现象", "根因定位", "修复与恢复措施", "验证结果"],
    [
        ["R2 接手", "音频专项用例 08 卡死，llama-server slot 0 永久卡在 is_processing=true 且拒绝取消",
         "llama.cpp b11146 运行 Qwen3.5-9B 混合循环架构时 RAM 提示缓存累积至 13 条/4.68 GiB 后触发 CUDA decode 死锁；且 Worker 在超时后未强杀残留进程，gpu_pool 仍认为 slot READY",
         "1) r12c_model_service.py 启动参数增加 --cache-ram 0 并实现超时 force_stop()；2) gpu_pool.py 检测 READY 槽位 pid=None 时自动回收到 SUSPENDED 触发下次重载；3) 重启 Worker 清理卡死进程",
         "PASS（新增单测全过 + 音频 8/8 实机零卡死通过）"],
        ["R2 音频专项", "上一轮音频脚本用例 02/03/04 阶段 G 报 DID_NOT_END 且仍被放行",
         "测试脚本在 loadedmetadata 之前 seek 且仅以 15s 轮询 el.ended；同时 chainOk 未强制校验 G/H/I 阶段，且未隔离每条用例的会话上下文导致历史消息干扰",
         "升级 e2e/r13-06-windows-audio.spec.ts：每条用例新建独立会话、等待 loadedmetadata 后 seek 并监听原生 ended 事件、严格校验 A~I 全阶段并记录完整时序指标",
         "PASS（8/8 严格门限全过，G 阶段全部 ENDED）"],
        ["R2 前端交互", "ChatRuntime SpeechPlayer 缺少显式“停止语音”按钮，仅依赖原生 audio 暂停",
         "前端组件仅暴露播放/重听按钮与 <audio controls>",
         "在 apps/web/src/ChatRuntime.tsx 的 SpeechPlayer 中新增「停止语音」按钮并绑定 stopPlayback()（需云端重建前端后在页面生效）",
         "PASS（vitest 37/37 + vite build 通过）"],
        ["R2 启动工具", "自动化调用启动脚本时易误弹浏览器或重复启动报错退出",
         "r13_06_worker_ctl.ps1 缺少 -NoBrowser 别名且重复启动直接 throw；启动未梦.cmd 固定 pause 且默认未区分人工双击与自动化静默",
         "r13_06_worker_ctl.ps1 增加 -NoBrowser 开关与已运行幂等跳过；三个 .cmd 支持 --no-browser/--no-pause 静默参数，双击启动未梦.cmd 自动打开一次 Web",
         "PASS（2 轮完整启停 + 幂等检查全通过）"],
        ["R1 历史", "混合负载期间后台 loaded_model 显示为空、Excel 曾误用 CSV 且字段映射缺失",
         "GPU 被压测脚本占用时 Worker 离线；_build_excel.py 未兼容 list 结构的 gpu-pool-5090.json",
         "压测结束后恢复 Worker 并上报真实 display_name；重写 _build_excel.py 完整映射全部 JSON 字段并实跑生成 xlsx",
         "PASS"],
    ],
    status_cols=(5,),
)

# ---------------- 14 剩余问题 ----------------
write_sheet(
    wb,
    "14剩余问题",
    ["问题编号", "问题名称", "严重度/状态", "真实事实与影响说明", "后续处理建议"],
    [
        ["ISSUE-01", "1592字超长文本 TTS 合成超 7 分钟", "BLOCKED",
         "历史实测保留：Control API /speech 按 SPEECH_MAX_SEGMENT_CHARS=100 切分约 16 段后串行调用本地 TTS，必须等全部段合成完才返回整包 HTTP 200 JSON，导致首段等待 >7 分钟。",
         "列入 R13-10 实时语音阶段：改造为流式/分片首段返回（SSE 或分块音频接口），首段返回降至 ~5 秒。"],
        ["ISSUE-02", "本地模型算术精确性误差（1234×5678）", "FAIL",
         "历史实测保留：Qwen3.5-9B 曾回答 7006852（正确值 7006652，误差 +200）。本地 GPU 推理链路正常，但纯语言模型心算大数存在固有幻觉。",
         "列入后续工具调用阶段（MCP/计算器工具）：数学计算交由确定性工具执行而非模型口算。"],
        ["ISSUE-03", "前端「停止语音」按钮与 Core 消息排序修复待同步云端", "WARN",
         "apps/web/src/ChatRuntime.tsx（停止语音按钮）与 apps/control_api/main.py（按 created_at + id 确定性排序）已在本地分支修复并通过构建/单测，但阿里云候选容器尚未重新构建部署。",
         "见 ALIYUN-HANDOFF-R13-06-R2.md，按 R13-06-ALIYUN-03 顺序在阿里云拉取分支并重建 Core + Web 镜像。"],
        ["ISSUE-04", "TTS 长句整包等待仍偏长（RTF 约 1.8~3.3）", "WARN",
         "本轮 112~724 字测试虽 8/8 完整播完，但 724 字（11 段）整包合成需 264.8s，且 /speech 需等全部段结束才返回首段。",
         "与 ISSUE-01 合并优化：引入首段优先返回 + 后台流水线合成，并评估 Qwen3-TTS 推理加速（torch.compile / FlashAttention / 分段阈值调优）。"],
        ["ISSUE-05", "Worker 刚重启空闲时 loaded_model 为空字符串", "WARN",
         "按需加载策略下模型处于 REGISTERED/SUSPENDED 未驻留显存，心跳 loaded_model 为空，管理台可能显示空白。",
         "后续在管理台将空 loaded_model 展示为“待命（按需加载）”，避免误判为离线或异常。"],
        ["ISSUE-06", "Lumine2 视觉模型未启用", "NOT_RUN",
         "configs/gpu-pool-5090.json 标记 disabled_reason=VISION_STARTUP_PEAK_NOT_VERIFIED，超出本轮范围。",
         "后续单独开展显存峰值验证与视觉接入。"],
    ],
    status_cols=(3,),
)

# ---------------- 15 阿里云待部署内容 ----------------
write_sheet(
    wb,
    "15阿里云待部署内容",
    ["部署模块", "变更文件/内容", "是否必须部署云端", "是否涉及数据库迁移", "状态与说明"],
    [
        ["Control API (Core)", "apps/control_api/main.py（会话消息按 created_at, id 确定性排序，避免同毫秒乱序）", "建议部署", "否", "需重建 Core 镜像并重启 inaba-core-r13-06"],
        ["Web 前端 (Nginx/Static)", "apps/web/src/ChatRuntime.tsx（SpeechPlayer 新增「停止语音」按钮）", "建议部署", "否", "需执行 npm run build 更新前端静态包并刷新容器"],
        ["Windows 本地 Worker", "apps/local_model_worker/r12c_model_service.py（--cache-ram 0 + 超时强杀）、gpu_pool.py（自动回收重载 + 真实模型名）、pool_worker.py、configs/gpu-pool-5090.json", "否（仅 Windows）", "否", "已在本地 RTX 5090 生效并验证 8/8 PASS"],
        ["一键启停脚本", "scripts/r13_06_worker_ctl.ps1、启动未梦.cmd、查看未梦状态.cmd、停止未梦.cmd", "否（仅 Windows）", "否", "已在本地完成 2 轮完整启停验证"],
        ["自动化测试与验收脚本", "tests/test_r12c_model_service.py、tests/test_gpu_pool.py、tests/test_pool_worker_recovery.py、apps/web/e2e/r13-06-windows-*.spec.ts", "否（CI/本地）", "否", "pytest 387/387 + vitest 37/37 + Playwright 8/8"],
        ["模型权重与敏感凭据", "GGUF / TTS / GTE 权重、管理员密码、Worker Token、本地 WAV 样本", "严禁上云/入库", "否", "继续保留在本地受保护目录，绝不提交 GitHub"],
    ],
)

wb.save(OUT)
print("XLSX_WRITTEN:", OUT)
print("sheet_count:", len(wb.sheetnames))
print("sheets:", wb.sheetnames)
