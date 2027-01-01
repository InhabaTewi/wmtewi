# 阿里云交接（未部署 R13-07）

使用已有授权 SSH 别名读取并下载交接包，实际校验 SHA-256 `e8f623ae6b720a9d6248d7a8498fdd8d4b2243f11b2f287766030c17a28441f8`、bundle heads 及提交祖先链。

Windows `3a771768628dcc05ca0378511732c8825f66642d` → 已部署云端代码 `42046fb1f4d8629ad2748428a3c9dd524238b794` → 完整交接 `6af8a0067b924b8f047af1a22db8ea13bb542ff2`。完整代码已独立同步到 `integration/wmtewi-r13-06-aliyun-final`，远端全 SHA 已核验。

候选发布前清单：

1. 固定候选提交及依赖，部署前保存可恢复的数据库快照。隔离 PostgreSQL 16.16/pgvector 0.6.0 已通过升级、空范围回滚、旧行保留、真实向量测试和禁止有损降级；在与目标环境一致的独立恢复实例上复验后，再考虑对候选环境执行 `alembic upgrade 20270101_0041`。
2. 通过受控私网或安全隧道接通由运营方管理的 Windows GTE，仅允许认证的 Core 访问。设置 `EMBEDDING_BASE_URL`、`EMBEDDING_MODEL=Alibaba-NLP/gte-Qwen2-1.5B-instruct`、`EMBEDDING_DIMENSION=1536`，通过秘密存储注入 `EMBEDDING_API_KEY`。验证模型身份、认证、1536 维和维护策略后才启用 `PERSONAL_GTE_ENABLED`。
3. `WEB_LOCAL_CONTEXT_TOKENS` 对齐实际模型。部署候选 Core、Web 和 Worker，验证 R13-06 一键启停、混合负载、来源、隔离和 GTE 故障降级。不得用生产数据做验收。
4. 降级前停止候选写入：备份新数据并恢复配套数据库快照，或让回滚代码运行于确认兼容的保留 schema。`0041` 拒绝直接降级并丢弃已写入的个人数据；不得绕过。

没有修改云端运行服务、生产数据库、主分支或 SSH 凭据。Windows 隔离成功不代表远端隧道已接通。
