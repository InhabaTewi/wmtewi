# NapCat 部署状态

状态：`NOT_DEPLOYED`，`REAL_NAPCAT_RUNTIME=NOT_RUN`。本轮没有创建或启动 NapCat 容器，没有生成二维码，也没有扫码登录。

本机可用容器运行时为 Podman。尝试访问 Docker Hub 的官方 pgvector PostgreSQL 测试镜像时网络请求超时；该镜像仅用于数据库迁移验证，不是 NapCat 镜像，也不构成 NapCat 来源验证。未使用不可信镜像或关闭 TLS 校验绕过网络限制。

NapCat 可信部署来源、版本、镜像 digest、端口绑定、WebUI 暴露面和启动/回滚脚本仍未核实。现有代码可通过配置的 OneBot HTTP API 与 NapCat 通信，但这只验证客户端实现，不证明运行时可启动或 QQ 可登录。

后续部署前须核验官方发布来源及不可变 digest，限制监听到本机/专用网络，保护访问令牌，并先运行未登录健康检查。禁止将二维码、QQ Token、好友/群成员资料或真实聊天写入报告。
