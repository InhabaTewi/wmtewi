# 事件生命周期与限流

`channel_events` 记录 `PROCESSING`、`GENERATED`、`SENDING`、`SENT`、`FAILED`、`CANCELLED` 和 `DELIVERY_UNKNOWN` 等阶段。SQLite 认领使用 `BEGIN IMMEDIATE`；PostgreSQL 使用 advisory lock。生成完成和开始发送均使用条件状态迁移；撤回在发送认领之前到达时可取消事件。每日及每分钟的用户回复上限在模型调用前检查。

出站确认成功后才标记 `SENT`。对超时、连接异常或不确定响应，不自动重发，避免重复消息；事件保留失败类别和投递目标审计信息。`SENDING` 阶段的重复 webhook 不会再触发模型或第二次发送。外发开关关闭时测试验证 sender 零调用。

限制：当前没有 800–1500ms 消息合并窗口、最大 3 秒等待和最多 5 条聚合，也没有可调的批处理参数或持久化待处理批次。当前事件记录不是完整的可恢复工作队列。
