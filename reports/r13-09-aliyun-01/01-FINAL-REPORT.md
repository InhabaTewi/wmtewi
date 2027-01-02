# R13-09 QQ 集成阶段报告

## R1 增量

- 独立 Web：`http://127.0.0.1:25247/tewi/`；实际 Chromium 登录返回 HTTP 200 并进入「对话」页面。Core 和 Web 构建版本为 `ce4a4dd6af50d1aeb129a91288d00b9e3b3f29a0`；Core 通过 Unix socket 接入 Web，Core、合成契约服务、PostgreSQL 在独立的无互联网出口 Podman 网络中。
- 独立 PostgreSQL 的 `alembic_version` 为 `20270104_0044`。仅初始化合成角色与候选管理员，未导入生产数据。R13-07 的 Core 健康与 Web 均仍返回 HTTP 200。
- 单进程短消息合并已启用（1000 ms 窗口，最长 3000 ms，最多 5 条）。实际候选验证了三条原始 ID 均入库、正文按到达顺序只生成一个用户回合、尾消息重放不触发第二次处理。待合并缓冲区不跨进程或重启恢复。
- 工作簿本轮实际验收：140 `PASS`、0 `FAIL`、60 `NOT_RUN`（私聊 30、群聊 40、去重 20、合并 15、权限 20、分钟限额 15）。契约服务为合成 HTTP 服务，不是 NapCat，且没有真实出站路径；出站账本无 `sent` 记录，合成服务也未收到发送调用。
- 高并发限流首次触发 PostgreSQL 事务锁等待，造成 webhook 超时。Core `14400d6` 已部署：拒绝或跳过去重事件前立即结束事务。实测复跑此前超时及后续并发场景，超额请求返回 HTTP 429，且无写入、推理或发送记录。Web 构建仍是 `ce4a4dd`。
- NapCat 未启动：原项目无可核对的发布，历史官方部署仓库返回 404，历史 GHCR 镜像的匿名拉取令牌请求返回 403，Docker Hub 注册表及认证端点连接超时。未用第三方归档镜像替代，也未关闭 TLS。

以下为上一轮历史记录，不代表 R1 当前结果。

## 结论

状态：`NOT_READY_FOR_QQ_MODEL_INTEGRATION`。R13-09 功能分支基于 `7b4b6542ceec9e0423befe413ca75b0ba8239c89`，分支名为 `feature/wmtewi-r13-09-qq-integration`。本轮没有修改 R13-07/R13-08 运行服务。

已实现 OneBot 消息适配、QQ 安全策略、事件去重及投递状态、QQ/Web 身份绑定、QQ 策略与事件管理 API/UI、受控模拟和对应迁移。保持默认拒绝；真实 QQ 登录、真实消息外发、付费模型调用和生产部署均为 `NOT_RUN`。

## 验证

- Python 全套 `pytest -q`：通过；有项目已有跳过项。
- QQ/R12/控制专项：46 项通过。
- Web Vitest：14 个测试文件、42 项通过；TypeScript 类型检查和生产构建通过。
- Oxlint 完成，报告已有告警；QQ 面板仍有 effect 状态更新告警。
- 全量 Alembic 链在隔离 PostgreSQL/pgvector 17 上升级到 `20270104_0044 (head)`。
- SQLite 历史初始化迁移不兼容：基线迁移执行 PostgreSQL 专用 `CREATE EXTENSION vector`。兼容性回归使用现有表结构建立 0042 基线后成功升级。

## 阻止 READY 的项目

连续短消息合并尚未实现；200 条验收矩阵尚未逐条执行；NapCat 官方部署镜像和 digest 未核实；独立 R13-09 Core/Web/Worker 未部署；真实 Chromium 的安全 R13-09 E2E 未执行；供应商跨模型统一预算和联系人/逐群管理仍需补齐。现有 R13-06 E2E 会操作另一个候选环境和 Worker，因此本轮未运行。

下一步应先完成可持久化的短消息合并与逐群配置，再在隔离候选环境执行矩阵及安全浏览器验收。不得把本报告中的合同/API模拟结果解释为真实 QQ 联调结果。

GitHub push 因当前终端未提供 HTTPS 凭据而失败；本地分支和提交保留，并在 `delivery/` 下提供受基线约束的 bundle、邮件格式 patch 与校验和。
