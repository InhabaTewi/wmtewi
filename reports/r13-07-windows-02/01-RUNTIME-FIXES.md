# 01 · 运行时修复与 503 定位

- 基线是 Windows-01 `0bfcadd07aa7280203c374c3036db5bd84ebf59f`，在独立 `feature/wmtewi-r13-07-runtime-integration` 上续作。未改动 R13-06 工作区或阿里云现有业务。
- Windows-01 的历史 503 保持原样：三模型短时共存时有 503，原报告未保留足以区分 Core、Worker 与 llama-server 的错误体和链路时间。显存峰值和余量不能证明不存在其他准入或资源问题。本轮没有确认历史根因，也不将它标记为已修复。
- 本轮隔离 CPU Qwen 路径另外实测到 Web Core 返回 `503`，错误体为 `External LLM provider request timed out`。该样本发生在测试驱动直连 Qwen 的路径，不是历史 GPU 503。将隔离驱动改为与正式 Worker 一致的禁思考调用后继续验收，保留该失败记录。
- Worker 现按模型别名记录上游 HTTP 状态；上游 503 记录 `MODEL_UNAVAILABLE`，推理超时记录 `INFERENCE_TIMEOUT`；不把响应正文、令牌或本地模型路径写入该记录。不取消显存保护，也不吞掉 503。
- 独立 Core 先建立活跃知识库，再重启指向不可达 GTE。持久化 trace 确认走到检索降级，真实本地 Qwen 仍返回 HTTP 200 和非空正文；该 CPU 样本全程 16.742 秒，不是 GPU 聊天延迟。
- 已认证 Web 前台 GTE 查询的总预算默认为 2 秒。维护、断链或超时改走相同所有权约束下的关键词检索，聊天仍调用正常 LLM。要求可核验知识来源且没有注入证据时明确说明不足。后台提取与索引不绑在聊天请求生命周期内。
