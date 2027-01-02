# QQ 通道架构

OneBot webhook 在 `apps/control_api/main.py` 接收事件，先检查撤回、绑定命令及 R12 被动审核路径，再按 QQ Runtime Policy 和环境硬上限决定是否进入实时聊天。`packages/channels/qq.py` 将消息映射为 QQ 用户/会话，并由 `QQChannelService` 调用既有 `ChatService` 和 ProviderRouter。

出站经 `QQOutboundSender` 调用 NapCat HTTP API。只确认 OneBot API 成功时将事件标记为 `SENT`；超时或响应不确定时记录 `DELIVERY_UNKNOWN`，不自动重发。R13-09 迁移新增策略、身份绑定和投递审计字段。

群会话键区分群与发送者；消息事件键区分 bot、会话和 OneBot message ID。R12 被动审核继续沿原路径运行，不被实时群聊默认关闭策略误拦截。

当前处理不是持久化的批处理队列。合并窗口、并发跨进程队列和单群完整管理尚未实现，不能宣称完整消息调度或高可用。
