# Windows-03 · 13-REMAINING-ISSUES

1. 当前 `PERSONAL_GTE_ENABLED=false`、`PERSONAL_BACKGROUND_WORK_ENABLED=false`；未发现可以无猜测受控重建 Core 的正式候选部署定义，未擅改运行配置。
2. 正式持久化提取、向量索引、恢复后的语义、A/B 已索引数据隔离和 900 秒验证仍需复测。默认人格手工记忆回读已修，未部署。
3. 历史全 GPU Qwen HTTP 503 根因未知。保留本轮 bootstrap 鉴权失败、旧 Web 504、5s 领取窗口到期及 5,530 字符输入 409。不要将 503 全归因于 GPU 资源。
4. 即使候选问答和语音可用，也不应把此结果宣称为长期记忆/知识库可正式日用。
