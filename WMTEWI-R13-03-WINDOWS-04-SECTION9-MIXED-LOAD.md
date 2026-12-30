# WMTEWI R13-03-WINDOWS-04 第九节：补充长负载稳定性测试报告

## 1. 结论（先行）

**本节混合负载测试未能执行，原因是被 LLM 显存准入预算阻断。** 这不是测试脚本或产品缺陷，
而是 GPU 显存预算与当前桌面环境占用之间的客观冲突。详细证据与解除条件见 §2~§4。

- **LLM 文本生成**：⚠️ 阻塞（无法加载模型）。
- **TTS 语音合成**：✅ 可加载（预算 5120 + reserve 2048 = 7168 MiB ≪ 当前可用 21855 MiB）。
- **30 分钟混合负载**：❌ 未执行（混合负载以 LLM 文本生成为核心，LLM 无法加载即无法构成混合负载）。

## 2. 阻塞证据（真实测量）

| 项目 | 数值 | 来源 |
|---|---|---|
| GPU 总显存 | 32607 MiB | `nvidia-smi` |
| 当前已用 | 10247 MiB | `nvidia-smi` |
| 当前可用 | 21855 MiB | `nvidia-smi` |
| LLM 准入所需 `budget_mib + reserve` | 20480 + 2048 = **22528 MiB** | `configs/gpu-pool-5090.json` + `gpu_pool.py::_admit()` |
| 缺口 | **673 MiB**（21855 < 22528） | 计算 |
| 可驱逐受害者 | 无（qwen-test、tts-test 均已 `SUSPENDED`） | worker 状态 |

已用 10247 MiB 全部来自**用户桌面程序**（Chrome / Edge / VS Code / WPS / AweSun 远控 /
NVIDIA App / AMD Radeon Software / Windows Shell 组件），无任何模型进程占用。该桌面基线
在会话期间由约 9361 MiB 漂移至 10247 MiB（约 +886 MiB），正是这 +886 MiB 的漂移吞掉了
LLM 首次加载时仅 213 MiB 的富余。

## 3. 根因

`gpu_pool.py::_admit()` 的准入判定为：

```
needed = slot.spec.budget_mib + self.reserve   # qwen-test: 20480 + 2048 = 22528
if needed <= free_mib: 准入
elif needed > total_mib: 抛 GPU_BUDGET_IMPOSSIBLE
else: 尝试驱逐 victim；无 victim 则 return False → lease 60s 超时
```

LLM 实际占用约 16000 MiB（历史释放 delta 16093），而 `budget_mib = 20480` 过度预留约 4.4 GB；
`reserve = 2048` 为全局安全预算。二者相加（22528）在当前桌面占用下无法满足，且无
`READY + 非 active + evictable` 的可驱逐模型，故 `_admit()` 返回 False，`lease()` 轮询至
60 秒超时（`TimeoutError("GPU_QUEUE_TIMEOUT")`）。

该问题与第五节操作 15「停止生成后新消息失败」为同一根因（GPU 池 LLM 重载失败），
已一并在第五节 §9 记录。

## 4. 解除条件

在**不违反约束**（不得绕过显存安全预算、不得终止用户其他程序）的前提下，混合负载测试需满足
以下任一条件：

1. **用户主动关闭部分桌面 GPU 应用**，释放 ≥ 673 MiB 显存（例如关闭一个 Chrome 标签页、WPS、
   或 AweSun 远控），使 `free_mib ≥ 22528`。这是本轮可立即执行的解除方式，但需用户配合，
   我不能替用户终止程序。
2. **独立任务收敛预算**：将 `qwen-test.budget_mib` 从 20480 收敛到与实际占用（约 16000）相符的
   值，并复核 `reserve`。这属于「GPU 调度架构大规模优化」，按指令留待独立任务处理，本轮不动。

## 5. 已可执行但未单独执行的部分

- **TTS 负载**：TTS 可正常加载（7168 MiB ≪ 21855 MiB），理论上可做 TTS 专项稳定测试并采集
  `TTS首段延迟 / 音频时长 / RTF`。但本节要求的是「混合负载」（文本生成 + 语音合成交织），
  仅跑 TTS 无法满足「普通短回答 / 中等长度回答 / 较长文本回答 / 连续多轮上下文 / 文本生成后
  语音合成」等核心项，故未单独执行，避免产生「看似完成、实则缺 LLM」的误导性结果。
- 待 LLM 解除阻塞后，应按指令完整执行 ≥30 分钟混合负载，并统计：
  请求成功率、异常数量、实际输出 Token 分布、首 Token 延迟 P50/P95、持续生成速度、平均响应耗时、
  峰值显存、显存长期变化、TTS 首段延迟、音频时长、RTF、模型重载次数、GPU 池等待时间。
  （RTF 统一定义：合成耗时 ÷ 音频时长。）

## 6. 对最终交付项 #11 的影响

交付项 #11「混合负载 30 分钟测试结果」状态为 **阻塞（Blocked）**，根因与解除条件如上。
将在第十节最终交付报告中同步该阻塞状态与后续配合事项（交付项 #12：下一轮阿里云需部署配合事项）。
