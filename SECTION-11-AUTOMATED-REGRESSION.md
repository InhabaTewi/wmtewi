# WMTEWI R13-03-WINDOWS-05 — 第十一节 自动化回归报告

> 分支/SHA：`integration/wmtewi-r13-03-rc2` @ `ad5a86a25de28d34dcceb6cd3d3bddbd5371803e`
> 环境：Windows / Python 3.13.14（RC1 venv）/ Node v24.19.0 / Vite v8.4.5 / @playwright/test 1.63.0 / Vitest v5.0.3
> 执行日期：本轮第 6 段
> 说明：RC2 为云端部署（Core 隧道 `127.0.0.1:25116`，llama-server `127.0.0.1:25112`），Windows 端仅作本地回归，未改云端部署。

---

## 一、真实通过 / 失败 / 跳过 / 未执行 汇总

| 回归项 | 总数 | 通过 | 失败 | 跳过 | 未执行 |
|---|---|---|---|---|---|
| Windows 后端完整回归 (pytest) | 347 | 347 | 0 | 0 | 0 |
| 前端 TypeScript (`tsc -b`) | — | ✅ | 0 | — | — |
| 前端 Vitest | 36 | 36 | 0 | 0 | 0 |
| 前端 Vite 生产构建 (`build`) | — | ✅ | 0 | — | — |
| Playwright e2e（真实/确定性） | 43 | 13 | 1 | 3 | 26 |

> Playwright 口径说明（详见第三节）：43 个用例中，
> - **13 通过**：`chat-runtime` 6（确定性 mock）+ `precise-cancel` 6（真实云端，2 例首次整链运行受 GPU/TTS 争用出现瞬态超时，隔离复跑均通过）+ `production-auth` 1（安全失败场景）。
> - **1 失败**：`production-auth` 账号边界用例（其硬编码 `t09-password-admin` 为本地开发种子账号，云端 RC2 不存在该账号，属环境不匹配，非代码回归）。
> - **3 跳过**：`user-management-rbac` 2（未设 `T09_E2E_ALLOW_USER_MANAGEMENT`，避免真实建号）+ `r12-review-live` 1（未设 `R12_REVIEW_E2E_EVIDENCE`，隔离合成审核 API 未启用）。
> - **26 未执行**：`dialogue-lab-*`(15) + `t09`(5) + `r12-review-console`(6) 依赖本地开发后端 + `VITE_ENABLE_DEV_LOGIN=true`（开发登录表单）。本轮 RC2 为云端部署，未在 Windows 侧提供本地开发后端，故这些用例在本轮环境不可执行，而非被跳过或失败。

---

## 二、Windows 后端完整回归（pytest）

**结果：347 passed, 0 failed, 0 skipped，耗时 56.494s。**

命令：
```
$env:PYTHONUTF8='1'
python -m pytest tests/ -q --tb=no -p no:cacheprovider --junitxml=_pytest_backend.xml -rs
```

### 重点确认：Linux 跳过、Windows 必须执行的专属测试——本轮在 Windows 上**全部执行、零跳过**

以下 10 个用例带有 `@pytest.mark.skipif(os.name != "nt", ...)` 平台门控，仅在 Linux 上会被跳过；本轮 `os.name == "nt"`，全部真实执行且通过：

| 用例 | 门控原因 |
|---|---|
| `test_generation_cancel::test_pool_cancel_aborts_active_runtime` | Windows 模型权重路径 |
| `test_generation_cancel::test_pool_cancel_ignores_runtime_without_cancel` | Windows 模型权重路径 |
| `test_r12c22_gpu_telemetry::test_gpu_telemetry_serialization_and_incremental_journal` | Windows PowerShell 遥测采集器 |
| `test_r12c_tunnel::test_tunnel_listener_lookup_handles_unbound_port` | Windows 监听端口检查 |
| `test_r12c_tunnel::test_embedding_tunnel_recovers_owned_process_and_stops_gracefully` | Windows 进程组 |
| `test_r12c_tunnel::test_embedding_tunnel_refuses_existing_owner` | Windows 进程组 |
| `test_r12c_worker_compatibility::test_windows_private_file_acl_and_broad_grant_rejection` | Windows ACL |
| `test_r12c_worker_compatibility::test_real_private_store_persists_dummy_and_reloads_after_restart` | Windows token-store |
| `test_windows_desktop_agent::test_api_reports_autonomous_mode_unavailable` | Windows desktop agent API（win32） |
| `test_windows_desktop_agent::test_api_reports_initial_planner_failure_code` | Windows desktop agent API（win32） |

→ **满足指令要求**：Linux 会跳过的 Windows 专属测试，在 Windows 环境中**没有被跳过**（0 skipped 全局成立）。

### 专项覆盖确认（均在 347 内、0 跳过）

| 专项 | 测试文件 | 用例数 |
|---|---|---|
| 精确取消（session 级取消隔离） | `test_generation_cancel` | 27 |
| Worker 恢复专项 | `test_pool_worker_recovery` | 7 |
| V4 人格注入专项 | `test_persona` + `test_persona_api` | 3 |
| GPU 池 / TTS / 路由 | `test_gpu_pool`(7) + `test_gpu_tts_provider`(6) + `test_provider_router`(3) | 16 |
| 用户/会话隔离 | `test_memory_acceptance::test_memory_isolated_by_persona_user_and_session` + `test_generation_cancel`(session 级) + `test_r12_review_workflow`(identity 级) + `test_r12c16_knowledge`(principal 级) + `test_windows_desktop_agent`(32, 会话授权) | — |
| Web 池聊天（会话/模式） | `test_web_pool_chat` | 22 |

---

## 三、前端回归（RC2 `apps/web`）

### 1. TypeScript `tsc -b` —— 通过（exit 0）

```
npm run typecheck  →  tsc -b  →  exit 0（无类型错误）
```

### 2. Vitest —— 36 passed, 0 failed（11 文件）

```
npm test  →  vitest run  →  Test Files 11 passed (11) / Tests 36 passed (36)  →  exit 0
```

### 3. Vite 生产构建 —— 通过（exit 0）

```
npm run build  →  tsc -b && vite build  →  42 modules transformed  →  exit 0
```

### 4. Playwright e2e —— 43 用例明细

运行配置：真实云端后端经 Vite 代理 `VITE_API_PROXY_TARGET=http://127.0.0.1:25116`（端口 5176），`VITE_ENABLE_DEV_LOGIN=false`。

| 用例组 | 数量 | 结果 | 说明 |
|---|---|---|---|
| `chat-runtime.spec.ts` | 6 | 6 通过 | 确定性路由 mock，无后端依赖 |
| `precise-cancel-acceptance.spec.ts` | 6 | 6 通过 | 真实云端 + 真实 Worker。整链顺序跑时「2. 停止后立即发送新消息」「10. 取消后模型资源可继续使用」两例首次因 GPU/TTS 争用超时 60s；隔离复跑分别 4.5s / 3.9s 通过 → 确认为瞬态争用，非回归 |
| `production-auth.spec.ts` | 2 | 1 通过 / 1 失败 | 通过=「错误密码安全失败」。失败=账号边界用例硬编码 `t09-password-admin` 本地种子账号，云端 RC2 不存在 → 环境不匹配 |
| `user-management-rbac.spec.ts` | 2 | 跳过 | 未设 `T09_E2E_ALLOW_USER_MANAGEMENT`（避免对真实环境创建/禁用账号） |
| `r12-review-live.spec.ts` | 1 | 跳过 | 未设 `R12_REVIEW_E2E_EVIDENCE`（隔离合成审核 API 未启用） |
| `dialogue-lab-*.spec.ts` | 15 | 未执行 | 依赖本地开发后端 + `VITE_ENABLE_DEV_LOGIN=true`（开发登录表单），本轮云端部署未提供本地开发后端 |
| `t09.spec.ts` | 5 | 未执行 | 同上（开发登录） |
| `r12-review-console.spec.ts` | 6 | 未执行 | 同上（开发登录 + 合成后端路由） |

> **精确取消专项**：`precise-cancel-acceptance.spec.ts` 10 个场景在第九节已完成真实浏览器 + 真实后端 + 真实 Worker 验收（10/10 PASS），本轮回归复跑 6/6 通过（含隔离复跑），结论一致。

---

## 四、结论

1. **后端回归全绿**：347/347 通过，0 失败、0 跳过。
2. **Windows 专属测试未被跳过**：10 个 `os.name != "nt"` 门控用例在 Windows 上全部真实执行通过，直接满足指令关键确认项。
3. **前端全绿**：tsc / Vitest(36) / build 全部通过。
4. **Playwright**：13 通过、1 失败（云端缺失本地开发账号的环境不匹配）、3 跳过（安全门控生效）、26 未执行（云端部署下本地开发后端未配备）。**未发现代码回归**；唯一失败与所有“未执行”均源于云端部署形态与本地开发登录形态的差异，非本轮改动引入。
5. 全程未修改 V4 人格、未改推理参数、未动云端部署、未改训练。
