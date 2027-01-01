# WMTEWI-R13-06-ALIYUN-03 云端部署结果报告（01-DEPLOYMENT-RESULT）

## 1. 部署摘要

- **任务编号**：`WMTEWI-R13-06-ALIYUN-03`
- **部署环境**：阿里云 R13-06 候选隔离环境（仅触碰 `inaba-core-r13-06`、`/proj/wm/staging/r13-06-cloud/web-static/`；未触碰旧 T09、R13-03 RC2、数据库 schema、Nginx 监听拓扑与 Windows Worker 进程）
- **上游同步基线**：`integration/wmtewi-r13-06-windows-gpu` (`3a771768628dcc05ca0378511732c8825f66642d`)
- **交付工作树与分支**：`/proj/wm/source/r13-06-aliyun-final` on `integration/wmtewi-r13-06-aliyun-final`
- **部署代码提交**：`42046fb`（包含 3 个云端/Web 修复提交：`0ac1583`、`1a7ccf6`、`42046fb`）

## 2. 本次云端代码同步与修复清单

| Commit | 范围 | 修复内容 |
| --- | --- | --- |
| `0ac1583` | Docker 构建上下文 | 完善 `.dockerignore`，排除构建无关目录、测试缓存与临时产物，保障镜像上下文洁净与可复现 |
| `1a7ccf6` | Core 后端 | 1) 消息历史查询统一增加 `created_at ASC, id ASC` 确定性排序，消除同毫秒消息顺序漂移；2) 引入/统一基于心跳有效期的 `effective_status` 解析，修复 `/admin/overview`、`/admin/local-model/workers`、`/admin/local-model/overview`、`/user/model-runtime` 将过期僵尸节点 `rtx5090-01` 误报为在线的问题 |
| `42046fb` | Web 前端 | 1) 修复多段 `SpeechPlayer` 点击「停止语音」后未复位回第 1 段、未阻断异步 `play()` 竞态的问题（重置 `index=0`、`src=urls[0]`、`currentTime=0`、`load()` + 递增 `playbackGen`）；2) 优化在线但未常驻模型时的状态文案，统一展示为 **「待命（按需加载）」** |

## 3. 自动化构建与部署前回归门禁

在构建镜像与上线替换前，全部在独立工作树完成并通过以下门禁：

- **前端类型检查**：`tsc -b` — 通过（0 errors）
- **前端 Lint**：`oxlint` — 通过（0 errors）
- **前端单元测试**：`vitest run` — **12 files / 38 tests 全部通过**（含新增 `SpeechPlayer` 多段停止重置与待命文案单测）
- **前端离线 Playwright 回归**：`e2e/chat-runtime.spec.ts` — **7 / 7 通过**
- **后端测试套件**：全量 `pytest` — **0 failures**（含新增消息确定性排序与心跳超时 Worker 状态测试）

## 4. 部署前备份与当前运行态对照

### 4.1 回滚快照（`/proj/wm/backups/r13-06-aliyun-03/`）

- `inaba_r13_06_pre_deploy.dump`（`93,415,853` bytes，PostgreSQL `inaba_r13_06` 完整备份）
- `web-static-pre-deploy/`（原静态站点完整目录备份）
- `nginx-r13-06.conf`（`4,141` bytes）
- `inaba-core-r13-06-inspect.json`（`14,954` bytes）
- 旧 Core 镜像 `localhost/inaba-core-r13-06:78de5d9`（Image ID `ee7317e029bb`，`221 MB`）保留未删。

### 4.2 当前运行组件

| 组件 | 标识 / 路径 | 版本 / 指纹 | 端口 / 状态 |
| --- | --- | --- | --- |
| Core 容器 | `inaba-core-r13-06` | `localhost/inaba-core-r13-06:42046fb` (ID `6e8f64ff5d84`, `221 MB`) | `127.0.0.1:25216->8080/tcp` (Up) |
| PostgreSQL | `inaba-r13-06-pg` | `localhost/wmtewi-postgres-pgvector:17-v1.0.0` (Alembic `20261225_0040`) | 候选隔离网络 (Up, 未重启/未迁移) |
| Web 静态站点 | `/proj/wm/staging/r13-06-cloud/web-static/` | `commit: 42046fb`, `index-D66g9pTu.js` (`369 KB`), `index-BwTz0iEC.css` (`35 KB`) | 由 Nginx `127.0.0.1:25217` 托管 |
| 候选 Nginx | `/proj/wm/staging/r13-06-cloud/config/nginx-r13-06.conf` | 未变更，代理 `/tewi/auth`, `/tewi/api`, `/tewi/user`, `/tewi/admin`, `/tewi/me` 到 `25216` | `127.0.0.1:25217` (Up) |
| Windows GPU Worker | `r13-06-web-01` | `wmtewi.gpu-pool.v1`, `NVIDIA GeForce RTX 5090` (`32607 MiB`) | `ONLINE`（自动重连，未重启） |

## 5. 上线后即时探针验证

- `GET http://127.0.0.1:25216/health/ready` → HTTP `200`：
  ```json
  {"status":"ready","database":"ok","persona":"ok","local_llm":"ok","external_llm":"not_configured","embedding":"not_configured","worker_pool":"ok","tts":"ok","graph_memory":"not_configured"}
  ```
- `GET http://127.0.0.1:25217/tewi/` → HTTP `200`
- `GET http://127.0.0.1:25217/` → HTTP `404`（符合隔离路径策略）
- **核心隔离配置核验**：`ENABLE_DEV_AUTH=false`、`WEB_ALLOW_EXTERNAL_ANALYSIS=false`、`QQ_OUTBOUND_ENABLED=false`、`QQ_ALLOW_EXTERNAL_ANALYSIS=false`、`QQ_CHAT_MODE=LOCAL_ONLY`、`WEB_POOL_WORKER_ID=r13-06-web-01`。
- **其他隔离环境核验**：`podman ps` 确认旧 T09（`wmtewi-core-write-stage` 等）、R12B/R12C、R13-test（`inaba-core-r13-test`）等所有无关容器均保持原运行态未受影响。
