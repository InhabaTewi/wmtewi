# 事件生命周期与限流

`channel_events` 记录 `PROCESSING`、`GENERATED`、`SENDING`、`SENT`、`FAILED`、`CANCELLED` 和 `DELIVERY_UNKNOWN` 等阶段。SQLite 认领使用 `BEGIN IMMEDIATE`；PostgreSQL 使用 advisory lock。生成完成和开始发送均使用条件状态迁移；撤回在发送认领之前到达时可取消事件。每日及每分钟的用户回复上限在模型调用前检查。

出站确认成功后才标记 `SENT`。对超时、连接异常或不确定响应，不自动重发，避免重复消息；事件保留失败类别和投递目标审计信息。`SENDING` 阶段的重复 webhook 不会再触发模型或第二次发送。外发开关关闭时测试验证 sender 零调用。

R1 支持环境配置短消息合并，独立候选使用 1000ms 窗口、3000ms 最长等待、最多 5 条；按 bot、会话和发送者隔离，合并后保留原事件 ID。超过 256 字符直接处理。尚无 Web 调参界面，待合并批次不能跨进程共享或在重启后恢复。
