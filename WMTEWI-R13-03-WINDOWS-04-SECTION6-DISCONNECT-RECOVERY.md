# WMTEWI R13-03-WINDOWS-04 · 六 · 真实 Worker 断线恢复专项验收报告

> 范围：Windows 本地推理端 → 云端隔离测试 Core（`inaba-core-r13-test`）。
> 目标：在真实 SSH 隧道上补齐 Worker 断线恢复的实际运行验证，确认代码修复（
> `_retry_transient` 退避、租约/幂等完成、心跳重连）在真实环境下行为正确。
> 时间：2026-12-30。测试 Core 通道：`127.0.0.1:25115`（VS Code 托管，只读使用）。
> 独立测试隧道：`127.0.0.1:25116`（专用 `ssh.exe`，本轮可控断连对象）。
>
> **边界约束（严格遵守）**：未断开用户其他 SSH 连接；未操作生产服务；未重启云端 Core；
> 全程只通过 25116 隧道做断连注入，25115 与云端 Core 进程保持不变。

---

## 0. 测试装置与方法

| 项 | 值 |
|---|---|
| 测试 Core | `inaba-core-r13-test`，远端 8080 |
| 只读通道 | `127.0.0.1:25115`（VS Code 托管，PID 12000，全程不触碰） |
| 可控隧道 | `127.0.0.1:25116`（专用 `ssh.exe`，断连/恢复注入对象） |
| Worker | `r13-web-01`，id `bf35a93b-1ab7-44ab-8302-0df2fad50d2d`（跨重启稳定） |
| Worker 模型 | `qwen-test`（LLM 推理 + TTS 能力） |
| 用户凭据 | `r13webuser`（测试账号） |
| 断连注入 | `_r13_sec6_disconnect.ps1`（kill 25116 ssh.exe → sleep N → 重启 → 等 /health/live） |
| 并发注入 | `_r13_sec6_during.ps1`（登录建会话 → 后台 send → 轮询 claim → 定时断网 → 恢复 → 收结果） |
| 观测工具 | `_r13_sec6_harness.py`（login/session/send-to/list-messages）、`_r13_sec6_workers.py`（worker 状态） |

**关键机制（已读代码确认）**：
- Worker 侧 `_retry_transient`：仅对 `CloudUnavailableError`（隧道断连/连接拒绝）做
  指数退避重试（`base_delay=0.5`、`max_delay=30`、`max_attempts=6`，附 0.5–1.0s 抖动）；
  401/403 走 `CloudAuthenticationError`、409 走 `CloudProtocolError`，均不重试。
- 结果回传 `_report_success`/`_report_failure` 用 `max_attempts=3` 的瞬态重试；最终失败仅记录
  "complete_inference_job rejected or lost, lease will expire and requeue"，**不会崩溃**。
- 服务端 `InferenceJobService`：`lease_seconds=150`、`ttl_seconds=180`；`claim()` 发
  `claim_token` + `lease_expires_at=now+150s`；`complete()` 幂等，过期租约/错误 token → 409；
  `expire_due()` 把超租约 CLAIMED 置为 EXPIRED。
- Provider 侧 `generate_with_timing`：`inference_timeout_seconds=120`（从首次观察到 CLAIMED 起算），
  超时 `_expire_job` → `LOCAL_INFERENCE_TIMEOUT`。
- 消息持久化 `chat()`：仅在 `router.generate` 成功后写 user+assistant 两条 Message；
  失败只走 `_persist_failure_trace`，**不写任何 Message 行**。

---

## 1. 十项断线场景逐项结果

### 场景 1 · 空闲断网 5 秒（S1）

| 记录项 | 结果 |
|---|---|
| 恢复耗时 | 0.61s |
| Worker 进程状态 | 存活，ONLINE |
| 任务 ID | —（空闲无任务） |
| 任务最终状态 | — |

**结论**：单次瞬时断网（5s）不会触发 worker 退出；心跳周期内重连后立即回到 ONLINE。

### 场景 2 · 空闲断网 30 秒（S2）

| 记录项 | 结果 |
|---|---|
| 恢复耗时 | 0.61s |
| Worker 进程状态 | 存活，ONLINE |
| 任务 ID | — |
| 任务最终状态 | — |

**结论**：30s 断网覆盖多轮心跳失败窗口，worker 以退避重试度过，恢复后无重复注册。

### 场景 3 · 空闲断网 120 秒（S3）

| 记录项 | 结果 |
|---|---|
| 恢复耗时 | 恢复 ~0.61s；重连后约 5s 内从瞬时 OFFLINE 回到 ONLINE |
| Worker 进程状态 | 存活；断网期间 Core 侧暂时判定 OFFLINE，重连后恢复 |
| 任务 ID | — |
| 任务最终状态 | — |

**结论**：120s 长空闲断网覆盖多轮心跳，worker 不退出；Core 侧因心跳超时暂时将 worker 标记
OFFLINE（符合预期），重连心跳恢复后重新 ONLINE，无重复注册。

### 场景 4 · 长文本推理过程中断网（S4）

| 记录项 | 结果 |
|---|---|
| 注入时机 | 推理开始后 2.02s（总生成约 13.5s）断网，断网持续 6s |
| 恢复耗时 | 0.61s |
| Worker 进程状态 | 存活，ONLINE |
| 任务 ID | 独立 `generation_id`（`trace_id` 关联） |
| 任务最终状态 | 正常完成（COMPLETED） |
| 发送结果 | send 13.81s，assistant_len=1660 |
| 消息落库 | `{total:2, user:1, assistant:1}` |

**结论**：长文本生成期间短暂断网，底层 in-memory 推理在断网结束前完成，结果回传成功，
**消息恰好 1 用户 + 1 助手，无重复**。

### 场景 5 · 结果回传阶段断网（S5，3 次运行）

| 运行 | 注入时机 | 断网时长 | 结果 |
|---|---|---|---|
| Run 1 | 11.06s（生成末尾） | 4s | 恢复回传成功，assistant_len=1071，单条消息 |
| Run 2（回传重试成功） | 7.07s | 8s（覆盖 15.5s 生成） | 恢复回传成功，assistant_len=1180，单条消息 |
| Run 3（优雅放弃，确定性） | 2.07s（短任务，生成~2s 即完成） | 30s | HTTP 503 "Local inference job timed out"，消息列表为空 |

**Run 3 细节（回传阶段确定性优雅放弃）**：
- 短提示词生成仅 ~2s，断网落在结果回传阶段；`complete` 重试 3 次（连接被拒，即时失败），
  随后放弃并记录 "lease will expire and requeue"，worker 不退出。
- Provider 侧在 25115 上持续轮询，`inference_timeout_seconds=120` 到期 → `_expire_job` → 503。
- `send_elapsed_s=121.08`、`elapsed_s=120.706`、`detail="Local inference job timed out"`。
- 消息落库 `{total:0, user:0, assistant:0}` —— **失败不写任何消息，无重复/无半条**。

### 场景 6 · 隧道重新连接（S6）

| 记录项 | 结果 |
|---|---|
| 恢复后功能 | worker 正常作答，`7×8=56`（热启动 1.178s） |
| Worker 进程状态 | 存活，ONLINE |

**结论**：隧道断开→重建后，同一 worker 无需重注册即可继续承接任务。

### 场景 7 · 连续多次断开和恢复（S7）

| 记录项 | 结果 |
|---|---|
| 注入 | 3 次快速 3s 断连 |
| 隧道 PID 变化 | 51168 → 32372 → 39216 → 52104 |
| Worker 进程状态 | 每次恢复后均健康（存活，ONLINE） |

**结论**：连续多次断连/恢复下 worker 进程稳定，隧道 PID 变化不影响 worker 身份与在线状态。

### 场景 8 · Worker 自身退出并重新启动（S8）

| 记录项 | 结果 |
|---|---|
| 重启后 Worker id | `bf35a93b-1ab7-44ab-8302-0df2fad50d2d`（与重启前一致） |
| 冷启动耗时 | 19.545s（模型加载） |
| 恢复后功能 | 正常作答，`12+15=27` |

**结论**：worker 进程整体退出重启后，用同一凭据重新上线，**未发生重复注册**。

### 场景 9 · 原有运行凭据复用（S9）

| 记录项 | 结果 |
|---|---|
| 凭据 | 复用本地 `LOCALAPPDATA/WMTEWI-R13-GPU` 下既有 worker token 文件 |
| Worker id | 与重启前一致，无新注册记录 |

**结论**：原运行凭据可复用，无需重新复制 bootstrap token，无重复注册。

### 场景 10 · 长时间断线后的任务状态一致性（S10）

| 记录项 | 结果 |
|---|---|
| 注入 | 推理开始后 3.83s（生成 ~10s）断网，断网持续 125s（> 120s 推理超时） |
| 恢复耗时 | 0.61s |
| Worker 进程状态 | 存活，ONLINE，`current_task_id=null`（无残留任务） |
| 任务 ID | 失败任务 `generation_id` 对应 `trace_id` 独立 |
| 任务最终状态 | EXPIRED（Provider 120s 超时 `_expire_job` → 503） |
| 发送结果 | `HTTP 503`，`elapsed_s=120.923`，`detail="Local inference job timed out"` |
| 消息落库（失败任务） | `{total:0, user:0, assistant:0}` |
| 同会话后续新消息 | send 成功，`assistant_len=39`；落库 `{total:2, user:1, assistant:1}` |

**结论**：
1. 断网超过推理超时（120s）后，Provider 判定超时并 `_expire_job`，任务干净 EXPIRED，
   返回 503，**没有写入任何用户消息**。
2. Worker 恢复后 `current_task_id=null`，说明不持有已失效租约上的任务。
3. 在同一会话再次发送新消息：新任务独立 `trace_id` 完成，落库恰为 **1 用户 + 1 助手**，
   证明 **旧任务不会覆盖新任务结果**（旧失败任务未写任何消息，新任务独立写 2 条）。

---

## 2. 七项必须确认结论（逐条核实）

| # | 必须确认项 | 结论 | 证据 |
|---|---|---|---|
| 1 | Worker 不会因单次瞬时异常退出 | ✅ 确认 | S1/S2/S3/S4/S5/S7 全部存活；日志仅 "claim failed, will retry" / "heartbeat failed, will retry on next cycle"，无退出 |
| 2 | 不存在重复注册 | ✅ 确认 | 跨 S8/S9/S10 重启，worker id 恒为 `bf35a93b-...`，无新注册 |
| 3 | 不存在任务重复完成 | ✅ 确认 | S4/S5 单条助手消息；`complete()` 幂等（同 claim_token 重复返回 OK，不重复落库） |
| 4 | 不会接受已经失效的租约 | ✅ 确认 | 过期租约/错误 token → 409（`InferenceJobLeaseError`）；S10 超时后 `_expire_job` 置 EXPIRED |
| 5 | 不会重复写入同一条用户消息 | ✅ 确认 | S5 Run 3、S10 失败路径消息列表均为空（`chat()` 仅在成功后写消息） |
| 6 | 旧任务不会覆盖新任务结果 | ✅ 确认 | S10：失败任务写 0 条；同会话新任务独立 `trace_id` 写 1+1，无覆盖/串扰 |
| 7 | 恢复后模型能够继续正常回答 | ✅ 确认 | S4(1660 字)/S5(1071/1180 字)/S6(56)/S8(27)/S10 后续(39) 均正常作答 |

---

## 3. 恢复耗时汇总

| 场景 | 断网时长 | 恢复耗时（隧道 /health/live 就绪） |
|---|---|---|
| S1 | 5s | 0.61s |
| S2 | 30s | 0.61s |
| S3 | 120s | 0.61s（重连后约 5s 内 worker 回 ONLINE） |
| S4 | 6s | 0.61s |
| S5 Run 1/2/3 | 4s / 8s / 30s | 0.61s |
| S6 | — | 功能正常 |
| S7 | 3×3s | 每次恢复健康 |
| S10 | 125s | 0.61s |

**观察**：隧道重建 + `/health/live` 就绪稳定在 ~0.61s（`ssh.exe` 重建开销小）；worker 侧
ONLINE 判定取决于心跳周期，长时间断网后需额外一个心跳周期（~5s）恢复 ONLINE，属预期行为。

---

## 4. 测试装置文件（本 worktree 内，供复现）

- `_r13_sec6_disconnect.ps1` —— 空闲断连/恢复注入（S1/S2/S3/S6/S7）。
- `_r13_sec6_during.ps1` —— 推理中/回传中断连注入（S4/S5/S10）。
- `_r13_sec6_harness.py` —— 登录/建会话/发消息/列消息（ASCII 安全输出）。
- `_r13_sec6_workers.py` —— worker 状态观测（id/status/current_task_id/vram）。

---

## 5. 结论

Worker 断线恢复代码修复在真实环境验证通过：worker 对瞬态断连使用带抖动的指数退避重试、
不会因单次异常退出；结果回传失败时优雅放弃并交由租约过期/重排；服务端租约 + 幂等完成 +
`generation_id`/`trace_id` 隔离共同保证**无重复注册、无任务重复完成、不写重复消息、旧任务不覆盖
新任务结果**；任意断线（含 >120s 长断线）恢复后模型均能继续正常回答。

（本节为只读验证 + 测试装置脚本，未修改生产代码；第七节"精确停止生成修复"的代码改动另行在
`fix/wmtewi-r13-03-precise-cancellation` 分支提交，见第七节报告。）
