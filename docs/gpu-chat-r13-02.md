# R13-02：Web Chat → Core → Windows GPU Worker

本功能默认关闭。只对设置了 `WEB_POOL_WORKER_ID` 的 Core 的用户 Web 会话启用；不修改全局 Provider、现有活动人格、QQ、管理员代理或生产 25110。与 [R13-01](gpu-pool-r13-01.md) 共用普通账户的 GPU 池锁，不能同时运行两个池。

## 接入

1. 在**独立** Core 配置 `WEB_POOL_WORKER_ID=r13-web-01`，使用已有的用户鉴权、已迁移的数据库、活动人格和知识库。Worker 首次注册使用 `INABA_WORKER_SERVICE_TOKEN_FILE` 对应的私有引导文件，不要提交文件或在命令行传明文。Core 仅限开发验证时使用 loopback 和测试身份。外部访问须使用 HTTPS 或已有的受保护隧道。
2. 冷启动较慢时，可在此 Core 设置 `LOCAL_JOB_CLAIM_TIMEOUT_SECONDS=90`、`LOCAL_INFERENCE_TIMEOUT_SECONDS=300`、`LOCAL_WORKER_JOB_LEASE_SECONDS=300`、`LOCAL_WORKER_JOB_TTL_SECONDS=440`。避免在反向代理处使用短于一次冷加载的请求超时。每个 Worker ID 仅运行一个消费者。
3. Windows 普通账户在仓库根目录运行以下命令。示例中 `$env:INABA_WORKER_SERVICE_TOKEN_FILE` 是**本机**具备私有 ACL 的引导文件路径，仅首次注册时传入；已注册后省略 `--bootstrap`。本地凭据按 Core 地址与 Worker ID 隔离，位于 `%LOCALAPPDATA%\WMTEWI-R13-GPU`，不输出到页面。`--max-jobs 3` 可将验收限定为三个作业，默认持续轮询。

```powershell
$py = 'C:\Program Files\WMTEWI\GPUManager\runtime\manager-venv\Scripts\python.exe'
& $py -s -B -m scripts.gpu_chat_worker --core http://127.0.0.1:25115 --worker-id r13-web-01 --bootstrap $env:INABA_WORKER_SERVICE_TOKEN_FILE --idle-seconds 90
```

4. Web 沿用 `apps/web` 的 Vite 配置，令 `VITE_API_PROXY_TARGET=http://127.0.0.1:25115`。登录后在会话中选择模式发送消息，按需点击回复下的“生成语音”。浏览器限制自动播放时可点播放器手动播放。`GET /user/model-runtime` 返回指定 Worker 的心跳状态、队列深度和显存摘要。`POST /user/sessions/{session_id}/messages/{message_id}/speech` 仅朗读本人 Web 会话的助手消息，当前最多 100 字，返回私有 `audio/wav`。音频经已有作业结果传输，沿用作业数据保留策略，不写入聊天正文。未梦声线仍为 06T 历史测试参数。

## 处理边界

- `LOCAL_ONLY` 是多模型 Web 入口的默认值。使用 `ChatService`、`ContextBuilder`、已确认的用户/会话记忆和现有知识检索，冷模型可领取任务，不把登记等同于加载。只有绑定的 Worker 可领取和提交结果。Qwen 生成实际文本，Worker 返回 `AgentResponse.speech`，不生成工具调用或自动确认记忆。本地不可用时失败，不转云端。
- `EXTERNAL_ONLY` 仅使用 Core 路由已有的外部 Provider。`HYBRID_AGENT` 先确认本地可用；只有 Core 打开 `WEB_ALLOW_EXTERNAL_ANALYSIS` 且用户勾选时才将当前问题发给外部分析，不附带人格、历史或私有记忆。分析结果供本地 Qwen 参考，最终回复始终来自本地。未授权时仅本地表达。模式和勾选仅保存在当前页面的各会话内，刷新后默认回到仅本地。
- 检索沿用 `KnowledgeService` 及已有嵌入配置；有知识文档时应配置可用的本地 GTE 与维护门控，空知识库不发嵌入请求。此 Worker 只加载 Qwen 和 TTS，不启动、接管或释放 GTE。
- 复用 Worker 登记、绑定凭据、心跳、`InferenceJob` 队列与超时。单消费者按序领取；等待/加载时继续心跳。推理租约在成功或异常时归还；空闲可卸载实例按 `--idle-seconds` 回收，显存不足按池策略先排空。原管理员任务、全局路由和未启用的客户端保持原行为。

## 2026-12-29 隔离验收

使用本地 FastAPI、独立 SQLite、Vite 和 Chromium；非提升 Worker `r1302-web-31dc`，池批次 `d785dc0de3ee4cf4ad3d58352ff8db8b`。使用仓库 `inaba-1`、一条已确认称呼、另一条未确认的干扰记忆和一个测试文档。知识检索走真实知识库服务和离线测试用 `HashEmbeddingProvider`，**不是**生产 GTE 验收。

- Web 输入：“未梦，请用一句简短的中文，叫我喜欢的称呼，然后告诉我月光书房几点开放。”本地 Qwen 回复：“小竹，月光书房每天下午三点开放。”刷新历史一致。
- 切换混合模式，不允许外部分析。第二次推理实际包含前一轮上下文，回复：“小竹，月光书房下午三点开放。你好呀！”两条 trace 均记录一个记忆 ID、一个知识片段 ID，无外部分析及回退。四条消息重新读取成功。
- 点播第二条回复：HTTP 200；Worker 与浏览器 Blob 字节完全相同，单声道 24 kHz PCM16，89685 帧、179414 字节。Chromium 实际播放至 `ended`，时长 3.736875 秒；未验证物理扬声器。移动端 390px 无横向溢出。
- 两次 Qwen（34/34 层）和 TTS 任务用时 24.625、19.000、39.375 秒（含启动/调度）；每次请求数 1 → 0。显存下降分别为 16011、16027、4793 MiB，GPU PID 均消失。前一次是等待期间空闲卸载，第二次切换至 TTS，最后是限定批次正常退出。25110 持续由原 PID 18664 监听。
- 独立测试未配置外部密钥。外部不可用、本地离线均明确失败；未授权外部分析返回 403，其他用户点播返回 404。授权外部分析与外部成功路径仅用定向测试覆盖。

下一阶段：在有授权的云端测试 Core 验证外部 Provider 和跨主机冷加载延迟、QQ 共用路由、长回复分段语音及正式声线验收。不要将测试库、音频、凭据或本机日志发布至 GitHub。
