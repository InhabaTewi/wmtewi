# Windows 后续接入准备

本轮没有创建云端独立 Core/Web/Worker 部署，没有生成 Worker/GTE bearer、bootstrap 密钥、SSH 凭据或受保护运行配置。不得以占位值冒充实际 SHA、端口或 UID。

建议 Worker ID：`r13-09-web-01`。实际接入前须先部署并记录独立 R13-09 Core/Web SHA，创建受保护 bootstrap 和 GTE socket 目录，配置独立 Bearer 与运行配置，再启动 Windows Worker 并验证注册。Core/Web 应允许依赖离线时显示离线状态，避免双端等待循环。

GitHub push 因终端未提供 HTTPS 凭据而失败；源码提交留在本地 feature 分支。`delivery/` 下有要求基线为 `7b4b6542ceec9e0423befe413ca75b0ba8239c89` 的 bundle、patch、SHA256SUMS 和 Windows 导入说明。它们不包含运行凭据。

操作者需通过安全渠道提供 Windows 主机可用窗口、SSH 方向/端口策略、目标 Worker 资源和正式 NapCat 来源。不得把 QQ、模型或 Worker 凭据放入 Git、Excel 或普通报告。
