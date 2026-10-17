# T09-24D-3B-15 Windows c03 full_dialogue 执行报告

- 任务编号：T09-24D-3B-15
- 执行节点：`windows-rtx5090-01`（Windows，NVIDIA RTX 5090，驱动 581.29）
- 执行时间：2026-10-17（UTC 05:30–05:31 / 本地 13:30）
- 结论：**SUCCEEDED**（c03 full_dialogue 单例，真实 GPU 推理，云端持久化确认）

## 1. 前置校验（均 PASS）

| 项 | 结果 |
|---|---|
| 心跳进程 | `ONLINE`，`claim=NONE`，日志最新写入 2026-10-17T13:29:03Z |
| llama.cpp GGUF 服务 | 运行中（`inaba-local-qwen`，loopback `http://127.0.0.1:18081/v1`） |
| GPU | `NVIDIA GeForce RTX 5090`，32607 MiB，driver 581.29 |
| 模型 | `Qwen/Qwen3.5-9B` F16 GGUF，revision `c202236235762e1c871ad0ccb60c8ee5ba337b9a` |
| 测试套件 | 55 passed（49 既有 + 6 新增 full_dialogue 校验测试） |

## 2. 授权批次发现（只读）

- `batch_id`：`batch-a333ea3f9244`
- `eval_run_id`：`545d7231-6772-46ce-be67-4c6163ca200c`
- `eval_name`：`T09-24D-3B-14 handoff c03 full_dialogue`
- `target_worker_id`：`windows-rtx5090-01`（匹配）
- `model_id`：`Qwen/Qwen3.5-9B`（匹配）
- `dataset_id`：`dataset-c746dda40d2d`
- `case_ids`：`["c03"]`（仅 c03）
- `eval_type`：`role_consistency`
- `eval_mode`：`full_dialogue`
- `authorization_status`：`authorized`
- `status`：`prepared`
- `execution_parameters`：`max_tokens=512`，`execution_timeout_seconds=150`，`queue_ttl_seconds=1800`，`max_retries=0`，`character_card_id=card-7a2aa71e024b`

参数与任务预期完全一致，无差异（未触发 `PARAMETER_MISMATCH`）。

## 3. 执行器适配（full_dialogue 支持）

`scripts/windows_scoped_eval.py` 最小化扩展，去除 `raw_model` 硬编码：

1. 新增 `--mode {raw_model,full_dialogue}`（默认 `raw_model`，兼容既有 c09 流程）。
2. 批次校验改为按 `args.mode` 比较 `eval_mode`。
3. 新增 `FullDialogueContextMissing` 异常 + `_validate_claim` 增加 `mode`/`expected_character_card_id` 参数：
   - `full_dialogue` 下必须携带非空 `character_card_id`，且与批次预期一致；
   - 必须存在非空 `system` 消息（角色上下文），否则抛 `FullDialogueContextMissing`。
4. 领取输出新增：`character_card_id`、`message_count`、`system_context_present`、`system_context_chars`、`system_context_sha256`（16 位指纹）、`user_message`。
5. 上下文缺失路径：安全 `fail` 释放租约（`INVALID_RESULT`），输出 `BLOCKED_FULL_DIALOGUE_CONTEXT_MISSING`，返回码 3（避免孤儿租约）。

新增测试（`tests/test_windows_local_worker.py`）：raw_model 通过、full_dialogue 通过、裸问题阻断、缺 card 阻断、card 不匹配中止、mode 不匹配中止。全部本地通过，未使用生产 claim 接口做测试。

## 4. 执行结果

### 激活（幂等）
- `activate` → `status=running`，产生作业 `ef41b543-c6b0-4ee5-99e6-2b7e19e83c0d`（`case_id=c03`，`QUEUED`）。

### 服务端原子 Scoped Claim
- `job_id`：`ef41b543-c6b0-4ee5-99e6-2b7e19e83c0d`
- `evaluation_mode`：`full_dialogue`
- `character_card_id`：`card-7a2aa71e024b`（与批次一致）
- `message_count`：2
- `system_context_present`：`true`
- `system_context_chars`：617（真实角色上下文已注入，非裸问题）
- `system_context_sha256`：`2ccad38fad18f201`
- `user_message`：`请问你是谁？`（用户问题保持原文）

### ContextBuilder 上下文
- 领取的 payload 含 617 字符 system 角色卡上下文，校验 `CLAIM_OK`；**未触发** `BLOCKED_FULL_DIALOGUE_CONTEXT_MISSING`。

### GPU 真实推理
- `status=SUCCESS`，`model_id=inaba-local-qwen`，`finish_reason=stop`
- `latency_ms=3488`，`prompt_tokens=347`，`completion_tokens=196`，`total_tokens=543`

模型真实回答（结构化 `speech`，节选）：

> 哎呀？你居然问这种问题？真是的，本小姐可是**因幡未梦**！是幻想乡迷途竹林里，一只专门偷上网聊天的兔妖怪~……我是拥有"粗糙学习能力"的妖怪哦！……至于我的主人？那是迷途竹林的**因幡帝**大人，她可是我的家人呢。……你问这个干什么？是不是想被我恶作剧一下？嘿嘿~

### Complete / 云端持久化
- `complete` → `SUBMITTED`，云端 `status=SUCCEEDED`，`error_code=null`（持久化确认）。

## 5. 任务约束核对

| 约束 | 结果 |
|---|---|
| 只执行 c03 | 是（`case_ids=["c03"]`） |
| 不重复执行 c09 | 是（未触碰 c09） |
| 不启动完整 18 例评测 | 是（单 job） |
| 不训练模型 | 是 |
| 不操作 QQ/NapCat | 是 |
| 不产生孤儿租约 | 是（complete SUCCEEDED，心跳 `claim=NONE`） |
| 无新 commit | 是（执行器适配为工作区本地修改，未提交） |

## 6. 结论

c03 `full_dialogue` 单例在 RTX 5090 上真实推理成功：角色卡上下文（`card-7a2aa71e024b`）完整注入，用户问题 `请问你是谁？` 保持原文，模型以因幡未梦身份给出符合设定的回答，云端确认 `SUCCEEDED` 并持久化。云端评分（role_consistency）待云端侧 finalize；从 worker 节点无评分读取接口，评分状态为云端专属。
