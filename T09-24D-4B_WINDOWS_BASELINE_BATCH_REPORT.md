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
