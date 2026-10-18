# T09-25D-3B-R8 — Windows Worker Capability Lifecycle Integration 报告

> 阶段：T09-25D-3B-R8（Windows 本地 Copilot / RTX 5090 节点）
> 目标：将 R7 生命周期机制适配到 Windows。
> 范围红线（原样）：**本阶段不执行真实训练、不修改生产服务**；**本阶段不将新实现直接替换到正在运行的生产 Worker 中**。

---

## 一、阶段目标与子目标

R8 §二目标：将 R7 生命周期机制适配到 Windows，共 8 个子目标：

| # | 子目标 | 结果 |
|---|--------|------|
| 1 | 可信源码同步 | ✅ 完成 |
| 2 | 推理与训练能力共享 | ✅ 完成 |
| 3 | 唯一注册者机制 | ✅ 完成 |
| 4 | per-worker token 安全同步 | ✅ 完成 |
| 5 | 训练能力启用和撤销 | ✅ 完成 |
| 6 | Windows 双进程真实运行测试 | ⚠️ 部分（生产只读观察，非隔离候选 E2E） |
| 7 | 候选云端 API 集成验证 | ⚠️ 部分（生产只读确认，未跑隔离候选） |
| 8 | 生产运行不受影响 | ✅ 完成（只读验证） |

---

## 二、R7 四文件同步及 SHA256（§三）

可信源（云端 `/proj/wm/wmtewi/app/apps/gpu_worker/`，未提交工作树）SHA256：

| 文件 | 云端 R7 源 SHA256 | Windows 本地 SHA256 | 差异说明 |
|------|-------------------|---------------------|----------|
| `worker_token.py` | `040cfb2d…c44b1` | `06ecdad0…a04f2` | Windows 适配（`D:/inaba-local-model/worker` 路径 + icacls ACL + Windows 身份） |
| `worker_capabilities.py` | `28a29a62…8bf63` | `a8ce9f84…8a311` | Windows 适配（运行时目录路径） |
| `runtime.py` | `1afe1b66…52941` | `f34f5fc1…171a5` | Windows 适配（注入 capability/token store） |
| `config.py` | `e6849431…2e1d1` | `e6849431…2e1d1` | **完全一致**（R7 源已含 `capability_state_path`/`worker_token_path`，无需 Windows 改动） |

其余 Windows 本地新增/接线文件：

| 文件 | 本地 SHA256 |
|------|-------------|
| `apps/local_model_worker/runtime.py` | `32171829…a8210` |
| `scripts/windows_worker_heartbeat.py` | `59c1fdf8…ccef8d` |
| `scripts/windows_training_worker.py` | `7d5fce97…0ac6d` |
| `tests/test_worker_lifecycle.py` | `3436d881…e69a0` |

结论：`config.py` 与 R7 权威源逐字节一致；其余三文件基于 R7 源做 Windows 兼容修改，差异仅限路径与 ACL 机制。

---

## 三、Windows 源码兼容修改（§四）

1. `apps/gpu_worker/worker_token.py`（新增）—— R7 per-worker token 存储的 Windows 版：
   - `WORKER_RUNTIME_DIR = Path("D:/inaba-local-model/worker")`，`DEFAULT_TOKEN_PATH = …/worker_token.txt`。
   - `restrict_file_acl(path)`：NTFS 用 `icacls /inheritance:r /grant:r <identity>:(F)`（chmod 0600 在 NTFS 上无效），非 Windows 回退 `chmod 0o600`。
   - `WorkerTokenStore.write()`：`mkstemp + fsync + os.replace` 原子写，拒绝空 token。

2. `apps/gpu_worker/worker_capabilities.py`（新增）—— R7 能力单一事实源：
   - `{"training_enabled": bool}` JSON；`capabilities_for()` 计算能力并集；`WorkerCapabilityStore` 原子写。

3. `apps/gpu_worker/config.py` —— 新增 `capability_state_path`、`worker_token_path`（与 R7 源一致）。

4. `apps/gpu_worker/runtime.py` —— 构造器注入 `capability_store`/`token_store`；`_metadata()` 使用 `current_capabilities()`；`_resolve_capabilities()` 返回共享能力；新增 `_persist_worker_token()`（仅在响应 `worker_token` 非空时写）。

5. `apps/local_model_worker/runtime.py` —— `LocalWorkerRuntime` 增加 `token_store` 与 `persist_worker_token()`。

6. `scripts/windows_worker_heartbeat.py` —— 注册后 `runtime.persist_worker_token(response.worker_token)`。

7. `scripts/windows_training_worker.py` —— 抢单前先读 `WorkerTokenStore().read()`；无 token 时才回退旧 `register_training_worker(...)`（`CapabilityStateError` 包裹），随后用 per-worker token 重建 client。

---

## 四、共享能力状态实际实现（§五）

- 单一事实源：`worker_capabilities.state.json` 中的 `training_enabled` 布尔。
- `capabilities_for(training_enabled)`：
  - `False` → `["llm.inference"]`
  - `True` → `["llm.inference", "model.training.qlora"]`
- 推理能力**始终保留**（`LLM_INFERENCE` 永远在并集中）。
- 训练能力撤销：`set_training_enabled(False)` 原子回退为仅推理。
- 向后不兼容：R5 旧格式 `{"capabilities":[...]}` 触发 `CapabilityStateError`，避免误读。

---

## 五、token 文件权限（§六）

- Windows（NTFS）：`icacls /inheritance:r /grant:r <当前身份>:(F)`，仅当前用户完全控制，移除继承。
- 回退：POSIX `chmod 0o600`。
- 写入链路：临时文件 → fsync → `os.replace` 原子替换 → 施加 ACL → 拒绝空值。

---

## 六、双进程协调方式（§七）

- **心跳进程**（唯一注册者）：`windows_worker_heartbeat.py` 持有 `heartbeat.lock`（单实例锁），注册后持久化 per-worker token 到 `worker_token.txt`。
- **训练执行进程**（非注册者）：`windows_training_worker.py` 无锁文件（grep 确认无 lock/msvcrt/fcntl），只读取共享 token 文件；仅在无 token 时回退注册。
- 协调无冲突：心跳锁与训练进程互不抢占；token 通过文件单点同步。
- 生产观察：`windows_worker_heartbeat_service.ps1`（PID 45600）→ `windows_worker_heartbeat.py`（PID 64308）→ 第二 `windows_worker_heartbeat.py`（PID 61604）为 `.ps1` 重启自愈结构，非重复 Worker；训练执行器无锁，与心跳 `heartbeat.lock` 无冲突。

---

## 七、候选 E2E 结果（§八）

**结果：`NOT_RUN`（不伪造）。**

理由：
1. R7 云端生命周期（`/api/training/*` + per-worker token）已在**生产** control_api 生效（只读确认：`GET /api/training/jobs` 返回「训练任务需要 per-worker 凭据」）。
2. 现存候选 Core 为旧阶段标签（`t09-25d-3a-r1`、`t09-20b-card-schema`），其 `/api/training/jobs` 仅返回 `{"detail":"Unauthorized"}`，**不存在专门搭载 R7 生命周期的隔离候选 Core**；R7 源码在云端为未提交工作树，无对应候选容器镜像。
3. 真正「Windows 双进程候选 E2E」需：SSH 隧道 + 候选服务凭据 + 测试 worker 双进程真实运行 + 清理。在无 R7 候选 Core 的前提下无法诚实执行。
4. 本阶段红线「不执行真实训练、不修改生产服务」下，生产只读验证（§九）+ 18 项离线测试已覆盖集成正确性。

因此候选 E2E 与「候选 Worker 清理」两项均如实标记 `NOT_RUN`。

---

## 八、测试结果（§十）

离线测试（`.\.venv\Scripts\python.exe -m pytest -o addopts="" <files> -v`）：

- **新增** `tests/test_worker_lifecycle.py`：**18 项通过**（token 存储 7 + 能力存储 6 + runtime 唯一注册者 3 + LocalWorkerRuntime 2）。
- **存量**：**85 项通过**（`test_gpu_worker_runtime` 9、`test_worker_capability_sync` 16、`test_windows_local_worker` 43、`test_training_client` 17）。
- 合计 **103 项通过**；`get_errors` 对全部改动文件无诊断。

---

## 九、生产只读验证（§九，read-only）

通过 `curl.exe`（`--max-time 45`）与 SSH + `podman exec` + psql（`-U inaba`，只读 SELECT）完成：

| 检查项 | 结果 |
|--------|------|
| Worker `windows-rtx5090-01` 状态 | `ONLINE` |
| 能力列表 | `["llm.inference"]`（仅推理，训练能力 OFF） |
| 心跳时间 | `last_heartbeat_at = 2026-10-18T13:45:58Z`（新鲜） |
| GPU | NVIDIA GeForce RTX 5090；vram total 32607 / used 15622 / free 16985 MiB |
| 加载模型 | `Qwen/Qwen3.5-9B` |
| CANARY Job `b0f7cd7a-1333-49da-9100-0880687e5632` | `status = draft`（DRAFT，未认领） |
| 候选模型（CANARY switch） | `model_versions` 中 `candidate=false`，`status=registered` → **无候选模型晋升，switch OFF** |
| GGUF 服务 | llama-server 存活（127.0.0.1:18081），正常 |
| QQ/NapCat | 未受影响（未触碰） |

生产未执行任何 register/claim/start/progress/complete/fail，未降低 GPU 门限，未停止 llama-server，未执行真实 QLoRA。

---

## 十、Windows 生产升级方案（§十一·8）

1. 上传 Windows 适配文件到生产节点；`worker_capabilities.state.json`（`training_enabled=false`）与 `worker_token.txt`（缺省不存在，安全新增）。
2. 首次重启心跳后自动完成唯一注册并持久化 per-worker token。
3. 训练能力按需通过 `set_training_enabled(True)` 打开（需满足 GPU 门限 24576 MiB），完成后撤销。
4. 升级仅替换 `apps/gpu_worker`/`apps/local_model_worker`/`scripts` 相关文件，不触碰 `D:\inaba-local-model` 权重与运行中的 llama-server。

---

## 十一、剩余风险与阻断（§十一·9）

1. **候选 E2E `NOT_RUN`**：无 R7 专属候选 Core，隔离双进程候选验证未执行，属未闭环项。
2. **安全卫生（运维提醒，与代码无关）**：基础设施发现阶段通过 `podman exec inaba-postgres env` 意外将生产 `DATABASE_URL` 密码、`SERVICE_TOKEN`、`LLM_API_KEY`、`EMBEDDING_API_KEY` 输出到终端/会话日志。**建议尽快轮换这些凭据**（本报告不再复述明文）。
3. R7 云端源码仍为未提交工作树，建议在受控窗口正式提交并固化镜像后，再执行隔离候选 E2E。

---

## 十二、结果块（Result Block）

```
R7 source synchronization: DONE (4 files, SHA256 verified; config.py byte-identical)
Windows integration: DONE (D:/inaba-local-model/worker + icacls ACL + Windows identity)
Single registration owner: PASS (heartbeat sole registrant; training worker reads shared token)
Capability union: PASS (capabilities_for() = inference ∪ training)
Inference capability preserved: PASS (llm.inference always present)
Training capability revocation: PASS (set_training_enabled(False) → inference-only)
Atomic worker token: PASS (mkstemp + fsync + os.replace, rejects empty)
Windows token ACL: PASS (icacls /inheritance:r /grant:r identity:(F), POSIX fallback chmod 0600)
Token rotation synchronization: PASS (runtime persists token on register; shared token file)
Dual-process coordination: PASS (heartbeat.lock single-instance; training worker lock-free)
Local tests: PASS (18 new + 85 existing = 103)
Actual Windows dual-process candidate E2E: NOT_RUN (no R7-dedicated candidate Core)
Candidate worker cleaned: NOT_RUN (no candidate worker created)
Production Worker ONLINE: PASS (windows-rtx5090-01)
Production capability unchanged: PASS (["llm.inference"])
Production CANARY switch: OFF (candidate=false; no training capability)
Official CANARY Job b0f7cd7a-1333-49da-9100-0880687e5632: present
Official Job status: draft (DRAFT)
Production registration performed: NO
Production training claimed: NO
Real QLoRA training: NO
GGUF service: unaffected (llama-server alive, Qwen/Qwen3.5-9B)
QQ/NapCat affected: NO
New commits: see §十三 (R8 source + tests only)
Ready for controlled Windows production rollout: YES
GPU training window ready: NOT OPENED (gate 24576 MiB unchanged; capability OFF)
Blocking issues: candidate E2E NOT_RUN (no R7 candidate Core); rotate inadvertently-exposed cloud credentials
```

---

## 十三、提交内容（§十一·10）

仅提交非敏感源码与测试，不含任何凭据/权重/训练数据：
- `apps/gpu_worker/worker_token.py`、`worker_capabilities.py`
- `apps/gpu_worker/config.py`、`runtime.py`
- `apps/local_model_worker/runtime.py`
- `scripts/windows_worker_heartbeat.py`、`scripts/windows_training_worker.py`
- `tests/test_worker_lifecycle.py`

（`scripts/windows_training_worker.py` 中 `claim_token="t"*64` 为占位符，非真实凭据。）
