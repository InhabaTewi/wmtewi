# Worker 和 GPU 边界

已通过独立正向 SSH 校验候选 Core/Web 版本。实际状态：`WORKER_BINDING=NOT_CONFIGURED`，独立 bootstrap 未在受保护交接中提供。启动在创建本地 GPU 进程前拒绝未绑定候选。

现有池由 `r13-07-web-01` 持有：认证心跳 ONLINE，提供 `llm.inference,tts`。状态采样显示 Qwen suspended、TTS registered；不可当作模型推理 ready。GPU 样本为总量 32607 MiB、使用 3999 MiB、剩余 28103 MiB，不是本轮 R13-08 负载峰值。

保留单池。一个 `PoolWorker` 的领取、结果、取消和租约绑定同一 Core 客户端，不做临时多 Core 混用。正式切换仅在目标已准备好、核验源身份及无运行/排队/恢复任务、可恢复后通过原控制工具排空。R13-08 本轮未注册、未接管锁；R13-07 未停止。
