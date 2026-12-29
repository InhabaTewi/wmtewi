# WMTEWI R13-03 待验证清单与解除手册

> 本文记录 R13-03 真实联调中所有被阻塞项的精确阻塞原因、解除条件与可直接执行的手册。
> 原则：代码完成 / 离线测试通过 / 真实联调通过 / 验收通过 四者严格分离；真实联调不通过或未执行即标记 `NOT_RUN`，不以 MOCK 冒充 PASS。

## 一、阻塞项总览

| ID | 阻塞项 | 影响验收 | 类别 | 解除主体 |
|---|---|---|---|---|
| B1 | 云端无 R13 测试 Core（生产 `inaba-core` 未含 R13 代码、无 `WEB_POOL_WORKER_ID`） | A / B / C | 云端部署 | 需授权部署 |
| B2 | 当前 VS Code 终端为提升（管理员）会话，Worker 强制非提升 | A / C / E | 本机会话 | 非提升会话 |
| B3 | NapCat（OneBot HTTP）未安装/未运行 | D | 本机依赖 | 安装 + QQ 登录 |

## 二、B1 — 云端 R13 测试 Core（验收 A / B / C）

### 现状证据（2026-12-29 实测）

- Aliyun Podman 容器 `inaba-core`：镜像 `localhost/inaba-core:277fda1`，创建于 2026-10-02，映射 `127.0.0.1:1515->8000`。
- 其环境变量**不含** `WEB_POOL_WORKER_ID`，即 R13-02/R13-03 的 Web→Worker 路由未在云端启用。
- 外部密钥 `LLM_API_KEY` 已配置（仅确认存在性，值不外泄）。

### 解除条件

1. 构建含 R13-02/R13-03 代码的 Core 镜像（来源为当前 `feature/wmtewi-r13-03-integration` 分支）。
2. 以**授权测试身份**在 Aliyun 启动一个测试 Core 容器（**不得**替换/触碰生产 `inaba-core`、`inaba-core-prod-failover` 与 25110 生产端口）。
3. 设置环境：`WEB_POOL_WORKER_ID=r13-web-01`（可选 `WEB_ALLOW_EXTERNAL_ANALYSIS=true` 供 B/C 验收）。
4. 冷启动调优（可选）：`LOCAL_JOB_CLAIM_TIMEOUT_SECONDS=90`、`LOCAL_INFERENCE_TIMEOUT_SECONDS=300`、`LOCAL_WORKER_JOB_LEASE_SECONDS=300`、`LOCAL_WORKER_JOB_TTL_SECONDS=440`。

## 三、B2 — 非提升 Windows Worker（验收 A / C / E）

### 现状证据

- `scripts/gpu_chat_worker.py` 在 `serve()` 中执行：`if current_token_identity()[1]: raise RuntimeError("NON_ELEVATED_WORKER_REQUIRED")`。
- 本次 VS Code 集成终端 `IsAdmin(elevated): True`，无法满足非提升要求。此为项目安全边界，**不应绕过**。

### 解除条件（在非提升 Windows 普通账户会话执行）

```powershell
# 1) 建立到云端 Core 的 SSH 隧道（本地 25115 -> Aliyun 127.0.0.1:1515 -> Core 8000）
ssh -L 25115:127.0.0.1:1515 AliyunServer

# 2) 非提升会话运行 Worker（首次注册需 --bootstrap；已注册后省略）
$py = 'C:\Program Files\WMTEWI\GPUManager\runtime\manager-venv\Scripts\python.exe'
& $py -s -B -m scripts.gpu_chat_worker `
    --core http://127.0.0.1:25115 `
    --worker-id r13-web-01 `
    --bootstrap $env:INABA_WORKER_SERVICE_TOKEN_FILE `
    --idle-seconds 90
```

- `$env:INABA_WORKER_SERVICE_TOKEN_FILE` 为**本机**具私有 ACL 的引导文件路径；不得提交、不得命令行明文。
- 本地凭据按 Core 地址 + Worker ID 隔离，位于 `%LOCALAPPDATA%\WMTEWI-R13-GPU`。
- 每次 Worker ID 仅运行一个消费者；与普通账户 GPU 池锁互斥。

## 四、B3 — NapCat / OneBot（验收 D）

### 现状证据

- 本机无 node/NapCat 进程；仅 `QQ.exe`（监听 `127.0.0.1:4301`）。
- 无 OneBot HTTP 监听端口（3000/3001/6099/5700）。

### 解除条件

1. 安装 NapCat（OneBot v11 HTTP 适配器）并以真实 QQ 账号登录。
2. 配置：
   - `QQ_NAPCAT_API_BASE_URL`（NapCat HTTP 服务地址，如 `http://127.0.0.1:3000`）
   - `QQ_NAPCAT_ACCESS_TOKEN`（出站 Bearer token）
   - `qq_channel_token`（Core 入站 Webhook 鉴权，必须不同于服务令牌）
   - `qq_outbound_enabled=true`
3. 将 NapCat 的事件上报指向 Core Webhook `/channels/qq/onebot/events`。
4. 验证三模式路由走服务端全局 `LLM_PROVIDER_MODE`（`cloud` / `local_worker` / `prefer_local_with_cloud_fallback`）。

## 五、本地模型池（验收 A / C / E 的模型侧）

`configs/gpu-pool-5090.json` 已具备能力（上次池运行 `d785dc0de3ee4cf4ad3d58352ff8db8b` 已成功）：

| 实例 | 模型 | 运行时 | 端口 |
|---|---|---|---|
| `qwen-test` | Qwen3.5-9B F16 GGUF | `D:\AIGC\runtimes\llama.cpp\b11146\llama-server.exe` | 25112 |
| `tts-test` | Qwen3-TTS-12Hz-1.7B-VoiceDesign | `Z:\vscproject\tts` (Python312 venv) | 动态 |

- 模型按需加载/空闲卸载；RTX 5090 32 GiB，预算：Qwen 20480 MiB、TTS 10240 MiB。
- 未梦声线仍为 06T 历史测试参数（正式声线验收留待后续）。

## 六、待验证事项清单（解除阻塞后依次执行）

1. [ ] 非提升会话运行 Worker 并成功注册到云端测试 Core（心跳/队列/显存摘要可见）。
2. [ ] Web（`VITE_API_PROXY_TARGET=http://127.0.0.1:25115`）经云端 Core 发送消息，本地 Qwen 返回真实回复，刷新历史一致。
3. [ ] 长回复（>100 字）触发分段语音，浏览器逐段播放至 `ended`，记录 WAV 采样率/帧数/时长。
4. [ ] `EXTERNAL_ONLY` 真实外部 Provider 回复，记录 provider/model/result，保留未梦人格与已授权记忆，不伪造本地、不泄露密钥。
5. [ ] `HYBRID_AGENT` 真实混合回复，最终回复来自本地，外部分析不附带人格/历史/记忆。
6. [ ] QQ 经 NapCat 收发真实消息，验证三模式路由、人格、历史/记忆、错误/超时。
7. [ ] 跨主机冷加载延迟记录（含启动/调度时间）。
