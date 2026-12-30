# WMTEWI R13-03-WINDOWS-04 · 八 · GPU资源与真实性能核查报告

> 范围：Windows 本地推理端（RC1 worktree `fix/wmtewi-r13-03-precise-cancellation`）。
> 目标：定位上一轮 GPU 矩阵异常（初始 8613 MiB、串行等待 32.675 秒）的根因并形成证据，
> **不修改代码**（GPU 调度大规模优化留待独立任务）。
> 时间：2026-12-30。卡片：NVIDIA GeForce RTX 5090（32607 MiB，驱动 581.29，CUDA 13.0）。

---

## 1. 初始显存占用 8613 MiB / 本轮 9374 MiB 的构成

`nvidia-smi` 在无项目模型驻留时的占用全部来自 **Windows 桌面合成与图形进程**（WDDM 模型，
`nvidia-smi` 对非 CUDA 进程显示 `N/A` 内存归属，但会累计进 `used`）：

| 进程类别 | 代表进程 | 说明 |
|---|---|---|
| 桌面合成器 | `dwm.exe`（PID 2840） | 窗口合成，常驻 |
| 远程桌面 | `AweSun.exe`（PID 4228） | 远程控制图形重定向 |
| 浏览器/应用图形 | `chrome.exe`、`Code.exe`、`WPS`、`msedge.exe` | 硬件加速渲染 |
| Shell/输入法 | `ShellHost`、`SearchHost`、`TextInputHost`、`explorer` | 系统 UI |
| 其他 | `NVIDIA Overlay`、`WindowsTerminal` | 图形/覆盖层 |

**结论**：初始 8613 MiB（本轮 9374 MiB，差值为浏览器/终端活动波动）**全部是桌面图形进程**，
**没有任何项目模型服务驻留**。worker 当前 idle，模型均为懒加载（见 §3），故基线不包含
LLM/TTS/Embedding 显存。

---

## 2. 历史项目模型服务残留

- **无 LLM/TTS 模型进程残留**：`nvidia-smi --query-compute-apps` 与进程枚举均无
  `llama-server.exe`、TTS 引擎、`GteProvider` 等模型服务进程存活。
- **存在 1 个旧心跳 worker 残留**：`D:\AIGC\wmtewi\.venv\Scripts\python.exe`
  `scripts\windows_worker_heartbeat.py`（父 PID 53504 + 子 PID 50552，WS 51 MB，2 线程）。
  该进程来自 **Task 1 的原始 worktree 旧 venv**，仅做心跳上报，不加载模型、不占 GPU 显存，
  属 Task 1 遗留进程。本轮按指令仅记录、不终止。

---

## 3. 重复加载模型核查

- `gpu_chat_worker` 出现"2 个进程"（PID 49704 与 PID 45568），命令行完全一致，但为
  **Windows multiprocessing spawn 的正常父子结构**，非重复加载：
  - 父 PID 49704：WS 4 MB、1 线程 —— 启动器/入口。
  - 子 PID 45568：WS 60 MB、3 线程 —— 实际 worker 进程。
- 由 `PrivateSingleInstanceLock(root/"pool.lock")`（`gpu_chat_worker.py` 与 `scripts/gpu_pool.py`
  均使用）保证同一私有目录同时只有一个 pool，`acquire()` 失败即抛 `GPU_POOL_BUSY`。
- **结论**：不存在真实重复模型加载；父-子是 spawn 单实例语义的正常表现。

---

## 4. Windows / WSL 重叠

- `wsl --list --running` 输出"没有正在运行的分发"，`wsl --status` 显示默认分发 Ubuntu-24.04
  已配置但未启动。
- **结论**：当前不存在 Windows/WSL 双端 GPU 驻留重叠。WSL 一旦运行并加载模型，会与 Windows 侧
  竞争同一张卡；但本轮采样时为零。

---

## 5. 可回收资源

| 资源 | 可回收性 | 处置 |
|---|---|---|
| 旧 venv 心跳 worker（PID 53504/50552） | 是（Task 1 残留） | 本轮仅记录，下轮清理 |
| WSL Ubuntu-24.04 分发 | 是（未运行） | 保持关闭即可 |
| dwm/AweSun/浏览器图形进程 | **否**（系统/用户进程） | 不得终止 |
| 旧 worktree `.venv`（`D:\AIGC\wmtewi\.venv`） | 是 | 下轮清理 |

---

## 6. 串行等待 32.675 秒的根因（证据）

根因位于 `apps/local_model_worker/gpu_pool.py` 的 `MultiModelManager`：

```python
# __init__ 中的全局状态
self.condition = threading.Condition()   # 单一条件变量
self.changing = False                    # 全局布尔标志
self.waiting: list[dict] = []            # 优先级等待队列
```

`lease()` 的关键路径：

```python
with self.condition:
    ...
    if self.changing or self.waiting[0] is not task:   # 全局锁未释放即阻塞
        self.condition.wait(remaining)
        continue
    self.changing = True                               # 抢占全局锁
try:
    if slot.state == "READY" or self._admit(slot): ... # _admit 内部执行模型加载
finally:
    with self.condition:
        self.changing = False
        self._notify()
```

`_admit()` 在持有 `self.changing == True` 期间**串行调用** `provider.start()`（模型加载），
加载耗时即上一轮测得的 `~32.675s`：

```python
def _admit(self, slot):
    ...
    provider.start()      # 模型加载，阻塞数十秒，期间 changing=True
    ...
```

**结论**：当一个模型（如 TTS 或 LLM）尚未 `READY` 需要加载时，`_admit` 在全局锁
`self.changing=True` 下执行 `provider.start()`，**其余所有租约请求（含已 READY 的模型）全部
在 `condition.wait()` 上排队**。因此"双模型同时运行"的首次并发请求实际被串行化，
等待时间 = 第二个模型的加载时间 ≈ **32.675 秒**。这是**调度层全局锁导致的串行等待**，
不是模型或 GPU 本身的性能瓶颈。

---

## 7. 全局锁 / 独占租约确认

**确认存在全局独占"变更锁"**：

- `self.changing` 是**全局布尔**，不按 slot 分片。`release()`、`lease()`→`_admit()`、
  `_release()` 均设置 `self.changing = True`。
- 同一时刻仅允许**一个**"状态变更"（加载/驱逐）在跑；所有 lease 请求在单一
  `self.condition` 上 `wait()`。
- `_release(victim)` 的驱逐路径同样持有全局锁（`provider.drain()` → `provider.release()`
  → 两次 `_sample()` 校验释放证据）。

**语义**：模型加载/驱逐是**串行**的（全局互斥），这是 32.675s 串行等待的直接来源。

---

## 8. TTS 与 LLM 能否同时推理

**能，前提是两者均已 `READY`**。证据：

- `lease()` 中的 `self.changing = True` 仅在状态判定与 `slot.active.add(...)` 的短暂临界区内
  持有，并在 `finally` 中复位；真正耗时的 `provider.infer()` 发生在 `yield slot.runtime`
  **之后、锁外**。
- 因此：**推理并发、加载串行**。两个模型都 `READY` 后，LLM 与 TTS 的 `infer()` 在各自 worker
  请求线程中并行执行，互不阻塞。
- 32.675s 串行等待只出现在**冷启动/换模型**阶段（`_admit` 加载第二个模型），不发生在
  稳态并发推理阶段。

---

## 9. 安全余量（当前）

配置预算（`configs/gpu-pool-5090.json`）与实测足迹（上一轮矩阵）：

| 模型 | budget_mib | 实测增量 (MiB) |
|---|---|---|
| LLM `qwen-test`（Qwen3.5-9B F16） | 20480 | 16053 |
| TTS `tts-test`（Qwen3-TTS-1.7B） | 5120 | 4821 |
| Embedding `gte-test`（GTE-Qwen2-1.5B） | 8192 | （未测） |
| Vision `lumine2-test`（Lumine2） | 22528 | （disabled） |

- 双模型加载后占用 **29254 MiB**，总 32607 → 空闲 **3353 MiB**。
- 保留内存 `reserve_mib = 2048`（默认）→ 双模型驻留时净余量约 **1305 MiB**。
- 准入校验 `needed = budget_mib + reserve <= free_mib`：加载 LLM 需 22528、TTS 需 7168，
  从 8613 基线出发均满足；加载后 `free_mib < reserve(2048)` 即触发 `GPU_RESERVE_EXCEEDED`。
- **结论**：LLM+TTS 双驻留**勉强可行但余量紧张**（净余 ~1.3 GB）。桌面图形进程的波动
  （§1 中 761 MiB 级抖动）可能逼近或突破 reserve，是潜在不稳定源。

---

## 10. ASR / Embedding 未来接入条件

- 双模型（LLM+TTS）驻留时仅剩 **3353 MiB** 空闲，**不足以再容纳** Embedding（budget 8192）
  或 ASR（Whisper 类 ~2–4 GB）。
- 准入会失败并触发 `_victim()` 驱逐：按 `(priority, last_used)` 升序，优先驱逐低优先级
  idle evictable 模型（TTS priority 40 先于 LLM 50 被驱逐；TTS `idle_unload_seconds=90`
  亦先于 LLM 3600s 到期）。
- 当前 Core `/health/capabilities` 报告 `embedding: not_configured`、
  `external_llm: not_configured`，与本地未配置一致，无伪造能力。
- **接入条件**：ASR/Embedding 与 LLM+TTS 无法在单张 32 GB 卡上同时驻留，必须依赖
  时间分片/驱逐，或引入第二张 GPU / 显存更大的卡。建议在独立调度优化任务中评估。

---

## 附：本轮采样的关键证据

1. `nvidia-smi`：RTX 5090，32607 MiB，used 9374 / free 22728，util 5%，temp 31C；
   进程均为 Windows 图形进程（dwm.exe / AweSun.exe / 浏览器 / VS Code / WPS / Edge / Shell），
   无模型进程。
2. `wsl --list --running`：无运行分发；`wsl --status`：Ubuntu-24.04 已配置未启动。
3. worker 进程：`gpu_chat_worker` 父 49704(4MB/1线程)+子 45568(60MB/3线程，RC1 venv)；
   旧心跳 `windows_worker_heartbeat.py` 父 53504+子 50552(51MB/2线程，旧 venv)。
4. 云测试 Core `/health/capabilities`：
   `{"database":"ok","persona":"ok","local_llm":"ok","external_llm":"not_configured",`
   `"embedding":"not_configured","worker_pool":"ok","tts":"ok","graph_memory":"not_configured"}`。
5. `gpu_pool.py` `MultiModelManager` 全局 `changing` 布尔 + 单一 `Condition` + `waiting`
   优先级队列；`_admit` 串行 `provider.start()`；`_release` 持全局锁。
6. `configs/gpu-pool-5090.json` 预算：embedding 8192 / LLM 20480 / TTS 5120 / vision 22528(disabled)。

---

## 结论

1. 初始 8613–9374 MiB 为**桌面图形进程**，非项目残留。
2. 唯一项目残留为**旧 venv 心跳 worker**（无 GPU 占用），可回收但本轮不处置。
3. `gpu_chat_worker` 的"双进程"是 **spawn 父子结构**，非重复加载（`pool.lock` 保证单实例）。
4. WSL **未运行**，当前无 Windows/WSL 重叠。
5. **32.675 秒串行等待根因 = `MultiModelManager` 全局 `changing` 锁在 `_admit` 加载模型期间
   串行化所有租约请求**（加载串行、推理并发）。
6. 稳态下 LLM 与 TTS **可并发推理**；仅冷启动/换模型时被全局锁串行化。
7. LLM+TTS 双驻留净余量约 1.3 GB，**紧张**；ASR/Embedding 需驱逐或加卡，无法同驻留。

> 依据指令，本节仅"定位原因并形成证据"，未修改任何代码；GPU 调度架构大规模优化
> （将全局 `changing` 锁改为按 slot 分片/细粒度锁，允许并行加载）留待独立任务。
