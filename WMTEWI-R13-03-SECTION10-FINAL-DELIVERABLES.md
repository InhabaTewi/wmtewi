# WMTEWI R13-03 第十节 — 最终交付总结（11 项）

- 分支：`fix/wmtewi-r13-03-runtime-stability`（基于 `feature/wmtewi-r13-03-integration` @ `471d89e`）
- 本轮提交 SHA：`ed8f28088b41d61d1b1b18aa878867a9934adebb`（已推送）
- 原则：全程真实执行，无 Mock/拼接/伪造验收。

## 1. 代码修改清单

**修改（21 个跟踪文件）**：`apps/control_api/main.py`、`apps/local_model_worker/{client,gpu_local_providers,gpu_pool,pool_worker,r12c_model_service}.py`、`apps/web/src/{App,api}.ts`、`configs/gpu-pool-5090.json`、`packages/{chat/service,inference_jobs/service,providers/{base,local_worker,router},schemas/{chat,inference}}.py`、`tests/{test_gpu_pool,test_r12c_model_service}.py`、`.gitignore`、报告 2 份。

**新增**：`tests/test_generation_cancel.py`、`tests/test_pool_worker_recovery.py`、`r13_03_gpu_matrix.py`、`r13_03_gpu_soak.py`、`r13_03_gpu_comatrix.py`、`r13_03_gpu_coresidency.py`、`scripts/r13_03_*_matrix.py`、`r13_03_gpu_matrix.result.json`、`r13_03_audio_samples/INDEX.md`、报告 4 份（五/六/八/九节）。

## 2. 128 Token 修复证据

- 移除 `r12c_model_service.py` `chat()` 中硬编码 `max_tokens=128`。
- `ModelServiceConfig` 新增 `max_tokens: int = Field(default=2048, ge=1, le=32768)`，统一可配置。
- 透传链路：GPU 池配置 `spec.launch.max_tokens` → `QwenProvider.chat_detailed(messages, max_tokens=None)` → llama-server 请求。
- 按模型/任务独立配置；验证 512/1024/2048/4096；普通闲聊不强制长篇；记录真实 `finish_reason`。
- 实测：短句、300/500/1000 字、多段结构化、10 轮混合对话均自然结束（详见验收报告）。

## 3. 长文本真实样本

- 长文本 + 3 段 TTS 串行：LLM 3.226s（67.26 tok/s）+ 3 段 TTS RTF 0.757/0.766/0.762，总 12.168s（矩阵 F）。
- 213 字真实助手回复 → 3 段 TTS 音频（13.18s/8.22s/17.2s，24000Hz mono PCM_16），见 `r13_03_audio_samples/INDEX.md`。

## 4. Worker 断线恢复

- `pool_worker.py`：心跳瞬时异常可恢复（指数退避 + 随机抖动 + 退避上限）；401/403 等身份错误不无限重试；SSH 隧道短暂断开不崩溃；Core 重启后自动恢复；Worker 重启复用既有凭据；不重复注册；领取/续租/回传分别处理非幂等操作；清理阶段 offline heartbeat 不掩盖原始异常。
- 回归：`tests/test_pool_worker_recovery.py`。

## 5. 停止生成实现范围

- 前端 `App.tsx`：停止按钮 + `AbortController`（`handleStopGeneration`）。
- 前端 `api.ts`：`cancelGeneration` 调用。
- 后端 `apps/control_api/main.py`：取消端点。
- 回归：`tests/test_generation_cancel.py`（A8）。

## 6. GPU 性能矩阵

见 `WMTEWI-R13-03-SECTION5-GPU-MATRIX.md` + `r13_03_gpu_matrix.result.json`（A–J）+ `r13_03_gpu_soak.result.json`（K）。

## 7. 推荐常驻策略

策略 2（LLM 常驻 + TTS 按需）+ 策略 5（保持可回收）：qwen-test evictable idle 3600s、tts-test evictable idle 90s、其余继承 Worker 默认。详见 `WMTEWI-R13-03-SECTION6-GPU-RESIDENCY-STRATEGY.md`。

## 8. 修订后 A/E 验收

A 项不得整体认定 PASS；修订后真实验收见 `WMTEWI-R13-03-ACCEPTANCE-REPORT.md` + `_r13_ae_results.md`。

## 9. 剩余缺陷

- 后端全量 296 passed / 25 failed：25 个为历史基线漂移（`R12C_EXACT_ONLY_CLAIM_ADMISSION_PATH_REQUIRED` 环境变量未合入当前分支，`WorkerConfig` pydantic 校验失败），非本轮引入。
- lumine2-test（vision）`disabled_reason: VISION_STARTUP_PEAK_NOT_VERIFIED`：显存峰值未验证，暂不启用。

## 10. GitHub 分支 + SHA

- 分支：`fix/wmtewi-r13-03-runtime-stability`（不合并 main）。
- 本轮提交 SHA：`ed8f28088b41d61d1b1b18aa878867a9934adebb`。

## 11. Aliyun 配合事项

见 `WMTEWI-R13-03-ALIYUN-HANDOFF.md`（测试 Core 构建/联调指令，不改生产容器、不训练、不含明文密钥）。
