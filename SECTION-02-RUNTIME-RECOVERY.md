# WMTEWI R13-03-WINDOWS-05 — Section 二 Windows 运行态恢复报告

日期：2026-12-30（会话时间）
范围：核实 Windows 端运行态（核心后端 / GPU Worker / 模型池 / SSH 隧道 / 本地模型进程），确认可进入 Section 三 GPU 就绪分析。

## 结论

| 项 | 结果 |
|---|---|
| 核心后端（127.0.0.1:25116） | 健康（/health 全 ok） |
| GPU Worker `r13-web-01` | ONLINE，运行 RC2 等价代码（无需重启） |
| 模型池 qwen-test / tts-test | 已注册、可用、未加载 |
| llama-server / TTS 进程 | 无残留运行 |
| SSH 隧道 | 25115（VS Code 持有）/ 25116（专用 ssh）均在 |
| Vite dev（5173） | 在（前端热更，非阻塞） |
| 需要强制的恢复动作 | 无（运行态本身健康） |

## 运行态核实明细

1. **核心后端健康** — PASS。`http://127.0.0.1:25116` 各健康检查返回 ok，FastAPI + SQLAlchemy 2.0 + Alembic + pgvector 后端正常。

2. **GPU Worker 代码等价性** — PASS，无需重启。
   `git diff --stat 8d705f6 ad5a86a -- scripts/ apps/local_model_worker/ configs/gpu-pool-5090.json configs/worker* pyproject.toml`
   仅新增 2 个脚本（`scripts/diff_v4_persona_verbatim.py`、`scripts/verify_v4_persona_yaml.py`），
   Worker 运行代码 RC1→RC2 **逐字节等价**，当前运行中的 Worker（RC1 venv）即运行 RC2 等价代码。
   云端亦上报 `r13-web-01` ONLINE。**不盲重启同 ID Worker**（会触发重复注册/锁冲突风险）。

3. **模型池** — 就绪但未加载。
   `scripts/gpu_pool.py catalog()` 读取 `configs/gpu-pool-5090.json`：qwen-test（llm）、tts-test、gte-test 已注册；当前无模型进程加载，queue_depth = 0。

4. **本地模型进程** — 无残留。无 llama-server、无 TTS 进程，端口干净。

5. **隧道** — 在。
   `127.0.0.1:25115`（PID 12000，VS Code 持有，**禁止触碰**）；`127.0.0.1:25116`（专用 ssh.exe，可控）；`127.0.0.1:8080`（PID 12000）；`127.0.0.1:5173`（Vite dev）。

## 关键风险（转入 Section 三）

- 本地唯一可用的 LLM 权重为 **Qwen3.5-9B-F16.gguf**（18,407,321,440 字节 ≈ 17.14 GiB = 17555 MiB）。
- 当前 GPU 空闲显存约 **17417 MiB**（`nvidia-smi`：32607 total / 14685 used / 17417 free）。
- F16 权重（17555 MiB）已 > 当前空闲显存（17417 MiB），且还需 KV cache + 计算缓冲 + CUDA 上下文。
  → **预算调整无法解决物理显存不足**，Section 三 需量化权重（F16→Q8_0）并建立独立测试配置。

## 禁则遵守

未关闭 dwm.exe / AweSun.exe 等系统/远程桌面进程；未触碰 VS Code 隧道；未强推 / 未合并 main / 未覆盖 Windows 工作区。
