# OneBot 离线验收

已验证的代码路径包括：服务令牌授权、私聊/群聊事件适配、忽略非 message 事件、过滤自身和已知 bot、群聊白名单与 @ 条件、文本段解析、at/reply 结构化出站、OneBot HTTP 业务错误识别，以及重复事件不再推理。

OneBot event ID 包含 bot 与会话域；缺少 message ID 时使用有界回退键。撤回通知可取消未完成事件。NapCat 成功响应需同时满足 HTTP 成功和 OneBot API 成功。

这些是离线测试及服务层测试，不是实际 NapCat 运行时验收。`REAL_NAPCAT_RUNTIME=NOT_RUN`、`REAL_QQ_LOGIN=NOT_RUN`、`REAL_QQ_MESSAGE=NOT_RUN`。
