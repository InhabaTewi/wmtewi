# WMTEWI R13-03 六 GPU 常驻策略对比与推荐

> 任务：比较五种 GPU 常驻策略，基于真实性能矩阵给出推荐，并允许将常驻策略做成可配置选项，保留按需卸载与资源回收能力，不永久锁死显存、不影响未来模型训练。

## 1. 实测数据基础

来源：`r13_03_gpu_matrix.result.json`（真实执行，`pool_run_id=fb7f9c48b5ac4ee7bd2b49a172923ea7`，`oom_any=false`）。

| 指标 | 实测值 |
|---|---|
| GPU 总显存 | 32607 MiB（RTX 5090） |
| 池保留显存 reserve | 2048 MiB |
| 系统/桌面基线占用 | 8600 MiB |
| Qwen3.5-9B（F16 GGUF）单模型 | used 24666 / free 7436 MiB |
| TTS（Qwen3-TTS-1.7B-VoiceDesign）单模型 | used 13434 / free 18668 MiB |
| LLM + TTS 共驻 | used 29254 / free 2848 MiB（峰值 29458 used / 2644 free，出现在 D） |
| Qwen 冷加载 | 18.9–19.8 s |
| TTS 冷加载 | 7.6–7.8 s |
| Qwen READY 首字延迟 TTFT | ~0.4 s |
| TTS 首段合成（冷） | 5.8–9.9 s |
| TTS 实时率 RTF | 0.44–0.77 |

关键结论：
- Qwen 冷加载约 19 s，是交互延迟的主要来源；热态 TTFT 仅 ~0.4 s。
- 共驻 LLM+TTS 后仅剩 2.6–2.8 GB 空闲，无法再加载 Embedding（需 budget 8192 + reserve 2048 = 10240 free）或 vision（budget 22528 + reserve 2048）。

## 2. 五种策略对比

### 策略 1：当前 90 秒空闲卸载（现状）
- 行为：任何 `READY` 且 `evictable` 的模型空闲 90 s 后自动卸载。
- 优点：实现最简，显存占用最低，绝无长期占用。
- 缺点：聊天多轮间隔或用户思考超过 90 s 即触发 LLM 卸载，下一轮需约 19 s 冷加载；TTS 每次冷加载 5.8–9.9 s。
- 结论：不适合交互式聊天与语音场景。

### 策略 2：语言模型常驻 + TTS 按需加载（推荐）
- 行为：LLM 长空闲窗口常驻；TTS 短空闲窗口按需加载/卸载。
- 实测支撑：LLM 常驻 24666 MiB，free 7436 ≥ TTS 需求 7168（5120+2048），TTS 仍可共驻加载。
- 优点：聊天 TTFT 稳定 ~0.4 s；语音按需释放；LLM 仍为 `evictable` 且优先级最高（50），未来模型压力下最后被回收。
- 缺点：比策略 1 多占约 24 GB 常驻显存（32 GB 卡可接受）。

### 策略 3：语言模型与 TTS 同时常驻
- 行为：两者 `retention=pinned`，永不自动卸载。
- 实测支撑：共驻 29254 MiB，free 2848 MiB。
- 优点：语音延迟最低（TTS 热态）。
- 缺点：仅剩 2.6–2.8 GB，无法再加载 Embedding/vision；且 `pinned` 无法被 `_victim()` 回收，会阻塞未来模型。不推荐作为默认。

### 策略 4：根据任务资源需求动态卸载
- 行为：按任务类型（聊天/语音/嵌入/视觉）动态加载/卸载所需模型。
- 现有能力：`_admit`（budget + reserve ≤ free）、`_victim()`（按优先级回收最低优先级空闲 `evictable` 模型）、`retention`（evictable/pinned）。
- 优点：最省显存，适合未来多模型。
- 缺点：每次切换模型冷加载（19 s / 7.8 s），交互延迟高。适合作为未来多模型的补充机制，不宜单独作为聊天默认。

### 策略 5：为未来 Embedding / ASR / 视觉模型预留动态调度空间
- 行为：不锁死显存，保证未来模型能通过 `_victim()` 按优先级回收。
- 关键约束：不能 `pinned` LLM，否则 Embedding（需 10240 free）无法在 LLM 常驻时加载。
- 结论：策略 2 已天然满足——LLM 保持 `evictable`（可回收），只是空闲窗口更长。

## 3. 推荐策略

**推荐：策略 2（LLM 常驻 + TTS 按需）与策略 5（保持可回收）的组合**，落地为：

| 模型 | retention | idle_unload_seconds | 说明 |
|---|---|---|---|
| qwen-test（LLM） | evictable | 3600 | 交互期间常驻（TTFT ~0.4 s）；空闲 1 小时自动释放，避免夜间锁显存 |
| tts-test（TTS） | evictable | 90 | 语音按需加载，空闲 90 s 释放 |
| gte-test（Embedding） | evictable | 继承 worker 默认 | 未来按需 |
| lumine2-test（vision） | evictable | 继承 worker 默认 | 当前 disabled |

理由：
1. 聊天延迟稳定（热态 TTFT ~0.4 s，消除 19 s 冷加载）。
2. 语音按需加载，不常驻占用。
3. 不永久锁死显存：空闲 1 小时自动释放 + 关停时释放 + `_victim()` 可回收 + 可配置切换。
4. 为未来模型保留动态调度空间：所有模型均 `evictable`，按优先级（qwen 50 > tts 40 > gte 30 > lumine 10）回收。

## 4. 代码实现（本阶段已落地）

改动清单（均在工作树 `fix/wmtewi-r13-03-runtime-stability`）：

1. `apps/local_model_worker/gpu_pool.py`：`ModelSpec` 新增 `idle_unload_seconds: int | None = Field(default=None, ge=0)`。`None` 表示继承 worker 级 `idle_seconds`。
2. `apps/local_model_worker/pool_worker.py`：`serve()` 空闲卸载循环改为按模型阈值（`idle_unload_seconds` 优先，否则 `idle_seconds`）。
3. `configs/gpu-pool-5090.json`：qwen-test `idle_unload_seconds=3600`，tts-test `idle_unload_seconds=90`。
4. `tests/test_gpu_pool.py`：新增 2 个单测（默认 `None` 上报、负值拒绝）。

验证结果：
- `pytest tests/test_gpu_pool.py -q` → 7 passed。
- `catalog()` 正确解析 4 个模型：`gte-test evictable None` / `qwen-test evictable 3600` / `tts-test evictable 90` / `lumine2-test evictable None`。

## 5. 各策略的配置切换方法

| 策略 | qwen-test | tts-test | 其它模型 |
|---|---|---|---|
| 1（现状） | 删除 idle 字段（继承 90） | 删除 idle 字段 | 继承 |
| 2（推荐，已默认） | idle_unload_seconds=3600 | idle_unload_seconds=90 | 继承 |
| 3（共驻） | retention=pinned | retention=pinned | 继承 |
| 4（动态） | evictable + idle 90 | evictable + idle 90 | 继承 |
| 5（预留） | evictable（不 pinned） | evictable | evictable |

`retention=pinned` 语义：常驻且不可被 `_victim()` 回收、不被空闲卸载，仅当显式 `release()` 或 worker 关停时释放——仅建议在绝对要求常驻、且已确认不会阻塞未来模型加载时使用。
