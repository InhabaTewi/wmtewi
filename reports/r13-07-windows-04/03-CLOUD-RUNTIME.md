# Windows-04 · 03-CLOUD-RUNTIME

Core OCI 和 Web build-info 均为 `1adbdfce9ed0eaeaf05bc7b5ecba172a4413b188`；实际候选 Alembic `20270102_0042`，`pgvector 1.0.0`。语义检索及持久化工作同时开启。Windows 只更新两个私有 release pin，保留旧配置、Worker Token 和 GTE Key；既有 Worker 源码与导入版无差异。

真实 Worker `r13-07-web-01`，运行文件基线 `4f2a8b7260ba731736ac023ace35a8d2397eefb2`。Windows RTX 5090 32,607 MiB，Qwen3.5-9B Q8_0 和 Qwen3-TTS；GTE 为四线程常驻 CPU `Alibaba-NLP/gte-Qwen2-1.5B-instruct`。所有有证据的模型请求使用 `LOCAL_ONLY / gpu-pool`；无证据分支由 Core 收口，不调用外部模型。
