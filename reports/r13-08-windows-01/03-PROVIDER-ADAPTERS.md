# Provider 适配与能力

| 协议项 | 适配路径 | 本轮证据 |
| --- | --- | --- |
| OpenAI | 官方 Chat Completions；按模型配置输出 token 参数 | CONTRACT |
| Gemini | Gemini 官方 OpenAI 兼容端点；不是原生 generateContent | CONTRACT |
| DashScope | Model Studio OpenAI 兼容端点 | CONTRACT |
| DeepSeek | 兼容 Chat Completions；JSON 输出要求由配置选择 | CONTRACT |
| 第三方兼容 | 获批的 HTTPS 地址；管理员维护 | CONTRACT |

协议参考：[OpenAI](https://platform.openai.com/docs/api-reference/chat/create)、[Gemini](https://ai.google.dev/gemini-api/docs/openai)、[Model Studio](https://www.alibabacloud.com/help/en/model-studio/compatibility-of-openai-with-dashscope)、[DeepSeek](https://api-docs.deepseek.com/guides/json_mode)。

管理员配置连接与读取超时、输出限额、JSON/提示词模式、能力声明和价格版本。流式、视觉、工具字段仅用于声明；本轮实际调用为非流式、无工具的文本 JSON。连接探测使用 `/models`，不发生成请求；探测重试最多两次，生成不自动重试。

密钥从受保护环境按引用读取，普通目录没有 URL、引用名或内部诊断。仅连接允许列表批准的 HTTPS 端点，校验解析地址，使用已校验地址连接并保留原 Host 和 TLS 主机名；不跟随重定向。内部部署服务另设允许列表，不接受普通用户提交地址。合约只验证请求构造和传输入口，不代表验证了外网 TLS、计费或供应商模型库存。
