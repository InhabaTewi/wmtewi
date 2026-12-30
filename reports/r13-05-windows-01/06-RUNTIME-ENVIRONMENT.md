# 06 — 运行环境核查（Runtime Environment）

审计时间点本机实时进程/端口/GPU 快照。

## 一、Python / 工具链

- 审计解释器：`<WORKSPACE>/wmtewi-r13-03-rc1/.venv-win/Scripts/python.exe`，**Python 3.13.14**。
- 依赖可用：openpyxl 3.1.5、httpx、pydantic、fastapi、uvicorn、sqlalchemy、alembic、transformers、torch 等（详见各 venv）。
- 注意：所有 Python 命令需 `$env:PYTHONUTF8='1'`（避免 GBK 乱码）。

## 二、监听端口（netstat 实时）

| 端口 | 进程 | 说明 | 状态 |
|---|---|---|---|
| 25116 | ssh（隧道） | **云端 RC2 Core**（Aliyun 25115 → 本地 25116，生产） | ✅ 生产运行 |
| 5173 | node | `wmtewi-r13-03-rc1` vite dev | ✅ |
| 5173 | node | `wmtewi-r13-01-sync-a67cee7` vite dev（第二实例） | ✅ |
| 5176 | node | `wmtewi-r13-03-rc2` vite dev（`--bypass-lock`） | ✅ |
| 8000/8080 | Code.exe | VS Code 内部 | — |
| 8765 | — | 桌面代理代理（预期） | ❌ 未监听 |
| 25112/18081 | — | llama-server（本地推理服务） | ❌ 已停止 |

## 三、运行中的进程（关键）

| 进程 | 目录 | 说明 |
|---|---|---|
| `gpu_chat_worker` ×2 | `wmtewi-r13-03-rc1` | GPU 对话 worker，worker-id `r13-web-01`，指向云端核心 `127.0.0.1:25116` |
| `windows_worker_heartbeat.py` ×2 | 主仓库 `wmtewi` | 心跳 |
| vite ×3 | rc1 / rc1-sync / rc2 | Web 前端 |

## 四、未运行的组件（应运行但未运行）

| 组件 | 影响 |
|---|---|
| NapCat（OneBot 适配器） | QQ 无法真实收发 |
| llama-server（25112/18081） | 本地推理服务停止（GPU worker 可能按需拉起） |
| 桌面智能体（8765） | 桌面代理不可用 |
| Windows 训练/评测 worker | 按需启动，当前空闲 |

## 五、结论

- **云端控制面 + Windows GPU worker + Web** 主链路**在运行**。
- **生产入口**是云端 RC2 Core（25116），本地 worker 是**推理执行端**。
- 桌面代理、QQ 外接、llama-server 常驻、语音实时接入**未运行**。
