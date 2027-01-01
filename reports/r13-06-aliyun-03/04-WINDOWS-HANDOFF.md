# WMTEWI-R13-06-ALIYUN-03 移交 Windows 侧事项清单（04-WINDOWS-HANDOFF）

> 本次阿里云联调严格遵守分工边界，未修改 Windows 侧任何代码、运行目录、模型、进程、凭据或系统环境。本文档向 Windows 侧清晰交接代码同步基线、已修复的云端/Web 事项、需 Windows 侧跟进的 1 个真实代码隐患及后续协作建议。

## 1. Git 分支与同步基线

- **上游 Windows 基线**：`integration/wmtewi-r13-06-windows-gpu` (`3a771768628dcc05ca0378511732c8825f66642d`)
- **本次阿里云交付分支**：`integration/wmtewi-r13-06-aliyun-final`
- **新增云端代码提交**（均仅涉及 `.dockerignore`、Core 后端、Web 前端及对应测试，不触碰 Windows Worker 启动/运行逻辑）：
  1. `0ac1583` — `chore(docker): harden .dockerignore build context hygiene`
  2. `1a7ccf6` — `fix(core): enforce deterministic message ordering and heartbeat-aware worker runtime`
  3. `42046fb` — `fix(web): reset multi-segment speech player on stop and clarify standby worker display`
  4. 报告提交 — `docs(r13-06): add sanitized WMTEWI-R13-06-ALIYUN-03 reports`

Windows 侧如需拉取最新云端与前端修复，可直接基于 `integration/wmtewi-r13-06-aliyun-final` 合并或 cherry-pick，无需改动现有 `r13-06-web-01` Worker 启动参数与认证令牌。

## 2. 本次联调验证的 Windows 真实 Worker 状态

- **在线 Worker**：`r13-06-web-01`（`NVIDIA GeForce RTX 5090`，总显存 `32607 MiB` / `31.84 GB`，版本 `wmtewi.gpu-pool.v1`）
- **能力与模型**：
  - LLM：`Qwen/Qwen3.5-9B`（`qwen-test`，按需加载正常，冷启动 ~21s，热推理 ~1.0–3.3s，支持中途 `JOB_CANCELLED` 中断并在 1s 内恢复后续推理）
  - TTS：`Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign`（`tts-test`，多段音频合成正常，显存切换后可自动释放回落至 ~19.2 GiB）
- **连接稳定性**：本次联调全程（含 15 分钟以上持续通信验证）期间 `r13-06-web-01` 心跳持续稳定，未出现异常掉线。

## 3. 建议 Windows 侧跟进修复项（重要）

### 3.1 `r12c_model_service.py` 超时强停与 `_active_client` 并发同步隐患（P1）

- **位置**：`apps/local_model_worker/r12c_model_service.py:217-223`
- **代码审查发现**：
  1. 当底层模型 HTTP 请求抛出 `httpx.TimeoutException` 时，当前逻辑直接调用 `self.force_stop()`，但该调用发生在 `MultiModelManager.condition` 锁之外，且未同步将对应模型槽位的 `slot.state` 复位为 `UNLOADED`/`IDLE`。
  2. 后果：在发生推理超时后，`MultiModelManager` 可能仍认为该槽位 `loaded=True`，下次切模型或卸载时可能误判显存未释放并触发 `GPU_RELEASE_UNCONFIRMED -> FAILED`。
  3. 同时，推理线程写入/使用 `self._active_client` 与取消线程关闭 `self._active_client` 之间缺少互斥锁保护，高并发取消场景下存在竞态风险。
- **建议修复方向**：
  - 为 `_active_client` 的赋值、读取与关闭增加独立锁（或在现有状态锁保护下进行原子交换）；
  - 在 `httpx.TimeoutException` 分支中，先清理当前活动请求并同步通知 `MultiModelManager`（持锁更新 `slot.state` 与已加载状态），或复用 `MultiModelManager` 提供的受锁强制卸载方法，避免锁外直接杀进程导致状态机脱节；
  - 补充对应单元测试（模拟超时触发强制停止后再次调度 LLM/TTS 槽位切换）。

### 3.2 Worker 侧已知性能与能力演进项（P3 / 下一阶段）

1. **TTS 耗时优化与渐进式流式输出**：当前非流式分段整包合成 2 段约 48–55 秒、3 段约 71 秒；下一阶段可优先考虑分段边合成边回传（SSE / 分段轮询），显著降低首音延迟并规避 ≥1592 字超时问题。
2. **凭据与探针脚本自查**：确认 Windows 本机所有启动脚本、探针脚本与配置文件均不向 Git 提交明文密码或 Worker Token，且保留独立的本地凭据目录权限保护。

## 4. Windows 侧复核与使用建议

1. 在 Windows 本机通过 SSH 隧道映射 `25217:127.0.0.1:25217` 后打开 `http://127.0.0.1:25217/tewi/`，即可直接体验本次部署完成的候选环境（详见 `05-USER-QUICK-START.md`）。
2. 如需核验管理员后台，请使用已确认的 `admin` 当前密码（注意：云端目录中的 `admin-password.txt` 已确认为旧密码，切勿直接使用该文件中的密码测试登录）。
3. 历史旧记录 `rtx5090-01` 已在云端 API 和前端统一识别为 `offline`，Windows 侧无需再启动 `rtx5090-01`，保持仅运行 `r13-06-web-01` 即可。
