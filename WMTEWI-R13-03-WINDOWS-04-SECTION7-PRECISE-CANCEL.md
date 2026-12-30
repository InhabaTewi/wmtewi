# WMTEWI R13-03-WINDOWS-04 第七节：精确取消机制（Precise Cancellation）实施报告

## 1. 背景与根因

云端 RC1 审查指出：

> `InferenceJobService.cancel_by_session` 根据 `session_id` 取消该会话下全部 `queued/claimed` 任务，
> 存在误取消其他生成或独立任务的风险。本项列为必须修复项。

**根因确认**：`cancel_by_session(session_id)` 遍历所有 `QUEUED/CLAIMED` 任务，仅凭
`request_payload.session_id == session_id` 过滤后一律调用 `cancel()`。同一会话内可能同时存在：

- 独立的多轮生成请求；
- 文本生成与 TTS（语音）任务并存；
- 不同用户/会话的并发任务（`session_id` 仅作载荷字段，非唯一归属凭证）。

因此按会话整体取消会误伤无关任务。

## 2. 约束遵守

- ✅ 原始 RC1 分支及其 SHA **保持不变**：RC1 工作区当前仍位于分支
  `fix/wmtewi-r13-03-precise-cancellation`，基线提交 `0e0443e7ee44d7bcca48c7ec952663222d32e1ad` 未改动。
- ✅ 修复在独立分支上进行，未改动生产环境、未激活人格、未启动训练、未部署 NapCat、
  未接入外部 Provider、未改动云端运行配置。

## 3. 设计方案

**核心：以 `generation_id`（即每次生成唯一分配的 `trace_id`）作为精确取消粒度。**

- 前端在发送前用 `crypto.randomUUID()` 生成 `generation_id`，随 `POST /user/sessions/{sid}/messages` 提交。
- 后端 `ChatRequest.generation_id` / `UserChatMessageCreate.generation_id` 透传。
- `ChatService.chat`：`trace_id = request.generation_id or uuid4()`，该 `trace_id` 贯穿
  `InferenceJob.trace_id`、`InteractionTrace.id`、`Message.trace_id`，并在结果中回传。
- 新增 `POST /user/sessions/{sid}/messages/cancel` 端点，请求体 `{ generation_id }`，
  调用 `InferenceJobService.cancel_by_generation(session_id, generation_id)` 只取消该 `trace_id`
  对应的 `QUEUED/CLAIMED` 任务，并通过 `session_id` 二次校验归属，绝不触碰其他任务。

**竞态处理（取消先于任务创建）**：新增 `GenerationCancellation` 持久化标记表。
`cancel_by_generation` 在「尚未存在对应任务」时写入标记（带 `expires_at`）；
`InferenceJobService.create` 检测到标记后直接以 `CANCELLED` 状态创建任务并消费标记，
确保「先取消、后到达的生成」不会被执行。标记过期由既有清理路径删除。

**保留兼容**：`cancel_by_session` 保持原样不动，仅作为向后兼容接口；新端点使用精确取消。

## 4. 变更清单（按文件）

### 后端

- `packages/persistence/models.py`
  - 新增 `GenerationCancellation(Base)`：`__tablename__="generation_cancellations"`，
    字段 `generation_id`(UUID PK)、`session_id`(String128, 索引)、`cancelled_at`(tz, 非空)、
    `expires_at`(tz, 索引)。

- `migrations/versions/20261225_0039_generation_cancellations.py`（新增）
  - `revision="20261225_0039"`，`down_revision="20261225_0038"`。
  - 创建 `generation_cancellations` 表及 `session_id`/`expires_at` 两个索引；downgrade 逆序删除。

- `packages/schemas/chat.py`
  - `ChatRequest` 增加 `generation_id: UUID | None = None`（位于 `metadata` 之后）。
  - 新增 `CancelGenerationRequest`（`generation_id: UUID`）。
  - 新增 `CancelGenerationResult`（`session_id`、`generation_id: UUID | None`、`cancelled: bool`）。

- `packages/schemas/user.py`
  - `UserChatMessageCreate` 增加 `generation_id: UUID | None = None`（位于 `metadata` 之后）。

- `packages/chat/service.py`
  - `chat` 方法：`trace_id = request.generation_id or uuid4()`（原为 `trace_id = uuid4()`）。

- `packages/inference_jobs/service.py`
  - 导入 `GenerationCancellation`。
  - `create()`：先 `self.session.get(GenerationCancellation, trace_id)`；存在标记则删除标记并
    以 `CANCELLED` + `error_code=JOB_CANCELLED` + `error_message="User cancelled generation"` +
    `failed_at` 创建任务，否则 `QUEUED`。
  - 新增 `cancel_by_generation(session_id, generation_id) -> bool`：
    - 空 `session_id` 或 `None` generation_id → `False`；
    - `select(InferenceJob).where(InferenceJob.trace_id == generation_id)`，Python 过滤
      `request_payload.session_id == session_id`；
    - 对 `QUEUED/CLAIMED` 命中项调用 `self.cancel(job.id)`；
    - 无命中项时写入/刷新 `GenerationCancellation` 标记（`expires_at = now + ttl`），返回 `True`；
    - 有变更则 `commit()`；幂等；已终态任务为 no-op。
  - `cleanup()`：追加删除 `expires_at < older_than` 的过期标记。

- `apps/control_api/main.py`
  - 导入 `CancelGenerationRequest, CancelGenerationResult`。
  - 新增端点 `POST /user/sessions/{session_id}/messages/cancel`：
    `_owned_session(...)` 鉴权后调用 `cancel_by_generation`，返回 `CancelGenerationResult`。
  - 发送端点 `POST /user/sessions/{session_id}/messages`：将 `generation_id=request.generation_id`
    传入 `ChatRequest(...)`。

### 前端（`apps/web`）

- `apps/web/src/api.ts`
  - `sendMessage(sessionId, content, options?, signal?, generationId?)`：请求体新增
    `generation_id: generationId`。
  - 新增 `cancelGeneration(sessionId, generationId)`：`POST .../messages/cancel`，请求体
    `{ generation_id }`，返回 `{ session_id, generation_id, cancelled }`。

- `apps/web/src/App.tsx`
  - 新增 `activeGenerationId = useRef<string | null>(null)` 与 `sendController = useRef<AbortController | null>(null)`。
  - `handleSendMessage`：`crypto.randomUUID()` 生成 `generationId`，写入 `activeGenerationId.current`，
    创建 `AbortController` 存入 `sendController.current`，传入 `api.sendMessage(...)`；`finally` 中清空。
  - `handleStopGeneration`：读取 `activeGenerationId.current`，`abort()` 后
    `await api.cancelGeneration(sessionId, generationId)`。

## 5. 测试证据

### 后端（`tests/test_generation_cancel.py`，24 passed）

新增/扩展 13 项精确取消场景（连同既有 `cancel_by_session` 用例共 24 项全部通过）：

1. `cancel_by_generation` 仅取消目标任务（A 取消 → B 不受影响）
2. `cancel_by_generation` 不触碰其他会话
3. `cancel_by_generation` 可取消已 `claimed`（生成中）任务
4. `cancel_by_generation` 幂等（重复取消）
5. 终态任务取消为 no-op
6. 非法参数（空 session_id / None generation_id）返回 `False`
7. 取消先于任务创建 → 写入 `GenerationCancellation` 标记
8. `create` 消费标记并以 `CANCELLED` 创建任务
9. 无标记时 `create` 正常 `QUEUED`
10. `cancel_by_generation` 不取消 session_id 不匹配的任务
11. TTS 任务不受文本生成取消影响
12. 取消后迟到的结果被拒绝（抛 `InferenceJobLeaseError`）
13. （保留）既有 `cancel_by_session` 用例

- 全量后端 `pytest tests/`：**exit 0**（约 329 项全部通过）。
- 运行方式：`$env:PYTHONUTF8='1'` + `.venv-win\Scripts\python.exe -m pytest ...`。

### 前端（`apps/web`）

- `npm run typecheck`（`tsc -b`）：**通过（无输出）**。
- `npm run test`（vitest）：**36/36 通过**。
- `npm run build`：**成功**。

### Playwright（`apps/web/e2e/chat-runtime.spec.ts`，6 passed）

- 更新 `disabled runtime preserves legacy chat` 断言：改为 `toMatchObject` 并校验
  `sends[0].generation_id` 为真值。
- 新增 `stop generation cancels only the in-flight generation by its id`：
  - 拦截 `POST .../messages` 捕获 `generation_id` 并以 gate 挂起响应；
  - 点击「停止生成」，拦截 `POST .../messages/cancel` 捕获请求体；
  - 断言 `cancels[0] == { generation_id }` 且 `generation_id` 符合 UUID 正则；
  - **通过**。

> 说明：全量 `npx playwright test` 中 `t09/dialogue-lab/r12-review` 等 26 项失败为
> **既有环境问题**（依赖开发登录表单，当前 5173 开发服务器未启用 `VITE_ENABLE_DEV_LOGIN` 相关开关），
> 与本项变更无关；本项相关 `chat-runtime.spec.ts` 6/6 通过。

## 6. 待云端部署验证（不在本地执行）

以下项需在云端 Core 部署后验证，本轮**未**修改/重启云端测试 Core：

- [ ] `alembic upgrade head` 应用 `20261225_0039` 迁移（`generation_cancellations` 表）。
- [ ] 云端 `POST /user/sessions/{sid}/messages/cancel` 端点真实调用（含鉴权）。
- [ ] 生产/云端路径下「停止生成」只取消当前 generation 的端到端行为。
- [ ] 取消先于任务创建的竞态在真实 worker 调度下的表现。

## 7. 提交状态

- 工作区（分支 `fix/wmtewi-r13-03-precise-cancellation` @ `0e0443e`）当前改动：
  - 修改：`apps/control_api/main.py`、`apps/web/e2e/chat-runtime.spec.ts`、`apps/web/src/App.tsx`、
    `apps/web/src/api.ts`、`packages/chat/service.py`、`packages/inference_jobs/service.py`、
    `packages/persistence/models.py`、`packages/schemas/chat.py`、`packages/schemas/user.py`、
    `tests/test_generation_cancel.py`。
  - 新增：`migrations/versions/20261225_0039_generation_cancellations.py`。
- 临时文件已清理（`_r13_sec5_metrics.py`、`_r13_web_e2e_smoke.py`、`.pytest-tmp/`）。
- 尚未提交；提交与推送在后续小节（第十节交付）中处理，**不合并 main**。
