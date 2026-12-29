# WMTEWI R13-03 云端（Aliyun）交接任务指令

> 本文是交给 **Aliyun 端 Copilot** 直接执行的完整任务指令。
> 目标：在 Aliyun 以授权测试身份构建并运行一个 **含 R13-02/R13-03 代码的测试 Core**，供 Windows 本地 Worker 与 Web/QQ 端到端联调。
> 约束：**不得**修改/替换/停止生产容器（`inaba-core`、`inaba-core-prod-failover` 等）；**不得**启动任何训练任务；**不得**在仓库、命令行、日志中出现真实密钥或明文凭据。

- 分支：`feature/wmtewi-r13-03-integration`
- 交接日期：2026-12-29
- 语言：简体中文

---

## 1. 仓库、分支与提交 SHA

| 项 | 值 |
|---|---|
| 仓库 | `https://github.com/InhabaTewi/wmtewi.git` |
| 开发分支 | `feature/wmtewi-r13-03-integration` |
| HEAD 提交（R13-03 修正后） | `aa491bcb1e64add4e876d2d7c35123bd58297764` |
| R13-03 首次集成提交 | `85e451767940a8ff57c2a03d88442516c1a5ff33` |
| R13-02 基线（回归对比基准） | `df9f20889cd312c1563b0b8df704ad4454fe8455` |

执行前核对：`git rev-parse HEAD` 应等于 `aa491bcb1e64add4e876d2d7c35123bd58297764`（或其后仅含文档/报告的新提交，代码逻辑与此一致）。**不要**在 `main` 上构建；Draft PR 保持不合并。

---

## 2. 测试 Core 所需代码、依赖与构建方式

### 2.1 代码内容（`feature/wmtewi-r13-03-integration` 已提交）

- `apps/control_api/` — FastAPI Core（含 R13 三模式路由、QQ Webhook、Worker 注册/心跳/作业、知识库、审查等）。
- `packages/` — 持久化配置、Provider 池/路由、Schema、服务层。
- `migrations/` — Alembic 迁移；`alembic.ini`。
- `scripts/gpu_chat_worker.py` — Windows 侧 GPU Worker（**在 Windows 本机运行**，不部署到 Aliyun）。
- `configs/` — 本机 GPU 池配置（仅 Windows 用，云端不参与）。

### 2.2 构建方式（仓库内已提交的构建文件）

- 分支内唯一已提交的容器构建文件为 **`Containerfile`**：
  - 基础镜像 `python:3.12-slim`；`WORKDIR /app`；拷贝 `pyproject.toml` / `apps` / `packages` / `migrations` / `alembic.ini`；`pip install --no-cache-dir .`。
  - `EXPOSE 8080`；CMD `uvicorn apps.control_api.main:app --host 0.0.0.0 --port 8080`。
- 构建命令示例（Podman；Aliyun 端使用实际容器工具）：

```bash
git clone https://github.com/InhabaTewi/wmtewi.git && cd wmtewi
git checkout feature/wmtewi-r13-03-integration
git rev-parse HEAD   # 核对 == aa491bcb...
podman build -f Containerfile -t localhost/inaba-core-r13-test:aa491bc .
```

### 2.3 依赖

- Python `>=3.12`；核心依赖（`pyproject.toml` `[project] dependencies`）：`fastapi>=0.115,<1`、`uvicorn[standard]>=0.34,<1`、`SQLAlchemy>=2.0,<3`、`psycopg[binary]>=3.2,<4`、`pydantic-settings>=2.7,<3`、`httpx>=0.28,<1`。
- 数据库：PostgreSQL + `pgvector/pgvector:pg17`（见 `docker-compose.cloud.yml` 的 `postgres` 服务）。

> ⚠️ 端口注意：分支内 `Containerfile` 服务端口为 **8080**；生产 `inaba-core`（`127.0.0.1:1515->8000`）由主工作区另一份 `Dockerfile`（`deploy/Dockerfile.core`，端口 8000）构建，**不在本分支**。测试容器务必以实际构建文件的端口为准，并映射到专用测试宿主机端口（见 §6）。

---

## 3. 必需环境变量、配置项与配置示例

以下环境变量在启动测试 Core 容器时注入（`-e` 或 env 文件）。真实密钥由 Aliyun 侧既有密钥管理系统注入，**示例中一律用占位符，不得提交真实值**。

| 环境变量 | 说明 | 测试 Core 建议值 |
|---|---|---|
| `APP_ENV` | 运行环境 | `production`（或按既有云端规范） |
| `DATABASE_URL` | 生产库连接串（**不得**用开发库 `inaba:inaba@...`） | 指向测试库实例，凭据用占位符注入 |
| `LLM_PROVIDER` | 外部 LLM 提供方 | `openai-compatible` |
| `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` | 外部模型端点与密钥 | 沿用云端已配置值（`LLM_API_KEY` 仅注入，不打印） |
| `EMBEDDING_BASE_URL` / `EMBEDDING_API_KEY` / `EMBEDDING_MODEL` | 嵌入端点与密钥 | 沿用云端已配置值 |
| `EMBEDDING_DIMENSION` | 必须为 `1536`（当前 schema 固定） | `1536` |
| `SERVICE_TOKEN` | 服务令牌（审查/管理通道鉴权） | 云端生成，占位符注入 |
| `WEB_POOL_WORKER_ID` | **启用 Web→Worker 路由**（R13 关键） | `r13-web-01`（见 §4） |
| `WEB_ALLOW_EXTERNAL_ANALYSIS` | 是否允许 `HYBRID_AGENT` 外部分析（验收 B/C） | `true` |
| `QQ_CHAT_MODE` | QQ 显式三模式 | `LOCAL_ONLY` / `EXTERNAL_ONLY` / `HYBRID_AGENT`（默认 `LOCAL_ONLY`） |
| `QQ_ALLOW_EXTERNAL_ANALYSIS` | QQ 混合模式外部分析授权 | `false`（默认） |
| `qq_channel_token`（→ `QQ_CHANNEL_TOKEN`） | QQ 入站 Webhook 鉴权（**≠** `SERVICE_TOKEN`） | 云端生成，占位符注入 |
| `QQ_OUTBOUND_ENABLED` | QQ 出站发送开关 | `true`（验收 D） |
| `QQ_NAPCAT_API_BASE_URL` | NapCat OneBot HTTP 地址（见 §6 方向 3） | 经反向隧道可达地址 |
| `QQ_NAPCAT_ACCESS_TOKEN` | NapCat 出站 Bearer token | 云端生成，占位符注入 |
| `ALLOWED_HOSTS` | 生产需显式主机列表 | 测试 Core 可达主机 |
| `CORS_ORIGINS` | 前端来源 | 测试前端来源 |

- 冷启动调优（可选）：`LOCAL_JOB_CLAIM_TIMEOUT_SECONDS=90`、`LOCAL_INFERENCE_TIMEOUT_SECONDS=300`、`LOCAL_WORKER_JOB_LEASE_SECONDS=300`、`LOCAL_WORKER_JOB_TTL_SECONDS=440`。
- 配置来源：`Settings` 通过 `.env` 或进程环境变量注入（`SettingsConfigDict(env_file=".env", extra="ignore")`），字段名转大写环境变量名（如 `web_pool_worker_id` → `WEB_POOL_WORKER_ID`）。

---

## 4. `WEB_POOL_WORKER_ID` 匹配要求

- `WEB_POOL_WORKER_ID` 是 Core 期望连入的 Worker 标识，取值需满足：`^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`（首字符为字母数字）。
- **必须与 Windows 侧 Worker 启动时的 `--worker-id` 完全一致**（大小写敏感）。建议统一使用 `r13-web-01`。
- Worker 首次注册时，Core 会为 `worker_id` 建立 `WorkerNode` 并签发 `worker_token`（见 §5）；Core 端 `resolve_bound_worker_id` 会校验请求凭证绑定的 worker_id 与注册身份一致，不一致返回 403。
- 每个 worker_id 同时只允许一个消费者；重复注册（`worker_bootstrap_new_only=true`）返回 409。
- 测试 Core 的 `WEB_POOL_WORKER_ID` 只对 Web/QQ 路由生效；生产 `inaba-core` 未设置该项，保持不动。

---

## 5. Windows Worker 注册与通信协议

Worker 运行于 **Windows 本机**（非 Aliyun），仅将 Core 地址指向测试 Core。协议要点（供 Aliyun 端核对防火墙/反代放行）：

| 端点 | 方法 | 鉴权 | 说明 |
|---|---|---|---|
| `/api/workers/register` | POST | 引导服务令牌（`INABA_WORKER_SERVICE_TOKEN_FILE` 内容） | 首次注册，返回 `worker_token` |
| `/api/workers/{worker_id}/heartbeat` | POST | `worker_token`（Bearer） | 周期心跳，携带元数据/显存/状态 |
| `/api/workers` / `/api/workers/{worker_id}` | GET | 服务令牌 | 查询 Worker 列表/详情 |
| `/api/workers/{worker_id}/control-tasks/claim` | POST | `worker_token` | 领取控制任务 |
| `/api/workers/{worker_id}/control-tasks/{task_id}/result` | POST | `worker_token` | 回传控制任务结果 |
| `/health/live` | GET | 匿名 | 存活探针（§2.2 HEALTHCHECK 用） |
| `/health/ready` | GET | 匿名 | 就绪探针 |

- 注册请求体 = `WorkerRegisterRequest`（`worker_id` + `WorkerMetadata`：`capabilities`、`gpu_name`、`vram_*`、`service_version` 等）。
- 心跳间隔由 Core 下发（`heartbeat_interval_seconds = worker_heartbeat_timeout_seconds // 3`，默认 45/3=15s）。
- 作业拉取/结果回传走 `/api/inference/jobs`、`/api/training/jobs` 前缀（`worker_route` 白名单）；Aliyun 端需确保这些路径对 Worker 来源可达且不被 WAF 误拦。
- Worker 凭证按 `Core 地址 + worker_id` 做 sha256 作用域隔离，落盘于本机私有目录（私有 ACL）；**Aliyun 端无需也不得索取该 token 文件**。

---

## 6. SSH 隧道、通信方向与端口

### 6.1 端口约定（统一口径）

| 位置 | 地址 | 含义 |
|---|---|---|
| Aliyun 宿主机 | `127.0.0.1:<R13_TEST_CORE_HOST_PORT>` | 测试 Core 容器发布到宿主机的端口（建议 `25115`，**严禁 1515/25110 生产端口**） |
| Aliyun 测试 Core 容器内 | `0.0.0.0:8080`（按 `Containerfile`） | Core 进程监听端口（生产为 8000，测试以实际构建文件为准） |
| Aliyun 宿主机（生产，禁触） | `127.0.0.1:1515` | 生产 `inaba-core` |
| Windows 本机 | `127.0.0.1:25115` | SSH 本地转发 → 测试 Core |
| Windows 本机 | `127.0.0.1:3000` | NapCat OneBot HTTP |
| Windows 本机 | `127.0.0.1:25112` | llama-server（本地 Qwen） |

### 6.2 通信方向

1. **Windows → Core（Worker / Web）**：Windows 建立 `ssh -L 25115:127.0.0.1:<R13_TEST_CORE_HOST_PORT> AliyunServer`；此处 `127.0.0.1` 是 **Aliyun 宿主机回环**（测试容器发布端口）。Worker `--core http://127.0.0.1:25115`，前端 `VITE_API_PROXY_TARGET=http://127.0.0.1:25115`。
2. **QQ → Core（入站）**：Windows 上 NapCat 将 OneBot 事件 POST 到 Core Webhook `/channels/qq/onebot/events`；Core 在 Aliyun，NapCat 上报地址需指向 Core 可达地址，可用 `ssh -R` 反向隧道或交付方提供可达地址。
3. **Core → QQ（出站）**：Core 调用 `QQ_NAPCAT_API_BASE_URL`；NapCat 在 Windows，Aliyun Core 需经反向隧道（`ssh -R`）触达 `127.0.0.1:3000`，否则该地址对 Core 无效。

> Aliyun 端需开放/确认：测试宿主机端口 `<R13_TEST_CORE_HOST_PORT>` 可被 Windows 出站 SSH 隧道访问；反向隧道端口（NapCat）对 Core 容器可达。

---

## 7. 测试身份、凭据与最小权限

- **测试身份**：使用授权测试账号/密钥，**与生产 `inaba-core` 完全隔离**（独立容器名、独立端口、独立库或独立 schema）。
- **最小权限**：测试 Core 进程以非 root 运行（`Containerfile` 未强制 USER；建议按生产惯例 `useradd inaba` 后 `USER inaba`）；仅授予读写测试库与必要卷的权限。
- **凭据要求**：
  - 所有密钥（`LLM_API_KEY`、`EMBEDDING_API_KEY`、`SERVICE_TOKEN`、`QQ_CHANNEL_TOKEN`、`QQ_NAPCAT_ACCESS_TOKEN`、DB 密码）通过 env 文件/密钥管理注入，**不进入仓库、不进入镜像层、不出现在命令行与日志**。
  - `SERVICE_TOKEN`（审查/管理）与 `qq_channel_token`（QQ 入站 Webhook）**必须不同**。
  - Worker 引导令牌仅存在于 Windows 本机私有文件（`INABA_WORKER_SERVICE_TOKEN_FILE`），Aliyun 侧不保存副本。
- 验证凭据存在性时只确认“存在/缺失”，**不打印值、不打印短哈希之外的任何派生**。

---

## 8. 健康检查、联调步骤与预期结果

### 8.1 启动后健康检查

```bash
curl -fsS http://127.0.0.1:<R13_TEST_CORE_HOST_PORT>/health/live   # 预期 200 {"status":...}
curl -fsS http://127.0.0.1:<R13_TEST_CORE_HOST_PORT>/health/ready  # 预期 200 ready（依赖就绪）
```

### 8.2 联调顺序

1. 构建并运行测试 Core（§2/§3），核对 `git rev-parse HEAD` 与 `/health/ready`。
2. Windows 侧建立隧道并启动 Worker（见《待验证清单》B2 命令），确认 `GET /api/workers` 出现 `r13-web-01` 且心跳正常。
3. 前端经 `VITE_API_PROXY_TARGET=http://127.0.0.1:25115` 发消息，验证本地 Qwen 返回。
4. 按 §9 逐项执行 A–E 验收。

### 8.3 预期结果（成功判据）

- Worker 注册成功、心跳连续、`/api/workers/{id}` 显示 `capabilities` 含 `llm.inference`、`vram_*` 非空、`effective_status != OFFLINE`。
- Web 消息经 Worker 返回本地 Qwen 回复；会话历史可刷新一致。
- `EXTERNAL_ONLY` / `HYBRID_AGENT` 按 §9 判定。

---

## 9. A–E 各项验收操作与判定标准

| 项 | 操作 | 判定标准（PASS） |
|---|---|---|
| A. Core↔Worker↔Qwen↔Web | 前端经测试 Core 发消息 | 本地 Qwen 返回真实回复；历史刷新一致；Worker 心跳/队列/显存摘要可见；无隐式云端回退 |
| B. EXTERNAL_ONLY | 切 `EXTERNAL_ONLY` 发消息 | 真实外部 Provider 返回，保留未梦人格/记忆/知识库约束；记录 provider/model/result；不伪造本地、不泄露密钥 |
| C. HYBRID_AGENT | 开 `WEB_ALLOW_EXTERNAL_ANALYSIS` + 用户勾选 | 最终回复来自本地 Qwen；外部分析仅处理当前问题、不附带人格/历史/记忆 |
| D. QQ 真实聊天 | NapCat 收发真实消息 | 三模式路由正确；人格/历史/记忆生效；错误/超时映射正确；入站/出站双向可达 |
| E. 长文本分段 TTS | 发 >100 字长回复 | 触发分段语音，浏览器逐段顺序播放至 `ended`；记录 WAV 采样率/帧数/时长 |

- **四种状态严格分离**：代码完成 / 离线测试通过 / 真实联调通过 / 最终验收通过。真实联调未执行或不通过即记 `NOT_RUN`/`FAIL`，**不以 MOCK 冒充 PASS**。
- 三模式架构不变：`LOCAL_ONLY` 禁止隐式云端回退；`EXTERNAL_ONLY` 保留人格/记忆/知识库约束；`HYBRID_AGENT` 本地人格模型主导最终表达。

---

## 10. 回滚、停止与清理

- **停止测试 Core**：`podman stop <test-container>` / `podman rm <test-container>`；**不得**触碰生产容器。
- **清理镜像**：`podman rmi localhost/inaba-core-r13-test:aa491bc`（确认无引用后）。
- **清理端口/隧道**：释放 `<R13_TEST_CORE_HOST_PORT>`；Windows 侧 `ssh -L`/`ssh -R` 会话退出即断。
- **清理数据**：删除测试库/schema（如独立创建）；如复用生产库需回滚迁移，务必先在测试库验证迁移可逆。
- **回滚代码**：测试 Core 仅读分支构建产物；删除容器与镜像即可回到生产现状，生产容器/数据不受影响。
- **全程不合并 `main`**；Draft PR 保持；如已产生额外提交，仅推送 `feature/wmtewi-r13-03-integration`。

---

## 交付回传（给 Windows 侧）

完成测试 Core 后回传以下信息（**不含任何密钥值**）：

1. 测试 Core 宿主机地址与 `<R13_TEST_CORE_HOST_PORT>`（实际值）。
2. `git rev-parse HEAD` 输出（核对 SHA）。
3. `/health/ready` 输出与 `GET /api/workers`（空列表亦可）截图文本。
4. `WEB_POOL_WORKER_ID`（预期 `r13-web-01`）、`WEB_ALLOW_EXTERNAL_ANALYSIS`、`QQ_CHAT_MODE`、`QQ_OUTBOUND_ENABLED` 的实际配置值（布尔/枚举，非密钥）。
5. 入站/出站可达性结论：Windows→Core 隧道端口、Core→NapCat 反向隧道端口是否已建立。
