# R13-08 Windows-01 执行摘要

在独立分支 `feature/wmtewi-r13-08-model-routing` 从 R13-07 日常试用基线 `54a43fabcdd2c43838fdd9b1d75e03b6e1a9fec1` 继续开发。新增受管外部模型目录、三模式路由、按范围授权、混合辅助、审计预算和 Web 操作，不替换现有聊天、记忆、知识库和 Worker 架构。

功能开关默认为关闭；开启后，未明确选择外部模式的请求只走本地。验证使用合成数据与隔离环境，不调用付费服务、不占用运行中的 Worker/GPU 锁，不改变试用环境。

实测结果见 [回归记录](./11-REGRESSION.md)、[路由评估](./12-ROUTING-EVALUATION.md)和 [Excel](./WMTEWI-R13-08-WINDOWS-01-RESULT.xlsx)。适用范围与真实联调前置条件见 [部署交接](./14-ALIYUN-HANDOFF.md)。
