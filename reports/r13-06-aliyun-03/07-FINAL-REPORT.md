# WMTEWI-R13-06-ALIYUN-03 最终收官报告

- **任务编号**：`WMTEWI-R13-06-ALIYUN-03`
- **工作分支**：`integration/wmtewi-r13-06-aliyun-final`
- **Windows 上游基线 SHA**：`3a771768628dcc05ca0378511732c8825f66642d`（`integration/wmtewi-r13-06-windows-gpu`）
- **云端已部署代码完整 SHA**：`42046fb1f4d8629ad2748428a3c9dd524238b794`（Core 与 Web 同源构建部署）
- **交付结论**：**全部云端部署、代码加固、真实 RTX 5090 端到端联调及 ≥15 分钟持续通信长稳测试已完成并通过；候选环境可安全供内部使用，且在清理 P1 生产环境配置项及完成 Windows 声学/超时隔离补验后，具备进入 R13-07 的完整前置条件。**

---

## 1. 部署与提交矩阵

| 项目 | 详情 |
|---|---|
| Git 同步起点 | `3a771768628dcc05ca0378511732c8825f66642d`（完整包含 Windows R13-06 全部代码与 R2 验收成果） |
| 提交 1（构建卫生） | `0ac1583aa9d7febbab430a6258d96d2d97c1309e` — `chore(docker): harden .dockerignore build context hygiene` |
| 提交 2（Core 加固） | `1a7ccf60c98745ebeafc69aa0eea1c29da402284` — `fix(core): enforce deterministic message ordering and heartbeat-aware worker runtime` |
| 提交 3（Web 加固） | `42046fb1f4d8629ad2748428a3c9dd524238b794` — `fix(web): reset multi-segment speech player on stop and clarify standby worker display` |
| 运行中的 Core 容器 | `inaba-core-r13-06`，镜像 `localhost/inaba-core-r13-06:42046fb`（Image ID `6e8f64ff5d84`），监听 `127.0.0.1:25216->8080/tcp` |
| 运行中的 Web 静态包 | `/proj/wm/staging/r13-06-cloud/web-static/`（`commit: 42046fb`，`index-D66g9pTu.js` / `index-BwTz0iEC.css`），经 Nginx 提供于 `http://127.0.0.1:25217/tewi/` |
| 数据库与回滚快照 | `inaba-r13-06-pg`（Alembic `20261225_0040`，表结构零破坏）；部署前 DB 备份（`93,415,853 B`）、`web-static`、Nginx 配置、容器 inspect 及上一版本镜像 `localhost/inaba-core-r13-06:78de5d9`（`ee7317e029bb`）均已完整保留于 `/proj/wm/backups/r13-06-aliyun-03/` |

---

## 2. 验收记分卡

| 验收维度 | 结果 | 摘要 |
|---|---|---|
| 前端类型/Lint/单测/离线 E2E | **PASS** | `tsc -b` 0 错、`oxlint` 0 错、`vitest` 12 文件 / 38 用例全过、离线 Playwright 7 / 7 全过 |
| 后端全量 `pytest` | **PASS** | 0 失败（含消息同毫秒确定性排序与心跳超时 `OFFLINE` 回归） |
| 线上 Playwright RBAC & UI | **PASS** | 19 / 19 断言全过，0 Console Errors，覆盖未登录拦截、错误密码、`viewer` 403 越权隔离、390px 移动端零溢出 |
| Chapter 12 真实 RTX 5090 端到端（15 用例） | **PASS** | 15 / 15 通过；覆盖冷热 LLM 推理、多轮记忆、跨会话/跨用户隔离、生成中 `/messages/cancel` 取消与恢复、刷新与历史恢复、3 段真实 TTS 合成与 **真实点击 `停止语音` 按钮** 从第 2 段归零回第 1 段并重播 |
| Chapter 13 持续 15 分钟云端-Windows 长稳 | **PASS** | 持续 **930.0 秒**（15 周期），15/15 心跳在线、16/16 LLM 200（median `1,040 ms` / p95 `2,254 ms`）、2/2 TTS 200（47.7s / 42.3s）、VRAM 峰值 `24,691 MiB` 后稳定回落至 `19,194 MiB`、零 HTTP 500、消息对账完全有序交替、同期专项 UUID 取消（HTTP 200）与恢复（`832.2 ms`）通过 |
| Chapter 14 账号、UX 与安全检查 | **PASS（带 P1/P2 清单）** | 仅回环监听、`700`/`600` 凭据权限、`ENABLE_DEV_AUTH=false`、`external_llm=not_configured`、`LOCAL_ONLY` 生效；已记录 2 项 P1 上线前配置项及 3 项 P2 优化项 |
| 隔离性检查 | **PASS** | 旧 T09 / R12B / R12C / R13-test 容器、数据及 Windows 环境零改动；未重置 `admin` 密码；全部临时测试数据已清理 |

---

## 3. 交付文档索引（`reports/r13-06-aliyun-03/`）

1. `01-DEPLOYMENT-RESULT.md` — 代码差异、提交清单、容器与静态资源部署实况
2. `02-INTEGRATION-ACCEPTANCE.md` — 自动化回归、RBAC/UI、Chapter 12（15 用例）与 Chapter 13（930 秒长稳）完整数据
3. `03-REMAINING-ISSUES.md` — 剩余 P1/P2/功能缺口清单（配置、TTS 首段流式、超时进程隔离、RAG/QQ/后续模态）
4. `04-WINDOWS-HANDOFF.md` — Windows 端需补验项目（物理声学听感、llama-server 超时并发隔离、长期体验优化）
5. `05-USER-QUICK-START.md` — 用户登录、SSH 隧道访问、日常聊天与语音播报操作指南
6. `06-ROLLBACK.md` — 经验证的一键/分步回滚至 `78de5d9` 与数据库恢复手册
7. `07-FINAL-REPORT.md` — 本总结报告与 Chapter 19 全部 20 题逐条答复

---

## 4. Chapter 19 必答问题逐条回复

1. **当前候选 Core 实际部署了哪个完整 SHA？**
   `42046fb1f4d8629ad2748428a3c9dd524238b794`（镜像 `localhost/inaba-core-r13-06:42046fb`，Image ID `6e8f64ff5d84`）。

2. **当前候选 Web 实际部署了哪个版本？**
   基于同一完整 SHA `42046fb1f4d8629ad2748428a3c9dd524238b794` 构建的正式静态产物，部署于 `/proj/wm/staging/r13-06-cloud/web-static/`（入口包 `index-D66g9pTu.js`、`index-BwTz0iEC.css`，元数据标记 `commit: 42046fb`），经 Nginx 提供在 `http://127.0.0.1:25217/tewi/`。

3. **是否完整包含 Windows 最新集成成果？**
   **是**。分支 `integration/wmtewi-r13-06-aliyun-final` 直接从 `integration/wmtewi-r13-06-windows-gpu` 的最新提交 `3a771768628dcc05ca0378511732c8825f66642d` 拉出并叠加云端加固提交，完整保留 Windows 端全部集成成果。

4. **会话消息排序是否已经修复？**
   **已修复并验证**。提交 `1a7ccf60c98745ebeafc69aa0eea1c29da402284` 统一在 Core 层对历史消息执行确定性排序 `created_at ASC, id ASC`，并补充了同毫秒时间戳场景的 `pytest` 回归测试；在 Chapter 12 刷新/切会话与 Chapter 13 双会话 34 条持续消息对账中均严格有序、角色严格交替。

5. **正式停止语音按钮是否已经部署？**
   **已部署**。包含 Windows 新增的 `停止语音` 按钮及提交 `42046fb1f4d8629ad2748428a3c9dd524238b794` 中对 `SpeechPlayer.stopPlayback()` 的多段状态复位修复，已打包上线至 `/tewi/`。

6. **是否真实点击停止按钮完成验证？**
   **是**。通过真实 Chromium Playwright 执行 `stopBtn.click()`（未调用 `audio.pause()` 代替）对真实 RTX 5090 生成的多段 WAV 语音完成验证；同时因云端无物理声卡，浏览器内已验证 DOM/音频状态机与真实解码播放，物理扬声器声学听感已在 `04-WINDOWS-HANDOFF.md` 明确列为 Windows 端补验项。

7. **多段音频停止后能否从第一段重新播放？**
   **可以**。实测第 2 段播放至 `0.612 s` 时点击 `停止语音`，状态立即复位为 `语音进度：第 1 / 2 段`、`paused: true`、`currentTime: 0` 且 `src` 切回第 1 段 `blob:` URL；重复点击静置 1.5 s 不报错不跳段；再次播放后从第 1 段正常推进至 `0.615 s`。

8. **Worker 模型待命状态是否正确展示？**
   **正确展示**。Core 按心跳超时精确计算 `effective_status`（`r13-06-web-01` 在线，`rtx5090-01` 历史离线），`/user/model-runtime` 返回 `llm: READY`（`Qwen3.5-9B`）、`tts: REGISTERED`；Web 端 `LocalModelConsole` 与模型面板明确以 `待命（按需加载）` 展示 `REGISTERED` 待命态，清晰区分 `READY`/`LOADING`/`REGISTERED`。

9. **当前真实 RTX 5090 Worker 是否在线？**
   **在线**。`r13-06-web-01`（`NVIDIA GeForce RTX 5090`，32,607 MiB 显存）在 930 秒长稳及收尾复核中始终保持 `ONLINE`，最新心跳时间 `2027-01-01 02:48:50Z`，`/health/ready` 显示 `worker_pool: "ok"`、`local_llm: "ok"`、`tts: "ok"`。

10. **真实本地模型推理是否正常？**
    **正常**。`Qwen/Qwen3.5-9B` 冷加载 `21.37 s`，热态短问答稳定在 `0.64–1.24 s`、长文约 `2.25–3.34 s`；`Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign` 按需加载并完成 2–3 段完整中文语音合成（42–71 s），结束后显存自动从 ~24.6 GiB 释放回 ~19.2 GiB。

11. **是否仍然存在 HTTP 500？**
    **不存在**。全部自动化测试、19 项线上 Playwright 检查、Chapter 12 全部 15 项真机用例及 Chapter 13 持续 930 秒联调期间 **HTTP 500 计数为 0**。

12. **云端与 Windows 持续通信验证结果如何？**
    **稳定通过**。连续 930.0 秒（15.5 分钟、15 周期）内，15/15 次心跳与健康检查全部 200 在线，16/16 次主循环 LLM 与 2/2 次 TTS 请求全部成功，周期内 Playwright 页面刷新无异常，并发 `/messages/cancel` 取消与即时恢复正常，无隧道断连、无显存泄漏。

13. **是否存在任务丢失、重复及异常外部调用？**
    **均不存在**。Session A（20 条）与 Session B（14 条）消息完整有序无重复；数据库 `inference_jobs` 核对显示全部本地推理与 TTS 作业 100% 由 `r13-06-web-01` 执行；`external_llm` 保持 `not_configured`、`WEB_ALLOW_EXTERNAL_ANALYSIS=false`、`QQ_CHAT_MODE=LOCAL_ONLY`，零异常外部付费调用。

14. **用户目前如何登录使用系统？**
    候选环境仅绑定服务器本机回环端口（`127.0.0.1:25217`），用户通过 SSH 本地端口转发（例如 `ssh -L 25217:127.0.0.1:25217 <user>@<server>`）后在浏览器打开 `http://127.0.0.1:25217/tewi/`，使用已有管理员账号或管理员在 `#/users` 中创建的普通 `viewer` 账号登录即可（详见 `05-USER-QUICK-START.md`）。

15. **哪些功能已经可以实际使用？**
    账号登录与 RBAC 权限隔离、多会话/多轮 `LOCAL_ONLY` 本地 RTX 5090 聊天、长文本生成、生成中随时取消与恢复、刷新与历史会话稳定保序、真实未梦中文多段 TTS 语音合成与正式 `停止语音`/重播、用户态/管理态实时 GPU 显存与 Worker 待命状态监控、手机端基础浏览。

16. **哪些功能仍然缺失？**
    TTS 首段渐进式流式返回（当前仍为整包合成，长文耗时较长）、生产环境配置切换（`APP_ENV` / `ALLOWED_HOSTS` / `admin-password.txt` 同步）、RAG 云端实际接入与长期记忆积累、QQ/NapCat 真实登录与收发、以及 ASR/VAD/Live2D/游戏等后续阶段能力（详见 `03-REMAINING-ISSUES.md`）。

17. **是否需要 Windows 进一步修改或补验？**
    **需要（均不阻塞本次云端收官，已写入 `04-WINDOWS-HANDOFF.md`）**：
    - **补验**：在带真实声卡的 Windows 浏览器中复核多段语音播放与点击 `停止语音` 后的物理声学停止与第 1 段重播听感；
    - **后续加固**：为 GPU Worker 超时终止 `llama-server` 增加进程所有权确认、并发租约隔离与任务恢复保护，避免单请求超时误杀同模型并发请求，并推进 TTS 首段流式输出优化。

18. **当前是否具备进入 R13-07 的条件？**
    **基本具备（建议先完成 2 项低成本上线前运维动作）**：云端-Windows 联调链路、本地模型推理、多段语音停止与状态可视化已全部闭环并通过 15.5 分钟长稳；在进入 R13-07 开发前，仅需由运维确认并将候选环境 `APP_ENV`/`ALLOWED_HOSTS` 切换为正式配置并核对 `admin` 凭据文件一致性即可。

19. **GitHub 同步情况及最终提交 SHA 是什么？**
    阿里云服务器当前 Git 远端为 HTTPS 只读模式（未配置交互式/推送凭据，严格遵守不擅自修改 GitHub 凭据权限的要求），因此完整本地提交保留在本地分支 `integration/wmtewi-r13-06-aliyun-final`，**代码部署完整 SHA 为 `42046fb1f4d8629ad2748428a3c9dd524238b794`**，其上叠加脱敏报告提交；**完整 Git 交接包（`git bundle` + `format-patch` + `SHA256SUMS.txt`）已导出至 `/proj/wm/backups/r13-06-aliyun-03/git-handoff/`**，供具备推送权限的 Windows 端只读拉取并推送至远端。

20. **是否保留原有环境、数据及回滚能力？**
    **完整保留**。旧 T09、R12B、R12C、R13-test 容器与数据未受任何触动；R13-06 部署前数据库完整备份（`93,415,853 B`）、旧版 `web-static`、Nginx 配置、容器 inspect 及旧版 Core 镜像 `localhost/inaba-core-r13-06:78de5d9`（`ee7317e029bb`）全部保存在 `/proj/wm/backups/r13-06-aliyun-03/`，可按 `06-ROLLBACK.md` 分钟级回滚。
