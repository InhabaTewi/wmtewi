# Qwen / Worker 推理 / TTS

最终 Core capabilities 报告 `local_llm: ok`、`worker_pool: ok`、`tts: ok`。这是运行时 readiness 证据，不代表一次真实聊天生成或 TTS 合成。

本轮没有成功认证的普通用户，也没有提交模型或 TTS 请求；未记录真实请求 ID、模型加载、回答、音频、播放/停止状态或耗时。Windows Worker/GTE 未被重启、注册或修改。

自动化正式验收之前仍须记录：Worker 心跳/能力、实际模型标识、冷加载及执行耗时、聊天回答、TTS 首包/总耗时和 UI 停止行为。外部 LLM 未配置；外部分析开关保持关闭。

历史 5530 字符输入 HTTP 409 的根因未被复现确认。当前用户消息 schema 上限为 8000 字符，5530 低于该上限；chat route 会把 `LookupError` 映射为 409（其中可能包含 session ownership 不匹配）。没有证据支持将该历史错误归因于上下文长度。
