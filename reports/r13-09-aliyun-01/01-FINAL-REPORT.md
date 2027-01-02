# R13-09 QQ 集成阶段报告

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
