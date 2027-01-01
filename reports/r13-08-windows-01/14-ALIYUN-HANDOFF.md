# 阿里云隔离接入交接

**下一步为隔离接入，不是生产发布。** 使用已核验远端的 `feature/wmtewi-r13-08-model-routing` 完整交付 SHA（以 `git ls-remote` 核对），不要基于 R13-07 实际部署版本直接启动新功能。先备份/恢复到独立 PostgreSQL + pgvector，确认 `0042`，执行 `alembic upgrade 20270103_0043`，同一候选建 Core 与 Web。Web 构建的 `VITE_APP_BASE` / `VITE_API_BASE_URL` 应对应反代挂载路径，例如 `/tewi/` / `/tewi`。

| 设置 | 隔离部署要求 |
| --- | --- |
| `WEB_MANAGED_MODELS_ENABLED` | 初次启动保持 `false`；检查旧功能后仅隔离实例开启 |
| `EXTERNAL_MODEL_ENDPOINTS` | 管理员批准的外部 HTTPS 完整基址 JSON 列表；已知官方地址由适配器限定 |
| `EXTERNAL_MODEL_INTERNAL_ENDPOINTS` | 独立批准的内部 HTTPS 基址列表；默认空 |
| `WMTEWI_EXTERNAL_KEY_<REF>` | 通过受保护 Secret 注入 Core，不在页面、Git、测试材料填写真实值 |
| `EXTERNAL_MODEL_USER_DAILY_CALLS` | 用户整体每日调用次数；默认 25 |
| `WEB_TTS_VOICE_NAME` | 展示已配置 Worker 音色的非敏感名称 |
| `WEB_POOL_WORKER_ID` | 指向隔离环境授权的 Pool Worker；与线上模式的可用性分离 |
| `PERSONAL_GTE_ENABLED` / `PERSONAL_BACKGROUND_WORK_ENABLED` | 启用前确认继承 `0041`/`0042`、容器可访问受控 GTE socket，保持不暴露公网模型端口 |

启动数据库与现有受控依赖，再启动 Core 和对应 Web。确认容器能解析、连接并验证获批端点的证书；创建默认禁用的供应商/模型，设价格、限额和范围，先 `/models` 探测。真实调用必须另获授权。用合成用户 A/B 检查仅本地零外呼、权限、离线本地纯线上、混合降级、取消、费用和来源。

回滚先关闭 managed 功能并恢复上一版本 Core/Web；需要回迁数据库时先独立归档新表数据，再走受保护迁移或从已验证快照恢复。禁止删除现有试用数据、公开内部端点或复用开发工具密钥。
