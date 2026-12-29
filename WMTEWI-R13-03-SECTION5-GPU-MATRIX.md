# WMTEWI R13-03 第五节 — GPU 调度矩阵实测报告

- 分支：`fix/wmtewi-r13-03-runtime-stability` @ `471d89e`
- 环境：NVIDIA GeForce RTX 5090，32607 MiB 总显存，驱动 581.29；池保留 reserve=2048 MiB
- 模型：qwen-test（LLM，llama.cpp，F16 GGUF，ctx_size 4096，max_tokens 2048，budget 20480 MiB）、tts-test（Qwen3-TTS，budget 5120 MiB）
- 数据来源：`r13_03_gpu_matrix.result.json`（A–J）、`r13_03_gpu_soak.result.json`（K）

## 一、测试目的

验证 GPU 模型池在 5090 单卡上的真实调度行为：单模型加载、双模型共存、串行/并发任务、长文本、多轮对话、卸载/重载、抢占回收、预算拒绝与长时稳定运行。

## 二、矩阵实测结果（A–J）

基线：total 32607 / used 8613 / free 23489，reserve 2048。

| 项 | 场景 | 关键结果 |
|----|------|----------|
| A | LLM 单独加载 | 加载 18.935s；used 24666 / free 7436；TTFT 0.402s；tok/s 7.16；ctx 4096；F16 |
| B | TTS 单独加载 | 加载 7.804s；used 13434 / free 18668；util 30%；4.377s 音频合成 9.856s（RTF 0.444）；24kHz mono |
| C | LLM+TTS 共存 | 均 READY；used 29254 / free 2848；util 68% |
| D | LLM 后 TTS（串行） | LLM tok/s 67.05（217 token，3.236s）；TTS 5.824s（RTF 0.491）；总 9.06s |
| E | 并发（LLM+TTS 同时） | TTS 被串行化，等待 32.675s；concurrent_total 32.676s；两者均 READY |
| F | 长文本 + 3 段 TTS | LLM 3.226s（67.26 tok/s）；3 段 TTS RTF 0.757/0.766/0.762；总 12.168s |
| G | 多轮对话 | LLM 回答“你叫**小明**”；tok/s 13.44；TTFT 0.382s |
| H | 卸载/重载 | 两者均 SUSPENDED；qwen 重载 19.204s |
| I | 切换/回收 | tts→qwen 抢占（tts SUSPENDED，qwen READY，Δ4689 MiB 与预算一致） |
| J | 预算拒绝 | `REJECTED:RuntimeError:GPU_BUDGET_IMPOSSIBLE`；oom=false |

峰值显存：D 项 used 29458 / free 2644；最终 Δ −13 MiB；全程 oom_any=false；pool_run_id `fb7f9c48b5ac4ee7bd2b49a172923ea7`。

## 三、结论（与第六节策略一致）

- 双模型可安全共存（C：used 29254 < 32607−2048 reserve，余 2848 MiB 余量）。
- 并发任务被正确串行化（E），未出现显存超配或 OOM。
- 抢占回收语义正确（I：Δ 4689 MiB 与预算一致）。
- 预算不足时正确拒绝且不触发 OOM（J）。
- 推荐策略见 `WMTEWI-R13-03-SECTION6-GPU-RESIDENCY-STRATEGY.md`：LLM 常驻 + TTS 按需 + 保持可回收。

## 四、长时稳定运行（K：30 分钟 soak）

- 场景：qwen-test 常驻 + 每 5s 循环生成（固定短问句），持续 1800s。
- 迭代总数：**330**（全程无异常退出 `abnormal_exit=false`，无 OOM `oom_any=false`）。
- 结束状态：qwen-test 仍 **READY**，正常释放回收。
- 生成速度：tok/s 最小 6.36 / 平均 7.63 / 最大 8.39；每次 completion_tokens=3，`finish_reason` 恒为 `stop`。
- 显存：free_mib 最小 7405 / 平均 7427.9 / 最大 7439；最终 used 8593 / free 23509，Δ **−20 MiB**（相对基线无泄漏）。
- 峰值显存：used 24697 MiB（iteration_176，首个 lease 加载后）。
- 结论：30 分钟连续生成稳定，无显存泄漏、无崩溃、无异常结束，支撑“LLM 常驻 + TTS 按需”策略。
