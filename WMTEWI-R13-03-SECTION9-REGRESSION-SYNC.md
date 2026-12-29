# WMTEWI R13-03 第九节 — 回归测试与 GitHub 同步报告

- 分支：`fix/wmtewi-r13-03-runtime-stability` @ `471d89e`
- 工作树：`D:/AIGC/wmtewi-r13-01-sync-a67cee7`
- Python：3.13.14（venv `.venv-win`）；前端：`apps/web`

## 一、后端回归

- 定向测试（本轮新增/修改的测试文件）：**33 passed**。
- 全量后端套件：**296 passed / 25 failed**。

25 个失败为**历史基线漂移**（非本轮改动引入），根因一致：`test_r12c_embedding_supervisor.py`、`test_r12c_supervisor.py`、`test_r12c_worker_compatibility.py` 依赖环境变量 `R12C_EXACT_ONLY_CLAIM_ADMISSION_PATH_REQUIRED`（未合入当前分支），导致 `WorkerConfig` pydantic `ValidationError`。已通过单测复现确认，**不做修复**（非本任务范围）。

- 本轮新增回归测试：`tests/test_generation_cancel.py`（停止生成 A8）、`tests/test_pool_worker_recovery.py`（Worker 断线恢复）。

## 二、前端校验

| 脚本 | 命令 | 结果 |
|------|------|------|
| typecheck | `tsc -b` | ✅ 通过（0 错误） |
| test | `vitest run` | ✅ 11 文件 / 36 tests passed |
| e2e | `playwright test` | ⏸️ 未运行（见下） |

Playwright 说明：`e2e/` 11 个 spec 覆盖 chat-runtime / dialogue-lab / qq-login / rbac / t09 等面，无针对“停止生成”按钮的 spec（仅 `chat-runtime.spec.ts:87` 有 TTS 会话切换取消逻辑）；运行需先启动 5173 dev server + 后端 + GPU，且会与 soak 争用 GPU。本轮前端改动（`App.tsx` 停止按钮、`api.ts` cancelGeneration）已由 `tsc -b` + Vitest + 后端 `test_generation_cancel.py` 覆盖，Playwright 记录为环境依赖、未执行。

## 三、真实 GPU 验证

- 矩阵 A–J：见 `WMTEWI-R13-03-SECTION5-GPU-MATRIX.md` 与 `r13_03_gpu_matrix.result.json`。
- 长时稳定 K（30 分钟 soak）：见 `r13_03_gpu_soak.result.json`。

## 四、代码审查与密钥检查

- `git diff`：21 个文件，486 插入 / 80 删除。
- 密钥扫描：跟踪 diff 与待提交文件均未发现真实密钥；测试凭据仅存在于已 gitignore 的 `_r13_*` 脚本中，**不提交**。
- `.gitignore` 新增：`*.wav`、`_inspect_*.py`、`_r13_e_*.py`、`_r13_a2_context.*`、`_r13_openapi_probe.py`、`_r13_audio_index_gen.py`。

## 五、GitHub 同步

- 提交：`fix/wmtewi-r13-03-runtime-stability`（不合并 main，不覆盖云就绪修复分支）。
- 提交 SHA：`ed8f28088b41d61d1b1b18aa878867a9934adebb`（已推送，本地与 `origin/fix/wmtewi-r13-03-runtime-stability` 一致）。
- 已排除：`*.wav`、`_r13_*` 脚本、`_inspect_*.py`。
