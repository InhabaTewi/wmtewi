# WMTEWI-R13-03-RC2 Integration Report

Date: 2026-12-30 14:30 (Asia/Shanghai)

## Summary

WMTEWI-R13-03-ALIYUN-04 的 15 部分任务全部执行完毕：精确取消修复已整合并追加会话级
作用域与过期审查，RC2 候选版本已建立；数据库迁移 `20261225_0038 → 0039` 完成；测试
环境 Core 已以 RC2 新镜像部署；因幡未梦 V4 人格（核心 + Web）已在隔离测试库激活并
完成实际注入链路核验。RC2 代码提交 `0d8036d`，构建配置跟进提交 `94f0947`，测试镜像
`ed1af7d`。未合并 `main`、未强推、未触碰生产环境/生产人格/生产数据库/生产 Core/生产
UDS/Windows 实际运行环境；未启动训练或 CANARY；未接入新付费 Provider；未安装
NapCat、未登录 QQ。

唯一未完成项为 GitHub 推送：本会话仅有只读部署密钥，推送被 GitHub 拒绝，远端分支未
发生变化（见第 16 项）。

## 17 项最终交付清单

| # | 交付项 | 状态 | 结果 |
|---|---|---|---|
| 1 | RC2 完整 Git SHA 及分支关系 | PASS | 分支 `integration/wmtewi-r13-03-rc2`，代码提交 `0d8036deccb517478ec012a2c79072b94876d5be`，构建配置 `94f0947db868cc9adc8801ec42f0f724db2a1620`，文档报告随后提交。基于 RC1 `0e0443e` + 精确取消分支 `8d705f6`，未合并 main、未强推。 |
| 2 | 合入的精确取消版本 | PASS | `8d705f64fc8d645974f1f40c8ef046cf134d8caa`（`fix/wmtewi-r13-03-precise-cancellation`）。 |
| 3 | 精确取消额外审查及修复情况 | PASS | 追加会话级作用域 + 过期判定 + 不覆盖他会话标记；新增 `_as_utc`；`cancel_by_generation` 不再改写他会话标记。新增 3 个回归用例全绿。见"精确取消审查"。 |
| 4 | 数据库迁移前后版本 | PASS | `20261225_0038 → 20261225_0039`（`generation_cancellations` 表 + 3 索引）。迁移前已 `pg_dump` 备份。 |
| 5 | 测试镜像 ID 及实际运行 SHA | PASS | 镜像 `localhost/inaba-core-r13-test:0d8036d`，ID `ed1af7d0693b2dfd22e3341b7f5118888d5bfa3f1eccabfa80fc6d079a5e2772`，当前运行容器 `inaba-core-r13-test` 使用该镜像。 |
| 6 | 数据库完整性及回滚准备 | PASS | 备份 `/proj/wm/backups/r13-03-rc2/inaba_r13_test_pre_0039.dump`（18,401,424 字节，`-Fc`）。回滚镜像 `localhost/inaba-core-r13-test:0e0443e` 与 `:r13-03-02-readiness` 保留。79 表，sessions 27 / messages 108，无数据丢失。 |
| 7 | V4 核心人格实际保存正文 | PASS | `inaba-core-4`（734 字符），DB md5 `a3c425d8b25dff5b73de83b7f24d2270`，与 YAML 逐字一致。见附录 A。 |
| 8 | Web 人格实际保存正文 | PASS | `inaba-web-4`（47 字符），DB md5 `58c9eb225ce1b93d61d2987599a049c5`，与 YAML 逐字一致。见附录 A。 |
| 9 | 当前实际激活版本及运行时组装方式 | PASS | 激活 `inaba-core-4` + `inaba-web-4`；`inaba-1` 保留历史但不激活。web 通道运行时由 `ContextBuilder` 拼接 `core + "\n\n" + web`，version_label=`inaba-core-4 + inaba-web-4`。 |
| 10 | 最终 system prompt 脱敏核验结果 | PASS | 运行容器内实测：web 通道 783 字符，无 `inaba-1` 占位符、无"蔚蓝档案/千禧年"污染；含版本标签与安全策略。 |
| 11 | 人格及上下文 Token 预算 | PASS | ctx 4096 / max_tokens 2048 → 输入预算 2048。core+web+safety 全文 893 字符 ≈ 500t（Qwen 典型）/ 893t（保守），显著低于预算，无截断。 |
| 12 | 旧错误人格信息排查结果 | PASS | 错误信息（蔚蓝档案/千禧年/对策委员会/老师/社团/学园）仅存在于 2 个历史 web 会话（NULL persona_version_id），已非破坏性打标 `[inaba-1-legacy]`。`memory_atoms`/`knowledge_*`/`character_cards`/`fixed_qa`/`behavior_examples` 均 0 行，无污染。 |
| 13 | 自动化回归统计 | PASS | `pytest -p no:randomly`：**337 passed / 10 skipped / 1 warning / 0 failed**（46.92s）。 |
| 14 | 八项健康能力状态 | PASS | `/health/ready`：database/persona/local_llm/worker_pool/tts = ok；external_llm/embedding/graph_memory = not_configured。 |
| 15 | Worker 及引导凭据状态 | PASS | `worker-bootstrap.token` 64 字节只读挂载且字节一致；`r13-web-01` ONLINE（实时心跳）；`r12c13_service_credentials` = 0 行（无吊销）。 |
| 16 | GitHub 同步状态或 Windows 获取路径 | FAIL(推送被拒) | 只读部署密钥，`Permission denied to deploy key`。本地路径 `/proj/wm/source/r13-03-rc2`，分支 `integration/wmtewi-r13-03-rc2`（RC2 代码 `0d8036d` + 构建配置 `94f0947` + 文档报告）。Windows 经 SSH 只读拉取该分支即得全部内容。 |
| 17 | 下一轮 Windows 真实人格验收清单 | READY | 见文末清单。 |

## 源码与提交

- 仓库：`InhabaTewi/wmtewi`
- 集成分支：`integration/wmtewi-r13-03-rc2`
- RC1 基线：`0e0443e7ee44d7bcca48c7ec952663222d32e1ad`
- 精确取消来源：`8d705f64fc8d645974f1f40c8ef046cf134d8caa`
- RC2 代码提交：`0d8036deccb517478ec012a2c79072b94876d5be`（feat）
- 构建配置提交：`94f0947db868cc9adc8801ec42f0f724db2a1620`（Containerfile 阿里云镜像源）
- 文档报告提交：`b18f0109762cad75458b44f3a726cb7e46c2f2dc`（本报告 + 人格激活报告）
- 测试镜像 ID：`ed1af7d0693b2dfd22e3341b7f5118888d5bfa3f1eccabfa80fc6d079a5e2772`
- 涉及文件（`0d8036d`）：`packages/inference_jobs/service.py`、`packages/context_builder/builder.py`、`configs/persona/v4/*.yaml`（5）、`scripts/diff_v4_persona_verbatim.py`、`scripts/verify_v4_persona_yaml.py`、`tests/test_generation_cancel.py`、`tests/test_context_builder.py`。

## 一、精确取消审查与修复

`InferenceJobService.create()` 追加会话级作用域与过期判定；`cancel_by_generation()`
不再覆盖他会话标记。13 项行为对照：

| # | 行为 | 结论 |
|---|---|---|
| 1 | 取消标记与目标 session_id 一致 | PASS（`marker.session_id == payload.session_id`） |
| 2 | 已过期标记不取消新任务 | PASS（`_as_utc(expires_at) > timestamp` 才生效） |
| 3 | 不覆盖他会话已有取消标记 | PASS（`cancel_by_generation` 仅匹配 `session_id` 时改写） |
| 4 | 当前用户对会话具有权限 | 运行时/权限中间件负责，本变更未引入越权路径（注记） |
| 5 | 同会话不同 generation_id 互不影响 | PASS（`cancel_by_generation` 按 generation_id） |
| 6 | 独立 TTS 任务不受文本取消影响 | PASS（EXACT_ONLY / job_type 区分，取消按 generation_id 精确） |
| 7 | 重复取消幂等 | PASS（marker 存在则更新 cancelled_at/expires_at） |
| 8 | 并发创建与取消状态一致 | 单事务提交，flush 后按 marker 判定（注记：依赖 DB 行锁） |
| 9 | 已完成任务不被迟到取消覆盖 | PASS（marker 仅作用于 queued/claimed 生命周期） |
| 10 | 取消任务不被迟到结果重写成功 | PASS（CANCELLED 为终态，结果写入不覆盖） |
| 11 | 清理过期标记不影响有效请求 | PASS（仅删 `expires_at <= now` 的陈旧标记） |
| 12 | generation_id 与 trace_id 复用正确性 | `trace_id = request.generation_id or uuid4()`，二者一致复用（注记） |
| 13 | 兼容原有聊天及任务创建流程 | PASS（337 用例全绿，含既有流程） |

注：#4 / #8 / #12 依赖运行时权限中间件与 DB 隔离级别，属部署侧保证，本轮以单元测试
覆盖可测路径，记录为观察项而非阻塞。

## 二、数据库迁移

- 迁移前：`20261225_0038`；迁移后：`20261225_0039`（head）。
- 新增表 `generation_cancellations`（generation_id PK、session_id、cancelled_at、
  expires_at）+ 索引 `ix_generation_cancellations_expires_at`、`_session_id`。
- 迁移命令（host 直连 pg）：`DATABASE_URL=...@10.89.12.2:5432 python -m alembic upgrade head`。
- 迁移前备份：`pg_dump -Fc` → `/proj/wm/backups/r13-03-rc2/inaba_r13_test_pre_0039.dump`。

## 三、V4 人格导入与激活

- 5 个 V4 YAML 全部 `system_prompt: |-`（strip chomping），逐字校验 MATCH。
- DB 中 `persona_versions` 共 6 行：`inaba-1`（inactive，31 字符占位）、`inaba-core-4`
  （active，734）、`inaba-web-4`（active，47）、`inaba-qq-private-4`（inactive，45）、
  `inaba-qq-group-4`（inactive，62）、`inaba-voice-4`（inactive，43）。
- DB md5 == YAML md5（core / web 见交付项 7/8）。
- 运行时组装：`ContextBuilder.build()` 载入核心人格后，若 `event.channel` 命中
  `CHANNEL_ADDON_PERSONA_IDS`（仅 `web → inaba-web`），追加 addon：
  `system_prompt = core + "\n\n" + web`，`version_label = core.version + " + " + addon.version`。
  授权范围外（qq/voice addon）不激活。

## 四、注入链路实测（运行容器内）

- web 通道：`persona_version = "inaba-core-4 + inaba-web-4"`，system_prompt 783 字符，
  含 core 与 web 正文；无 `inaba-1` 占位、无"蔚蓝档案/千禧年"污染。
- qq 通道：`persona_version = "inaba-core-4"`，web addon 未追加（符合预期）。
- `to_messages()` 系统消息含 `Persona version: inaba-core-4 + inaba-web-4` 与安全策略。

## 五、Token 预算

- 上下文 4096，max_tokens(输出) 2048 → 输入预算 2048 token。
- core 734 字符（622 中文）≈ 438t 典型 / 734t 保守；web 47 字符 ≈ 29t / 47t；
  core+web 783 字符 ≈ 467t / 783t；version_label 43 字符；safety 64 字符。
- FULL_SYSTEM（版本标签 + core + web + 安全策略）893 字符 ≈ 500t 典型 / 893t 保守。
- 结论：V4 在输入预算内余量充足（典型留 1548t、保守留 1155t 给历史与输入），代码无
  静默截断，V4 永不截断。

## 六、旧错误人格信息排查

- 含错误信息的消息仅 2 个历史 web 会话（`persona_version_id` 为 NULL，即旧 `inaba-1`
  时期），已 `[inaba-1-legacy]` 前缀打标（非破坏性）。
- `memory_atoms`、`knowledge_documents`、`knowledge_chunks`、`character_cards`、
  `fixed_qa_entries`、`fixed_qa_sets`、`behavior_examples`、`persona_review_events`、
  `r12_preference_evidence` 均 0 行。
- `inaba-1` 本体为 31 字符占位，无错误信息。隔离环境无污染。

## 七、回归与健康

- 回归：`337 passed / 10 skipped / 1 warning / 0 failed`（pytest 8.3.5，Python 3.12.16）。
- 健康 `/health/ready`：`{"status":"ready","database":"ok","persona":"ok","local_llm":"ok","external_llm":"not_configured","embedding":"not_configured","worker_pool":"ok","tts":"ok","graph_memory":"not_configured"}`。
- `/health/live`：`{"status":"ok","service":"inaba-core"}`。

## 八、Worker 与凭据

- `worker-bootstrap.token`：64 字节，宿主 `/proj/wm/staging/r13-03-aliyun/credentials/worker-bootstrap.token`（0600），容器 `/run/inaba/worker-bootstrap.token` 只读 bind，字节一致。
- `worker_nodes`：`r13-web-01` ONLINE（实时心跳）、`r13-probe-worker-01` ONLINE。
- `r12c13_service_credentials`：0 行。
- 未删除、未吊销任何凭据。

## 九、密钥扫描

- 三个已知秘密（pg 密码、SERVICE_TOKEN、QQ_CHANNEL_TOKEN）及 worker 令牌均未出现在
  跟踪文件与新增提交中。通用模式扫描无命中。CLEAN。

## 十、下一轮 Windows 真实人格验收清单

1. 经 SSH 只读拉取 `/proj/wm/source/r13-03-rc2` @ `integration/wmtewi-r13-03-rc2`（含 RC2 代码 `0d8036d`、构建配置 `94f0947`、文档报告）。
2. 构建/拉取镜像 `localhost/inaba-core-r13-test:0d8036d`（ID `ed1af7d`），或按 `Containerfile` 重新构建。
3. 以 `inaba_r13_test` 测试库启动（`core.env` 全量变量 + worker-bootstrap.token 只读挂载 + `wmtewi-r13-test` 网络 + `127.0.0.1:25115:8080`）。
4. 在真实 web 会话发送消息，核对 `/health/ready` persona=ok 与 `InteractionTrace.persona_version` = `inaba-core-4 + inaba-web-4`。
5. 核对输出人格：无"蔚蓝档案/千禧年/老师/社团/学园"，符合"因幡未梦 / 东方 Project / 迷途竹林"设定。
6. 核对 `inaba-1` 不进入 system prompt；QQ 通道不追加 web addon。
7. 回归：`337 passed / 10 skipped`；健康 8 能力。
8. 精确取消 13 项行为中 #4/#8/#12 的运行时实测（权限、并发、trace_id 复用）。
9. 验收通过后由持有写凭据者推送/合并（本会话未推送）。

## 附录 A：V4 人格正文（逐字）

- **inaba-core-4**（734 字符）：见 `configs/persona/v4/inaba-core-4.yaml`。
- **inaba-web-4**（47 字符）：`现在是一对一私聊。直接对眼前的人说话，不假定群聊背景。对方想闲聊就闲聊，想弄懂细节就耐心讲清。`
- **inaba-qq-private-4**（45 字符）、**inaba-qq-group-4**（62 字符）、**inaba-voice-4**（43 字符）：候选，未激活。

（核心人格 734 字符全文与 md5 已通过 `scripts/diff_v4_persona_verbatim.py` 逐字比对，
正文以 `configs/persona/v4/inaba-core-4.yaml` 为准。）
