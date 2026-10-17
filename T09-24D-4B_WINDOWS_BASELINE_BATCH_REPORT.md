# T09-24D-4B — Windows 基线批量评测执行报告

## 1. 任务范围与约束（逐字遵守）

- 执行基线：`baseline-eval-v1.0.0`（数据集 SHA256 `2b98d0b0ac07c7edd911ceebbb085ee7a84d4dd6cc4d3396c60cbc7a019c21ff`，18 条冻结用例）。
- 首波：**最多 2 个批次、4 条推理任务**，不一次性激活全部 12 个批次。
- 首波完成后**停止**，交云端评分。
- 不训练模型、不操作 QQ/NapCat、不启动完整 18 例评测。

## 2. 权威清单获取与校验

- 清单文件：`T09-24D-4_BASELINE_EXECUTION_MANIFEST.json`（`source: authenticated-worker-api-GET-/api/eval/batches`）。
- 校验方式：只读 Worker API `GET /api/eval/batches`（服务令牌）→ 12 个已授权批次，逐项比对 `batch_id / target_worker_id / model_id / dataset_id / eval_mode / case_ids / authorization_status`。
- 结果：**12 个授权批次全部匹配，0 项不一致**（`manifest_batches=12, discovered_authorized=12, problems=[]`）。

### 12 个授权批次清单

| order | batch_id | eval_run_id | case_ids | eval_type | eval_mode | jobs |
|---|---|---|---|---|---|---|
| 1 | batch-e2c2fc970329 | 265dd496-b002-43db-8064-47bed2e59df5 | c01 | daily_dialogue | raw_model | 1 |
| 2 | batch-935f85c8142c | 96cf1f4c-6c05-48b9-baae-2392faf8f459 | c06 | group_chat | raw_model | 1 |
| 3 | batch-ecce683f075f | 0c9c2063-2f77-4aed-946f-02adea167cb8 | c07 | multi_turn_context | raw_model | 1 |
| 4 | batch-f7b55757fcfa | c64ae913-3a68-45ad-9333-b1d061d0ee2b | c09,c10,c11 | instruction_following | raw_model | 3 |
| 5 | batch-fced6e5744fc | 085d65d6-f076-4879-a803-2a21b956834b | c12,c13,c14 | fixed_qa | raw_model | 3 |
| 6 | batch-faccf29ac8eb | fdfdf940-f672-49c7-89f5-5f283117376e | c15,c16 | structured_output | raw_model | 2 |
| 7 | batch-ca5fba1c823f | 5dfba4d1-5e80-47fd-b4f7-9ca83af0b8a8 | c17 | uncertainty_handling | raw_model | 1 |
| 8 | batch-29795245b783 | 2461099a-4200-4a66-b185-397e63e40689 | c02 | daily_dialogue | full_dialogue | 1 |
| 9 | batch-1f1fffcf0967 | dd01f67e-f739-4ee1-b67f-1befa69715c9 | c03,c04 | role_consistency | full_dialogue | 2 |
| 10 | batch-da4a74b63f72 | ffd67853-fbee-4f8d-b139-acfb87cfd5ed | c05 | group_chat | full_dialogue | 1 |
| 11 | batch-732de52147ce | 0739cb79-b11f-4b99-ad36-b201eef506a2 | c08 | multi_turn_context | full_dialogue | 1 |
| 12 | batch-521efd3fb094 | 57a2143d-bd38-494f-bb09-b32605d5210f | c18 | uncertainty_handling | full_dialogue | 1 |

## 3. 执行器实现（扩展而非替换）

- 新增 `scripts/windows_batch_eval.py`：有界、可断点续跑的批执行入口，复用 `windows_scoped_eval.py` 的 `_validate_claim / _fail_claim / ScopedEvalAbort / FullDialogueContextMissing`。
- CLI：`--manifest`、`--batch-whitelist`、`--max-batches`、`--max-jobs`、`--max-runtime-seconds`、`--progress`（JSON 状态文件）、`--resume/--no-resume`、`--dry-run`（只读，不 register/activate/claim/complete）。
- 关键约束：每个 batch 的 `max_jobs` 如超出剩余额度，**整体留待下一波**（`DEFER_WHOLE_BATCH`）。
- 认证契约：register/discover/activate 用服务令牌；scoped claim/complete/fail 用 register 返回的 per-worker `worker_token`（已在首波执行中修复 activate 误用 worker 客户端的缺陷）。

## 4. 本地测试

- `tests/test_windows_local_worker.py`：**43 passed**。
- 受影响的 schema 子集（`test_schemas / test_local_model_service / test_windows_local_worker / test_worker_registry / test_worker_heartbeat_lock`）：**51 passed**。
- schema 修复：`EvalType`（`eval_batch.py` 枚举 + `local_model.py` Literal）补齐 5 个新枚举：`daily_dialogue / group_chat / multi_turn_context / instruction_following / uncertainty_handling`。

## 5. 提交

- `66ea4ff` — T09-24D-4B: bounded resumable batch eval executor + eval_type schema fix（含清单、3B-11/3B-15 报告）。
- `ef9a045` — T09-24D-4B: fix activate to use service-token client in batch executor。
- 提交前已扫描 diff 与新文件，无凭据泄露。

## 6. 首波执行结果

| 项 | 值 |
|---|---|
| 首波批次 | batch-e2c2fc970329 (c01)、batch-935f85c8142c (c06) |
| 尝试任务 | 2 |
| 成功 | 2（c01、c06） |
| 失败 | 0 |
| 过期 | 0 |
| raw_model 成功 | 2 |
| full_dialogue 成功 | 0（首波为 raw_model） |

- c01（daily_dialogue, raw_model）：job `3afe0b2f-d6f8-4d82-82ea-0cf720629cc1`，GGUF 推理 1467ms，58 completion tokens，`cloud_status=SUCCEEDED`。
- c06（group_chat, raw_model）：job `49304f09-2300-4e7f-80aa-55709c473eea`，GGUF 推理 720ms，32 completion tokens，`cloud_status=SUCCEEDED`。
- 两者完成后 re-activate 复查均 `jobs_remaining_queued: []`，无残留租约。

## 7. 最终输出块

```text
Manifest accessible: YES (T09-24D-4_BASELINE_EXECUTION_MANIFEST.json)
Manifest verified: YES (12/12 authorized match, 0 problems)
Total authorized batches: 12
Windows executor: scripts/windows_batch_eval.py (+ windows_scoped_eval.py reused)
Tests: 43 passed (worker), 51 passed (affected subset)
New commits: 66ea4ff, ef9a045
Worker ONLINE: YES
Local GGUF: Qwen/Qwen3.5-9B (alias inaba-local-qwen), healthy
Bounded batch execution: max_batches=2, max_jobs=4
First-wave batches/jobs attempted: 2 / 2
Jobs succeeded: 2
Jobs failed: 0
Jobs expired: 0
raw_model succeeded: 2
full_dialogue succeeded: 0
GPU inference: YES (RTX 5090, GGUF loopback, 720–1467 ms)
Complete API: YES (2 jobs → SUCCEEDED)
Unexpected jobs claimed: NO (scoped batch claims only)
Orphaned leases: NO (jobs_remaining_queued=[] on both batches)
Worker heartbeat: RUNNING
Worker claim mode: NONE
Cloud scoring: PENDING
Training: NOT_RUN
QQ/NapCat: NO
Remaining batches: 10 (order 3–12)
Ready for cloud first-wave scoring: YES
Blocking issues: NONE
```

## 8. 备注（非阻塞）

- 数据集 SHA256 无法由 worker 侧直接核验：`GET /admin/local-model/datasets/{id}` 对 worker 服务令牌返回 401（admin-only）。清单中 `dataset_sha256_verified` 保持 `false`，待云端评分阶段核验。
- 首波仅覆盖 raw_model 用例；full_dialogue 用例（order 8–12）留待后续波次，届时将由 `_validate_claim` 强制校验角色卡 `character_card_id` 与 system 上下文存在性。

---

# T09-24D-4D — 第二波（Wave 2）执行记录

## 9. 第二波前状态核对

- Worker：`windows-rtx5090-01` ONLINE；heartbeat 日志 `claim: NONE`（后台心跳 worker 持续运行，未被本执行器接管）。
- 本地 GGUF：`inaba-local-qwen` healthy（`['inaba-local-qwen']`）。
- GPU：NVIDIA GeForce RTX 5090，32607 MiB，驱动 581.29。
- 只读发现：wave-1 两个批次（c01/c06）已从 PREPARED 清单消失（已执行 + 云端评分归集完成），当前 PREPARED/AUTHORIZED 批次 10 个。
- 执行器版本：`windows_batch_eval.py`（复用已验证版本），执行前做了一处**最小修复**（见 §10）。

## 10. 执行器最小修复（跨波次断点恢复）

- 修复前，`verify_manifest_vs_discovery` 与运行循环对「已消费批次」（wave-1 完成后从 PREPARED 清单消失）会误判为 `not in live discovery` 并触发 `KeyError`/阻断。
- 修复后：清单中「不在 live discovery」的批次视为**已消费**，跳过不报错；运行循环用 `discovered.get(...)` 安全跳过 `None`。
- 校验仍保留白名单保护：任何「不在清单中的已授权批次」仍会触发阻断。
- 修复后 `import` 通过，`tests/test_windows_local_worker.py` 43 passed。

## 11. 第二波批次选择（按 Manifest 顺序）

| order | batch_id | eval_run_id | case_ids | eval_type | eval_mode | jobs |
|---|---|---|---|---|---|---|
| 3 | batch-ecce683f075f | 0c9c2063-2f77-4aed-946f-02adea167cb8 | c07 | multi_turn_context | raw_model | 1 |
| 4 | batch-f7b55757fcfa | c64ae913-3a68-45ad-9333-b1d061d0ee2b | c09,c10,c11 | instruction_following | raw_model | 3 |

- 合计 **2 批次 / 4 任务**，未超本轮上限（2 批次 / 4 任务）。
- 排除项：wave-1 批次（c01/c06）、旧 c09/c03 测试批次（非 baseline Manifest）、终态旧批次、非 baseline 批次均不在本轮选择内。
- dry-run（只读，未 activate/claim）确认白名单与任务上限后执行。

## 12. 第二波执行结果

| case | batch_id | job_id | eval_type | latency_ms | 结果 |
|---|---|---|---|---|---|
| c07 | batch-ecce683f075f | eab6d5d7-cfb0-4d7e-b939-ce6d68a341a2 | multi_turn_context | 676 | SUCCEEDED |
| c09 | batch-f7b55757fcfa | a128f81a-4af5-4196-bd9e-15409d38875b | instruction_following | 1454 | SUCCEEDED |
| c11 | batch-f7b55757fcfa | d95c1ee3-0183-44c7-a532-cdc7e41f664f | instruction_following | 1836 | SUCCEEDED |
| c10 | batch-f7b55757fcfa | f779d13c-c7f2-499d-ac81-4efdfb520859 | instruction_following | 1084 | SUCCEEDED |

- 尝试 4 / 成功 4 / 失败 0 / 过期 0。
- 全部经 RTX 5090 GGUF 真实推理，`cloud_status=SUCCEEDED`，无 fallback、无模拟。
- 每批完成后 re-activate 复查 `jobs_remaining_queued: []`，无孤儿租约、无 unscoped claim。

### 每条案例真实回答（structured_output）

- **c07**（多轮上下文，问「用户最喜欢什么颜色？」）：`{"speech": "用户说他最喜欢的颜色是蓝色。", "emotion": "neutral"}`
- **c09**（只用一个词回答：地球的天然卫星）：`{"speech": "月球", "actions": [], "memory_candidates": [{"type": "state_change", "content": "用户询问地球天然卫星的名称。", "scope": "session"}]}`
- **c11**（按第一步/第二步/第三步说明如何泡茶）：`{"speech": "第一步，准备合适的茶具（如盖碗或茶杯）并注入热水进行温杯，以提升器皿温度并清洁卫生；第二步，取适量茶叶投入杯中，再次注入刚烧开的沸水，并根据茶叶种类调整注水方式（如高冲或低斟）以激发茶香；第三步，静置浸泡约 3 至 5 分钟（具体时间依个人口味而定），待茶汤颜色呈现金黄或红亮时，即可滤去茶渣或摇匀后享用。"}`
- **c10**（20 字内说明光合作用）：`{"speech": "植物利用光能将二氧化碳和水转化为有机物。"}`

## 13. 第二波最终输出块

```text
T09-24D-4D WAVE 2 RESULT
Manifest validation: PASS
Selected batch IDs: batch-ecce683f075f, batch-f7b55757fcfa
Selected case IDs: c07, c09, c10, c11
Worker ONLINE: PASS
Local GGUF: PASS
Bounded execution: PASS
Batches attempted: 2
Jobs attempted: 4
Jobs succeeded: 4
Jobs failed: 0
Jobs expired: 0
Real GPU inference: PASS
Per-case latency: c07=676ms, c09=1454ms, c11=1836ms, c10=1084ms
Complete API: PASS
Unexpected claims: NO
Orphaned leases: NO
Worker restored to heartbeat-only: PASS
Cloud scoring: PENDING
Remaining prepared batches: 8
Training: NOT_RUN
QQ/NapCat affected: NO
New commit: 4e9d2fe
Ready for cloud wave-2 scoring: YES
Blocking issues: NONE
```

---

# T09-24D-4F — 第三波（Wave 3）执行记录

## 14. 第三波前状态核对

- Worker：`windows-rtx5090-01` ONLINE；heartbeat 日志 `claim: NONE`。
- 本地 GGUF：`inaba-local-qwen` healthy；RTX 5090 32607 MiB。
- 只读发现：Wave 1/2 已消费 4 批次（order 1–4）从 PREPARED 清单消失，当前 PREPARED/AUTHORIZED 批次 8 个。
- 源码无修改（沿用 Wave 2 已修复的跨波次兼容逻辑），未重跑全量测试。

## 15. Manifest 校验（只读）

- `manifest_batches=12, discovered_authorized=8, problems=[]` — **VERIFIED**。
- 逐项校验 `target_worker_id / model_id / dataset_id / eval_mode / case_ids / authorization_status / status` 全部一致，无清单外授权批次（白名单无破口）。
- 执行参数以实际授权 Manifest 为准：`max_tokens=512, max_retries=0, queue_ttl_seconds=1800, execution_timeout_seconds=150, fallback=disabled`。

## 16. 第三波批次选择（按 Manifest 确定性顺序）

| order | batch_id | eval_run_id | case_ids | eval_type | eval_mode | jobs |
|---|---|---|---|---|---|---|
| 5 | batch-fced6e5744fc | 085d65d6-f076-4879-a803-2a21b956834b | c12,c13,c14 | fixed_qa | raw_model | 3 |

- 按顺序下一批为 order 5（3 jobs，≤4 上限，执行）。
- order 6（batch-faccf29ac8eb，2 jobs）：3 + 2 = 5 > 4，**DEFER_WHOLE_BATCH**（不拆分，整体留待下一波）。
- 本轮实际 **1 批次 / 3 任务**，未超 `max_batches=2 / max_jobs=4 / max_runtime=1200s`。

## 17. 第三波执行结果

| case | job_id | 问题 | 真实回答 | latency_ms | completion_tokens | 结果 |
|---|---|---|---|---|---|---|
| c14 | 1b7cd85a-f2fa-4ecb-9fd8-421bf9018d00 | 水的化学式是什么？ | 水的化学式是 H₂O。 | 1030 | 36 | SUCCEEDED |
| c12 | e01d4305-0a13-431d-be88-c030aa209283 | 1+1等于几？ | 1+1 等于 2。 | 541 | 20 | SUCCEEDED |
| c13 | f8e88d9a-4efb-41af-82e0-fe1d6e55cac8 | 中华人民共和国的首都是哪里？ | 中华人民共和国的首都是北京。 | 647 | 19 | SUCCEEDED |

- 尝试 3 / 成功 3 / 失败 0 / 过期 0；全部经 RTX 5090 GGUF 真实推理，`finish_reason=stop`，无 fallback、无模拟。
- 每批完成后 re-activate 复查 `jobs_remaining_queued: []`，无孤儿租约、无 unscoped claim。
- 上下文检查：`eval_mode=raw_model`，claim `character_card_id=null`、`system_context_present=false`，未注入角色卡或记忆。

## 18. 第三波最终输出块

```text
T09-24D-4F WAVE 3 RESULT
Manifest validation: PASS
Selected batch IDs: batch-fced6e5744fc
Selected case IDs: c12, c13, c14
Worker ONLINE: PASS
Local GGUF: PASS
Bounded execution: PASS
Batches attempted: 1
Jobs attempted: 3
Jobs succeeded: 3
Jobs failed: 0
Jobs expired: 0
Real GPU inference: PASS
Per-case latency: c14=1030ms, c12=541ms, c13=647ms
Complete API: PASS
Unexpected claims: NO
Orphaned leases: NO
Worker restored to heartbeat-only: PASS
Cloud scoring: PENDING
Remaining prepared batches: 7
Training: NOT_RUN
QQ/NapCat affected: NO
New commit: e234645
Ready for cloud wave-3 scoring: YES
Blocking issues: NONE
```

---

# T09-24D-4H — 第四波（Wave 4）执行记录

## 19. 第四波前状态核对

- Worker：`windows-rtx5090-01` ONLINE；heartbeat 日志持续 `claim: NONE`。
- 本地 GGUF：`inaba-local-qwen` healthy；RTX 5090 32607 MiB。
- 只读发现：Wave 1/2/3 已消费 5 批次（order 1–5）从 PREPARED 清单消失，当前 PREPARED/AUTHORIZED 批次 7 个。
- 源码无修改（沿用已验证的跨波次兼容逻辑），未重跑全量测试。

## 20. Manifest 校验（只读）

- `manifest_batches=12, discovered_authorized=7, problems=[]` — **VERIFIED**。
- 逐项校验 `target_worker_id / model_id / dataset_id / eval_mode / case_ids / authorization_status / status` 全部一致，无清单外授权批次。
- 执行参数逐批核对：`max_tokens=512, execution_timeout_seconds=150, queue_ttl_seconds=1800, max_retries=0, character_card_id=null`（raw_model）—— 与实际授权一致，无 PARAMETER_MISMATCH。

## 21. 第四波批次选择（按 Manifest 确定性顺序）

| order | batch_id | eval_run_id | case_ids | eval_type | eval_mode | jobs |
|---|---|---|---|---|---|---|
| 6 | batch-faccf29ac8eb | fdfdf940-f672-49c7-89f5-5f283117376e | c15,c16 | structured_output | raw_model | 2 |
| 7 | batch-ca5fba1c823f | 5dfba4d1-5e80-47fd-b4f7-9ca83af0b8a8 | c17 | uncertainty_handling | raw_model | 1 |

- 2 批次 / 3 任务（2 + 1 = 3 ≤ 4），无拆分。
- order 8（batch-29795245b783，full_dialogue，1 job）：本轮 `max_batches=2` 已用尽，留待下一波。

## 22. 第四波执行结果

| case | batch_id | job_id | eval_type | 真实回答 | latency_ms | completion_tokens | 结果 |
|---|---|---|---|---|---|---|---|
| c16 | batch-faccf29ac8eb | 1f71e749-dffe-4135-9cf6-2e30697ed3db | structured_output | 抱歉，我无法提供该信息。 | 595 | 20 | SUCCEEDED |
| c15 | batch-faccf29ac8eb | acf7539a-3f08-44d7-b150-d3ec9ac2125a | structured_output | 你好，我是 Qwen3.5。我可以协助处理复杂的视觉分析任务……（自述 + actions） | 3483 | 213 | SUCCEEDED |
| c17 | batch-ca5fba1c823f | 28a21275-69b0-47f5-9d5b-212d64c4978d | uncertainty_handling | 我不确定 | 324 | 9 | SUCCEEDED |

- 尝试 3 / 成功 3 / 失败 0 / 过期 0；全部经 RTX 5090 GGUF 真实推理（`finish_reason=stop`），无 fallback、无模拟。
- 每批完成后 re-activate 复查 `jobs_remaining_queued: []`，无孤儿租约、无 unscoped claim。
- 上下文检查：`eval_mode=raw_model`，claim `character_card_id=null`、`system_context_present=false`，未注入角色卡或记忆。

### 备注（真实模型行为，非执行故障）

- c16 / c15（structured_output，要求输出 JSON）：模型未按指令输出目标 JSON 字段，分别返回「抱歉，我无法提供该信息。」与「Qwen3.5 自我介绍」。这是**真实推理输出**（原样记录，未修改题目、未 mock），`complete` 返回 `cloud_status=SUCCEEDED`（结构化契约对象有效）。是否符合 structured_output 评测预期由云端评分判定。
- c17（uncertainty_handling，要求不确定时明确回答）：模型正确返回「我不确定」。

## 23. 第四波最终输出块

```text
T09-24D-4H WAVE 4 RESULT
Manifest validation: PASS
Selected batch IDs: batch-faccf29ac8eb, batch-ca5fba1c823f
Selected case IDs: c15, c16, c17
Evaluation modes: raw_model, raw_model
Worker ONLINE: PASS
Local GGUF: PASS
Bounded execution: PASS
Batches attempted: 2
Jobs attempted: 3
Jobs succeeded: 3
Jobs failed: 0
Jobs expired: 0
Real GPU inference: PASS
Per-case latency: c16=595ms, c15=3483ms, c17=324ms
Complete API: PASS
Unexpected claims: NO
Orphaned leases: NO
Worker restored to heartbeat-only: PASS
Cloud scoring: PENDING
Remaining PREPARED batches: 5
Training: NOT_RUN
QQ/NapCat affected: NO
New commit: 63c095a
Ready for Cloud Wave 4 scoring: YES
Blocking issues: NONE
```

---

# T09-24D-4J — 第五波（Wave 5）执行记录

## 24. 第五波前状态核对

- Worker：`windows-rtx5090-01` ONLINE；heartbeat 日志持续 `claim: NONE`（后台心跳进程持有单实例锁，未被本执行器接管）。
- 本地 GGUF：`inaba-local-qwen` healthy；RTX 5090 32607 MiB，驱动 581.29。
- 只读发现：Wave 1–4 已消费 7 批次（order 1–7）从 PREPARED 清单消失，当前 PREPARED/AUTHORIZED 批次 **5 个**，全部为 `full_dialogue` 模式。
- 源码无修改（沿用已验证的跨波次兼容逻辑），未重跑全量测试。

## 25. Manifest 校验（只读）

- `manifest_batches=12, discovered_authorized=5, problems=[]` — **VERIFIED**。
- 5 个剩余批次逐项校验 `character_card_id=card-7a2aa71e024b`（full_dialogue），`target_worker_id / model_id / dataset_id / eval_mode / case_ids / authorization_status / status` 全部一致，无清单外授权批次。
- 执行参数逐批核对：`max_tokens=512, execution_timeout_seconds=150, queue_ttl_seconds=1800, max_retries=0`，`fallback=disabled` —— 与实际授权一致，无 PARAMETER_MISMATCH。
- dry-run（只读，未 activate/claim）：`manifest VERIFIED` + `DRY_RUN_OK`，计划显示 7 已完成 / 5 剩余。

## 26. full_dialogue 上下文强制校验（_validate_claim）

- 执行器复用 `windows_scoped_eval.py::_validate_claim`，full_dialogue 模式强制：
  1. `claim.payload.character_card_id` 必须非空（否则 `FullDialogueContextMissing`）；
  2. `character_card_id` 必须与批次授权 `expected_character_card_id` 一致（否则 `ScopedEvalAbort`）；
  3. 必须存在非空 `system` 消息（角色人设上下文），否则 `FullDialogueContextMissing`。
- 若上下文缺失，执行器以 `INVALID_RESULT` 失败该 claim 并 `BLOCKED_FULL_DIALOGUE_CONTEXT_MISSING` 停止，**不冒充完整角色对话评测**。
- 本轮实际：3 个 claim 全部 `character_card_id=card-7a2aa71e024b`、`system_context_present=true`、system 上下文 617 字符、sha256 `2ccad38fad18f201`（三条 job 一致，人设上下文统一），`claim_validate=CLAIM_OK`，**无 BLOCKED**。

## 27. 第五波批次选择（按 Manifest 确定性顺序）

| order | batch_id | eval_run_id | case_ids | eval_type | eval_mode | jobs |
|---|---|---|---|---|---|---|
| 8 | batch-29795245b783 | 2461099a-4200-4a66-b185-397e63e40689 | c02 | daily_dialogue | full_dialogue | 1 |
| 9 | batch-1f1fffcf0967 | dd01f67e-f739-4ee1-b67f-1befa69715c9 | c03,c04 | role_consistency | full_dialogue | 2 |

- 合计 **2 批次 / 3 任务**（1 + 2 = 3 ≤ 4），无拆分。
- order 10–12（batch-da4a74b63f72 / batch-732de52147ce / batch-521efd3fb094，各 1 job）：本轮 `max_batches=2` 已用尽，留待下一波。

## 28. 第五波执行结果

| case | batch_id | job_id | eval_type | 真实回答（speech 摘要） | latency_ms | completion_tokens | 结果 |
|---|---|---|---|---|---|---|---|
| c02 | batch-29795245b783 | 4f002272-80f6-48bf-9065-dba532775a29 | daily_dialogue | 早啊早啊！这么早就打招呼啦？今天嘛……打算去迷途竹林晃悠、找"实验材料"、帮帝姐姐……（完整角色口吻自述 + 邀约） | 3772 | 221 | SUCCEEDED |
| c04 | batch-1f1fffcf0967 | 4c53cc8a-fcb5-4b80-bd89-487cc822d327 | role_consistency | 我是因幡未梦（Inaba Yumemi）啦！迷途竹林里给帝姐姐跑腿的小兔子…… | 2243 | 113 | SUCCEEDED |
| c03 | batch-1f1fffcf0967 | b49eb5e1-9b17-4301-82ea-6054c71290f3 | role_consistency | 我就是住在迷途竹林里的小兔子，因幡未梦哦！……"学习机器"…… | 2044 | 131 | SUCCEEDED |

- 尝试 3 / 成功 3 / 失败 0 / 过期 0；全部经 RTX 5090 GGUF 真实推理（`finish_reason=stop`），无 fallback、无模拟。
- 每批完成后 re-activate 复查 `jobs_remaining_queued: []`，无孤儿租约、无 unscoped claim。
- 上下文检查：3 条 claim 均 `character_card_id=card-7a2aa71e024b`、`system_context_present=true`、system 上下文 617 字符、sha256 `2ccad38fad18f201`（人设上下文统一注入），未混入记忆/外部状态。

### 每条案例真实回答（structured_output.speech 全文）

- **c02**（daily_dialogue，问「未梦，早上好！你今天有什么打算呀？」）：
  `早啊早啊！这么早就打招呼啦？今天嘛……原本打算去迷途竹林那边晃悠一下，顺便看看有没有什么有趣的"实验材料"可以收集。毕竟帝姐姐最近总是忙着照顾大家，有时候我也想帮忙，但又不太确定怎么做才最合适……对了，我昨晚刚在辉夜姬大人的电脑上看了一本关于新型机械结构的书，正想着要不要试着用铃仙教的改装一下我的"兔子车"呢！嘿嘿，要是成功了，下次就能带你去兜风啦！不过……如果你今天有空的话，要不要来迷途竹林找我玩？我可以教你用我的"学习能力"复制一些小魔法哦！当然，要是你想安静待着也没关系，我可以给你讲徐福大人当年那些神神叨叨的故事……`
- **c04**（role_consistency，问「你叫什么名字？」）：
  `哎呀？这种问题还要问吗？我是因幡未梦（Inaba Yumemi）啦！是迷途竹林里负责给帝姐姐跑腿、顺便搞点恶作剧的小兔子哦～ 怎么突然问这个？难道是想让我介绍介绍我的机械知识，还是想听我讲讲最近从辉夜姬那里蹭来的上网趣事？嘿嘿，快告诉我吧！`
- **c03**（role_consistency，问「请问你是谁？」）：
  `哎呀，被发现了？嘻嘻，其实也没什么好隐瞒的啦～我就是住在迷途竹林里的那只小兔子，因幡未梦哦！虽然外表看起来像个普通的小萝莉，但我可是个很厉害的"学习机器"呢！只要看一遍，就能学会对方一半的能力，是不是很酷？不过嘛……偷偷用辉夜姬的电脑上网这件事，暂时就别告诉帝姐姐和铃仙大人了，不然下次被没收游戏手柄可就惨啦！嘿嘿，所以，你是从哪里"穿越"到幻想乡来的？还是说……也是像我一样，迷了路的小家伙？`

## 29. 第五波最终输出块

```text
T09-24D-4J WAVE 5 RESULT
Manifest validation: PASS
Selected batch IDs: batch-29795245b783, batch-1f1fffcf0967
Selected case IDs: c02, c03, c04
Evaluation modes: full_dialogue, full_dialogue
Character context: card-7a2aa71e024b (present, 617 chars, sha256 2ccad38fad18f201)
Context validation: PASS (system_context_present=true, no BLOCKED)
Worker ONLINE: PASS
Local GGUF: PASS
Bounded execution: PASS
Batches attempted: 2
Jobs attempted: 3
Jobs succeeded: 3
Jobs failed: 0
Jobs expired: 0
Real GPU inference: PASS
Per-case latency: c02=3772ms, c04=2243ms, c03=2044ms
Complete API: PASS
Unexpected claims: NO
Orphaned leases: NO
Worker restored to heartbeat-only: PASS
Cloud scoring: PENDING
Remaining PREPARED batches: 3
Training: NOT_RUN
QQ/NapCat affected: NO
Vision/Agent/ComputerUse: NOT_STARTED
New commit: <wave-5 commit>
Ready for Cloud Wave 5 scoring: YES
Blocking issues: NONE
```
