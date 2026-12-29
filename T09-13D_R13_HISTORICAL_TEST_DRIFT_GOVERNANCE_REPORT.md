# T09-13D R13 历史测试漂移治理报告

> 治理对象：独立环境（`.venv-win`，CPython 3.13.14）下 R13-03 全量回归中暴露的历史测试失败。
> 治理原则：**不得删除测试、不得放宽安全校验、不得跳过权限检查、不得降低断言要求**。
> 隔离原则：所有改动仅在独立分支 `fix/wmtewi-r13-historical-test-drift`，与 `feature/wmtewi-r13-03-integration` 及 `main` 完全隔离。
> 报告日期：2026-12-29。

---

## 1. 原始 27 项失败及分类

原始 27 项失败在 **R13-02 基线 `df9f208` 即已存在**（非 R13-03 引入），按根因分为 4 类：

| # | 类别 | 数量 | 测试文件 | 表现 |
|---|---|---|---|---|
| 1 | `R12C_EXACT_ONLY_CLAIM_ADMISSION_PATH_REQUIRED` | 23 | `test_r12c_supervisor.py`（9）+ `test_r12c_worker_compatibility.py`（14） | 测试夹具直接构造 `WorkerConfig(r12c_exact_only=True)` 但未提供 `r12c_claim_admission_file` |
| 2 | 嵌入健康断言失败（`ConnectError`） | 2 | `test_r12c_embedding_supervisor.py` | 旧测试按“裸 1536 向量”探测 `is_ready()`，与当前 `_health()` 契约不符 |
| 3 | `R12C_PRIVATE_DIRECTORY_ACL_INVALID` | 1 | `test_r12c_worker_compatibility.py::test_windows_private_file_acl_and_broad_grant_rejection` | 提权终端下 icacls 临时目录 ACL 属主异常 |
| 4 | `CloudProtocolError: R12C registration recovery or private storage required` | 1 | `test_r12c_worker_compatibility.py::test_real_private_store_persists_dummy_and_reloads_after_restart` | 同上（私有目录 ACL 校验在提权下未通过） |

> 关键区分：类别 1、2 为**测试代码漂移**（可安全修复，共 25 项）；类别 3、4 为**提权环境依赖**（非代码缺陷，普通用户权限下通过）。

---

## 2. 每类问题的根因和证据

### 2.1 类别 1（23 项）— 夹具漂移

- **根因**：`apps/local_model_worker/config.py` 的 `validate_r12c_identity`（`model_validator(mode="after")`）规定：

  ```python
  if self.r12c_exact_only and self.r12c_claim_admission_file is None:
      raise ValueError("R12C_EXACT_ONLY_CLAIM_ADMISSION_PATH_REQUIRED")
  ```

  该字段在 `WorkerConfig` 中声明为 `r12c_claim_admission_file: Path | None = None`（默认 `None`）。
- **证据**：两个夹具 `supervisor_config`（`test_r12c_supervisor.py`）与 `r12c_config`（`test_r12c_worker_compatibility.py`）都传了 `r12c_exact_only=True`，却未传 `r12c_claim_admission_file`，导致构造 `WorkerConfig` 时校验器抛异常，23 项测试全部在 fixture 阶段失败。
- **判定**：校验器**正确**，属于测试夹具与当前 `WorkerConfig` 模式漂移（既存），**不得放宽校验**。

### 2.2 类别 2（2 项）— 嵌入健康检查契约漂移

- **根因**：`apps/local_model_worker/r12c_embedding_supervisor.py` 的 `_health()` 现已改为 GET `/v1/status`，要求：`instance_id == self._instance_id`（且非 `None`）、`maintenance`/`model_ready` 为布尔、`active_requests >= 0`、`last_inference ∈ {PASS, FAIL, UNKNOWN}`、`recent_inference_failures ∈ [0, 3]`；随后 GET `/v1/models` 校验 `MODEL_ID`。`is_ready()` 不再探测裸 1536 向量（该职责已移至服务的 `EmbeddingLifecycle.embed()` → `last_inference`）。
- **证据**：旧测试对 `/v1/status` 返回嵌入负载（非状态对象），且 `supervisor._instance_id` 为 `None`，故 `is_ready()` 恒为 `False`；`recover_if_unhealthy()` 已改为“先 `_drain_and_stop()` 再 `_restart()`”，旧测试仍 mock `is_ready`/`_spawn`。
- **判定**：测试与当前生产契约漂移，需重写测试以对齐契约，**不降级生产校验**。

### 2.3 类别 3、4（2 项）— 提权环境依赖

- **根因**：`_require_private_directory` / `_require_private_file`（`config.py`）通过 PowerShell 严格校验 ACL（禁用继承、且要求恰 1 个 Administrator FullControl ACE + 1 个 SYSTEM FullControl ACE + 1 个当前用户 ReadAndExecute ACE）。在**提权终端**下，`icacls` 对临时目录写入的 ACL 属主/继承关系与校验期望不一致，导致校验失败（`R12C_PRIVATE_DIRECTORY_ACL_INVALID`），进而 `register_worker` 抛出 `CloudProtocolError`。
- **证据**：本次在**普通用户权限**终端（`IsInRole(Administrator) = False`）单独运行这两个测试，**均 PASS**（见 §5）。提权失败属环境产物，非代码缺陷；项目本身即要求 Worker **非提升**运行（`NON_ELEVATED_WORKER_REQUIRED`）。

---

## 3. 本次修改内容及修改依据

共 3 个测试文件，`+60 / −17` 行，**生产代码零改动**：

| 文件 | 改动 | 依据 |
|---|---|---|
| `tests/test_r12c_supervisor.py` | `supervisor_config` 夹具 +1 行 `r12c_claim_admission_file=tmp_path / "claim.admission"` | 对齐 `validate_r12c_identity` 的 `r12c_exact_only` 必需字段 |
| `tests/test_r12c_worker_compatibility.py` | `r12c_config` 基础 `values` 字典 +1 行 `"r12c_claim_admission_file": tmp_path / "claim.admission"` | 同上 |
| `tests/test_r12c_embedding_supervisor.py` | 重写 2 个测试（见 §4） | 对齐当前 `_health()` / `recover_if_unhealthy()` 契约 |

- 未触碰 `apps/`、`packages/`、`migrations/` 等生产代码。
- 未删除任何测试、未添加 `skip`、未放宽断言。

---

## 4. 修改前后测试断言对比

### 4.1 类别 1（夹具，`test_r12c_supervisor.py` / `test_r12c_worker_compatibility.py`）

| | 修改前 | 修改后 |
|---|---|---|
| fixture 入参 | `WorkerConfig(auth_mode="r12c", r12c_exact_only=True, ...)`（缺 `r12c_claim_admission_file`） | 增加 `r12c_claim_admission_file=tmp_path / "claim.admission"` |
| 行为 | 23 项在 fixture 构造时抛 `R12C_EXACT_ONLY_CLAIM_ADMISSION_PATH_REQUIRED` | 正常构造，测试进入业务断言 |

### 4.2 类别 2（`test_r12c_embedding_supervisor.py`）

**`test_ready_probe_requires_expected_model_and_finite_1536_vector` → `test_ready_probe_requires_expected_model_and_healthy_status`**

| | 修改前 | 修改后 |
|---|---|---|
| `_instance_id` | 未设置（`None`） | 显式设置 `"a" * 32` |
| `/v1/status` mock | 返回嵌入负载 `{model, data:[{embedding:[...]}]}` | 返回合法状态 `{instance_id, maintenance, active_requests, model_ready, last_inference, recent_inference_failures, warmup_pending}` |
| 断言 | 向量含 `NaN` → `is_ready()` 为 `False` | `model_ready=False` → `is_ready()` 为 `False`；`maintenance=True` → `is_ready()` 为 `False`（**更严格，新增两个反例**） |

**`test_unhealthy_service_is_gracefully_stopped_before_restart`**

| | 修改前 | 修改后 |
|---|---|---|
| mock 目标 | `is_ready` / `_spawn` | `_health`（`recent_inference_failures=3`）/ `_drain_and_stop` / `_restart` |
| 断言 | `first.signals`（旧进程被信号） | `order == ["drain_stop", "restart"]` 且 `first.returncode == 0` 且 `_process is second`（**显式断言“先 drain 停旧进程、再 restart 换新进程”的顺序**） |

---

## 5. 80 项定向测试结果

治理涉及的 3 个测试文件定向回归（普通用户权限，干净 `--basetemp`，`-p no:cacheprovider`）：

```
python -m pytest tests/test_r12c_supervisor.py \
                  tests/test_r12c_worker_compatibility.py \
                  tests/test_r12c_embedding_supervisor.py
→ 80 passed, 0 failed, 0 error, 0 skipped  (exit 0, 28.05s)
```

另外单独运行类别 3、4 的两个“提权依赖”测试（普通用户权限）：

```
python -m pytest "tests/test_r12c_worker_compatibility.py::test_windows_private_file_acl_and_broad_grant_rejection" \
                  "tests/test_r12c_worker_compatibility.py::test_real_private_store_persists_dummy_and_reloads_after_restart" -v
→ 2 passed  (exit 0)
```

---

## 6. 全量回归对比结果

同一 `.venv-win`、同一测试命令、干净 `--basetemp`，仅切换工作树（cwd 决定 `apps`/`packages` 解析到对应提交的代码），普通用户权限下执行全量后端测试：

| 版本 | 提交 | tests | failures | errors | skipped | 耗时 |
|---|---|---|---|---|---|---|
| 原始基线（R13-02） | `df9f208` | 262 | **25** | 0 | 0 | 17.2s |
| R13-03 集成分支 | `142f0fe` | 296 | **25** | 0 | 0 | 17.5s |
| 历史治理分支 | `77133a0` | 296 | **0** | 0 | 0 | 39.5s |

**逐项核实（对照任务要求）：**

1. ✅ **原 23 项 Claim Admission 失败全部消失**：`77133a0` 失败数为 0；`142f0fe` 与 `df9f208` 的 25 个失败中恰含这 23 项，且两份清单完全一致。
2. ✅ **原 2 项 Embedding 失败全部消失**：`test_ready_probe_..._and_healthy_status`、`test_unhealthy_service_is_gracefully_stopped_before_restart` 在 `77133a0` 通过。
3. ⚠️ **ACL 与 CloudProtocolError**：在本轮**普通用户权限**回归中**未作为失败出现**（均 PASS）；它们仅在**提权终端**下失败（环境产物，见 §2.3、§7）。
4. ✅ **无新增失败**：`77133a0` 相对 `142f0fe` 只消除了 25 个失败，未引入任何新失败；`142f0fe` 相对 `df9f208` 新增的 34 项测试（`test_qq_channel.py` + `test_web_pool_chat.py` 增量）全部通过。
5. ✅ **无跳过/未收集/异常退出**：三个版本的 junitxml 均 `errors=0`、`skipped=0`；`77133a0` 退出码 0。
6. ✅ **提交关系**：线性祖先链 `df9f208` → `85e4517` → `aa491bc` → `142f0fe` → `77133a0`；`merge-base(142f0fe, df9f208) = df9f208`，`merge-base(77133a0, 142f0fe) = 142f0fe`（治理分支为集成分支的直接后继，仅多 1 个测试提交）。

> 结论：**全量回归通过**（治理分支 296/296），且证实 25 项失败为基线既存漂移、非 R13-03 引入，治理未以“80 项定向测试”替代全量。

---

## 7. 剩余问题和后续处理方式

| 项 | 现状 | 定性 | 后续处理 |
|---|---|---|---|
| `test_windows_private_file_acl_and_broad_grant_rejection` | 普通用户 PASS / 提权 FAIL | 运行环境权限异常（icacls 临时目录 ACL 属主随提权变化） | 以普通用户权限回归为准；**不**修改 `_require_private_directory`/`_require_private_file` 的 PowerShell 严格校验，**不**强制提权 |
| `test_real_private_store_persists_dummy_and_reloads_after_restart` | 普通用户 PASS / 提权 FAIL | 同上（`register_worker` 因私有目录 ACL 校验未通过而抛 `CloudProtocolError`） | 同上 |
| 云端无 R13 测试 Core（生产 `inaba-core` 无 `WEB_POOL_WORKER_ID`） | 未解除 | 真实联调前置（需授权部署） | 见 Aliyun 交接指令，需授权构建测试 Core |
| NapCat（OneBot HTTP）未安装/未运行 | 未解除 | 本机依赖 | 需安装 + 真实 QQ 登录（不重装既有部署） |

**明确区分（对照任务要求）：**

- 运行环境权限异常：类别 3、4（提权下 ACL 属主差异）——**非代码缺陷**。
- 测试夹具问题：类别 1（缺 `r12c_claim_admission_file`）——**已修复**。
- 生产代码缺陷：无（`validate_r12c_identity`、`_health()`、ACL 校验均正确）。
- 预期安全拒绝行为：`R12C_PRIVATE_FILE_ACL_INVALID` / `R12C_EXACT_ONLY_*` 等为**预期安全拒绝**，测试正是验证这些拒绝路径，未做任何放宽。

---

## 8. 分支、提交 SHA 及 GitHub 同步状态

| 项 | 值 |
|---|---|
| 治理分支 | `fix/wmtewi-r13-historical-test-drift` |
| 治理提交 | `77133a0647e43afa1ff87e2d85c2df4cfaa0f9b9`（`fix(tests): repair r13 historical test drift without weakening security`） |
| 集成分支 | `feature/wmtewi-r13-03-integration` @ `142f0fe6a992efa76065cf3cca064c7a04f16cc2`（已推送，未触碰） |
| 基线 | `df9f20889cd312c1563b0b8df704ad4454fe8455`（R13-02） |
| `main` | `755e107`（未触碰、未合并） |
| 远程 | `origin https://github.com/InhabaTewi/wmtewi.git` |
| 同步状态 | 见下方网络排查结论；治理分支推送与 Draft PR 状态以实际执行为准 |

**网络排查结论（普通用户权限，未关闭 TLS 校验、未泄露凭据、未改全局网络配置）：**

| 检查项 | 结果 |
|---|---|
| DNS 解析 `github.com` | ✅ `20.247.166.64` |
| TCP 443 `github.com` | ✅ `TcpTestSucceeded=True` |
| `git ls-remote https://github.com/InhabaTewi/wmtewi.git HEAD` | ✅ 返回 `755e107...`（网络已恢复） |
| git 代理（`http.proxy`/`https.proxy`） | 未设置（直连） |
| 环境代理（`HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY`） | 空 |
| 系统代理（WinINET） | `ProxyEnable=1`，`ProxyServer=127.0.0.1:30808`（本机代理，端口存活 `TcpTestSucceeded=True`） |
| Copilot 端点 DNS | `api.githubcopilot.com` → `glb-db52c2cf8be544.github.com`（140.82.112.22）；`copilot-proxy.githubusercontent.com` → 4.249.131.160 |

> 此前两次 push 失败（“Connection was reset” / “port 443 after 21083 ms”）为**瞬时网络抖动**；本次 `git ls-remote` 与 TCP 443 均成功，网络已恢复，可正常推送。
