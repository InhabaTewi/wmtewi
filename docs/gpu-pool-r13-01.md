# R13-01：单卡多模型 GPU Manager

这是 Worker 侧的本地管理器，不是对原管理员管道的热更新。使用普通 Windows 登录会话和独立测试身份；不得将用户可写的模型目录或本脚本挂到管理员任务。原有固定实例代理、25109、25110 和 18081 不参与调度。不要把生产实例加入测试配置。

## 使用

在项目根目录、普通 PowerShell 下运行。需要现有 Manager Python、GTE 运行时、llama.cpp b11146，以及已安装的 VoiceDesign CUDA 环境。按机器核对 [模型登记表](../configs/gpu-pool-5090.json) 与 [GTE 模板](../configs/gpu-manager-admin-gte.example.json)。模板中的身份目录、密钥、worker_id、claim、端口及模型目录在运行时重新指定，不读取生产密钥。每个运行批次有独立身份。

```powershell
$py = 'C:\Program Files\WMTEWI\GPUManager\runtime\manager-venv\Scripts\python.exe'
& $py -s -B -m scripts.gpu_pool list
& $py -s -B -m scripts.gpu_pool detail qwen-test
& $py -s -B -m scripts.gpu_pool run qwen-test tts-test qwen-test tts-test
& $py -s -B -m scripts.gpu_pool run tts-test --text '你好，今天的模型切换测试完成了。'
& $py -s -B -m scripts.gpu_pool status
& $py -s -B -m scripts.gpu_pool core-status
& $py -s -B -m scripts.gpu_pool vision-plan
```

`run` 按序推理，结束时释放本批次加载的实例。另一终端可执行 `status [实例 ID]`，读原子快照及实时显存；`owner_live=false` 表示历史快照，不代表实例仍在提供服务。输出在 `%LOCALAPPDATA%\WMTEWI-R13-GPU` 下，包含状态、按 run_id 分隔的 `events.jsonl`、私有身份文件、模型日志和 WAV。llama.cpp 的详细日志用于核实 GPU offload，可能包含请求内容；不要发布整个目录。仅在确认不再运行、无需恢复后归档或清理对应批次。

## 调度与 Core 边界

- [MultiModelManager](../apps/local_model_worker/gpu_pool.py) 的 `register` 登记受信任的 Provider 对象，`status` 返回列表或详情，`refresh` 刷新显存，`infer` 在租约内执行。嵌入式调用也可使用 `with pool.lease(instance) as provider`；`finally` 归还租约，包括推理异常。`release` 拒绝忙碌实例。单一用户锁防止重复运行 CLI。
- 单卡、一次只做一项加载或释放。优先级高的请求优先，同级先进先出；排队超时不代表取消已启动的加载。预算按实时空闲 MiB 判断，预留 2048 MiB，并非硬性显存分区。显存不足时仅按低优先级、最久未使用的顺序排空并释放池内可卸载、零租约的实例。`pinned` 不参与自动驱逐。失败不会自动接管或按 PID 清理。`CONSISTENT` 表示本进程已退出、GPU 中不再有该 PID 且同卡总占用下降，差值可能含其他程序的波动。
- `core-status` 返回 `wmtewi.local-gpu.v1`：可用性、是否加载、预算、显存、租约、排队及最近任务，不含启动路径、声线参数和推理正文。它是只读数据契约，不发起云端请求。由 Core 决定 `LOCAL_ONLY` 只使用本地，`EXTERNAL_ONLY` 不申请本地租约，`HYBRID_AGENT` 仅经授权调用外部推理并由本地人格模型最终表达。未接通云端调度或聊天路由。
- LLM 复用现有 `ModelServiceManager` 校验固定 GGUF、GPU、模型别名和 HTTP 探针；使用独立 25112、私有密钥、单槽及 b11146 子模式 stdin 退出协议。TTS 使用私有管道、WAV PCM16、单声道 24 kHz，保留 Desktop 06T 曾用的「因幡未梦v1」历史 ID 和原指令摘要、自动语言、原速，不按重名记录猜测正式声线。GTE 复用原 Manager 的 claim、Supervisor 和操作审计，独立 25111。Lumine2 只生成 SASH 启动计划，校验四个权重分片及 Python；不启动游戏客户端或执行键鼠动作。

## 2026-12-29 RTX 5090 验收

普通令牌，批次 `8d8427284b0446cb8c531f71605f63df`。四次都观测到活跃请求 1 → 0，随后排空，进程退出并从 GPU 清单消失。非提升的另一客户端读到管理器在运行、一个等待任务及三个已成功任务。

|实例|PID|实测输出|释放前 → 后 (MiB)|
|---|---:|---|---:|
|Qwen3.5-9B F16|39300|19 + 23 → 42，34/34 层 offload|24859 → 8856|
|Qwen3-TTS|35948|中文 WAV，62805 帧|13629 → 8867|
|Qwen3.5-9B F16 重载|7580|42，34/34 层 offload|24876 → 8870|
|Qwen3-TTS 重载|17084|中文 WAV，66645 帧|13619 → 8856|

另一次 `df48cf36e8c641e98710f4a070c5cad5` 完成 Qwen → GTE 切换与 1536 维推理。GTE 已 DRAINED，但因一个其他 GPU 进程身份不可观测，严格 RELEASE 返回 `GTE_GPU_RELEASE_BASELINE_UNCONFIRMED`，没有投递 STOP。核对完整归属后通过 Supervisor 重连并**另行**正常退出（退出码 0，14420 → 8856 MiB），未改写失败结果。现已把该检查前移到准入，清单不全时不驱逐其他模型或启动 GTE。原 25110 仍由 PID 18664 监听，历史失败实例未接管。

下一阶段：补全普通权限下可靠的 GTE 显存证据与恢复；验证 Lumine2 启动量化峰值（预算 22528 MiB 加预留当前超过可用量），再测试单帧视觉推理；确认正式声线；接入 Core 持续状态上报与任务下发。当前队列和租约只在进程内维护，不跨崩溃恢复。
