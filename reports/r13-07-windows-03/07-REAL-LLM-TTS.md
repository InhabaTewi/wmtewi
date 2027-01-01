# Windows-03 · 07-REAL-LLM-TTS

真实 Core Web/API 使用 `LOCAL_ONLY`，正式 provider `gpu-pool`，有实际 Worker 领取及回传；主聊天脚本各轮合计成功聊天 15 次、WAV 5 次（浏览器与专项另计）。另测 1,426 字符输入成功；5,530 字符 HTTP 409。API 原始失败保留：20 条主聊天探针成功 13、失败 7：2 次 503（约 5.13 秒，实际 Core 领取预算 5 秒，同一阶段存在 JOB_EXPIRED），5 次长输入 HTTP 409。另保留早期 bootstrap 拒绝和浏览器代理初次冷 TTS 504。

旧候选 Web 代理缺少反向等待配置，Nginx 日志显示等待上游响应头超时，而 Worker 已领取请求。只验证并重载候选 Nginx，将其 API `proxy_read_timeout` 配为有界 180s，不改 GTE 2s 约束。浏览器真实播放：通过，媒体时间确实推进；正式停止后归位，可从头播放。本次响应 4 段，含播放等待的总时长 111967.8 ms。

浏览器取消及恢复返回真实 HTTP 200。 历史全 GPU 503 不由这两项新问题解释，也未声称已解决。
