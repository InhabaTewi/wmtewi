# 02 供应商连接

| 项目 | 4sapi（官方直连组） | DeepSeek 官方 |
|---|---|---|
| 端点 | https://4sapi.org/v1 | https://api.deepseek.com |
| 出站白名单 / 拒绝未列出 | True / True | True / True |
| TLS | TLSv1.3 TLS_AES_256_GCM_SHA384 | TLSv1.3 TLS_AES_256_GCM_SHA384 |
| 证书 | CN=4sapi.com，Let's Encrypt | CN=api.deepseek.com，TrustAsia Technologies, Inc. |
| SNI 校验 / 错误 SNI 拒绝 | True / True | True / True |
| TCP / TLS 握手 | 187 / 189 ms | 15 / 19 ms |
| /models 无认证 / 有认证 | 401 / 200 | 401 / 200 |
| 模型数量 | 125 | 2 |
| 代理环境变量 | False | False |
| 直连探针 | HTTP 200，2.028s，响应模型 gpt-5.4-mini-2026-03-17 | HTTP 200，0.379s，响应模型 deepseek-flash |
| Core 首次生成 | FIRST-4sapi PASS（1873 ms） | FIRST-deepseek PASS（526 ms） |

- 凭据通过 Podman Secret（`wmtewi-r13-08-provider-FOURSAPI_TEST` / `...DEEPSEEK_TEST`）注入 R13-08 候选 Core；Key 未写入 Git、报告、日志或命令输出（扫描 5058 个本地文件、远端 staging 目录和新旧 Core 日志均 0 命中）。
- 4sapi Key 所在分组为“gpt-官方”（倍率 5，官方 Key 资源直连），价格版本 `4sapi-gpt-official-x5-20270102`。
- 每次调用均在 Core 日志中审计 requested_model / response_model / provider_request_id / response_id / finish / reasoning_tokens。
- 测试结束后两家 Provider 已禁用，Secret 已删除，Core 重新部署后 `key_configured=false`。
