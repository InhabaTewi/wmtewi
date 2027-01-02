# R13-09 NapCat 隔离候选部署说明（新服务器 AliyunServer2）

## 资产与完整性

| 项 | 值 |
|---|---|
| 镜像 tar | `napcat-independent-v4.18.28-f0599fb-qq3.2.32-amd64.image.tar`，788362240 B，SHA256 `8f0d0501…2e067e88`（与 Windows 备份一致） |
| Podman Image ID（config digest） | `46e35fa94bbf5b138ac69d6f81f670357344a6ce52a87a7dfcb9d1bdf8b7873e` |
| diff_ids | 8 层，与备份 tar 内 config blob 逐条一致（清单见 `scripts/r13_09_napcat_candidate_ctl.sh`） |
| 内容 | NapCat.Shell 4.18.28（镜像内 zip SHA256 `bcdd8bdb…dcabb94`，与备份 `NapCat.Shell.v4.18.28.zip` 一致）；LinuxQQ `3.2.32-52194`；NapCat-Docker entrypoint |

## 候选环境

- 目录：`/proj/wm/r13-09-napcat-candidate/`，其中 `image/` 存放镜像 tar，`config/` 以读写方式挂载到 `/app/napcat/config`，`secrets/` 为 0700 权限，`scripts/` 存放控制工具。
- 容器：`wmtewi-r13-09-napcat-candidate`，当前只创建、未启动。
  - 运行参数：`--restart=no`，非特权，`no-new-privileges`，3 GiB 内存，2048 pids，日志单文件上限 20 MB。
  - 容器以 root 启动 entrypoint，再经 gosu 降为 uid 1000 运行 QQ。
- 网络：独立 bridge `wmtewi-r13-09-napcat`（10.89.18.0/24，启用 DNS）。
  - 只发布 `127.0.0.1:16099 -> 6099`（WebUI）。
  - OneBot HTTP 3000 端口不对宿主发布，只在该网络内可达。
- 登录数据卷：`wmtewi-r13-09-napcat-qq-home`，全新空卷，不复用任何历史登录状态。
- 凭据：`secrets/` 下三个 token 均为新生成（0600 权限，不打印）。
  - `webui.token`：WebUI 登录。
  - `onebot_http.token`：Core 调用 NapCat 时的 Bearer token，对应 Core `QQ_NAPCAT_ACCESS_TOKEN`。
  - `callback_signing.token`：NapCat 向 Core 回调时的 X-Signature HMAC 密钥，对应 Core `QQ_CHANNEL_TOKEN`，且必须与 Core service token 不同。
- 事件回调（httpClient）默认 **关闭**，URL 预置为 `http://inaba-core-r13-09-qq:8080/channels/qq/onebot/events`。

## 操作

以下命令统一记 `C=/proj/wm/r13-09-napcat-candidate/scripts/napcat_candidate_ctl.sh`，需以 root 执行。

| 动作 | 命令 |
|---|---|
| 校验镜像 | `$C verify-image` |
| 状态 | `$C status`；`$C login-status`（只输出 isLogin 和是否存在二维码，不输出 URL） |
| 启动（需要单独授权） | `$C start --approved-login-window` |
| 停止 | `$C stop` |
| 日志 | `$C logs 200`（二维码 URL、token、长十六进制串均已脱敏） |
| 回滚 | `$C rollback`：停止容器并关闭回调，保留镜像、卷和容器供审计。彻底移除需操作员手动执行脚本中打印的 `podman rm` 等命令。 |

WebUI 访问方式：在 Windows 上执行 `ssh -N -L 16099:127.0.0.1:16099 AliyunServer2`，然后浏览器打开 `http://127.0.0.1:16099/webui`，使用 `webui.token` 登录。不开放公网端口。

## 接入 Core（另行授权后执行）

1. 执行 `podman network connect --alias inaba-core-r13-09-qq wmtewi-r13-09-napcat <core容器>`。
2. 设置 Core 环境变量：
   - `QQ_NAPCAT_API_BASE_URL=http://wmtewi-r13-09-napcat-candidate:3000`
   - `QQ_NAPCAT_ACCESS_TOKEN=<onebot_http.token>`
   - `QQ_CHANNEL_TOKEN=<callback_signing.token>`
   - 保持 `QQ_OUTBOUND_ENABLED=false`，直到真实发送获得授权。
3. 执行 `CALLBACK_ENABLE=true $C configure`（须在容器停止时执行），再启动容器。

## 兼容性结论

- NapCat 4.18 的 httpClient 只发送 `x-signature: sha1=HMAC-SHA1(token, body)`，不带 Authorization 头。
  - 历史方案依赖容器内的 `guard.py` 转发，它会丢弃 notice 事件，导致撤回事件无法到达 Core。
  - 现在 Core 的 `/channels/qq/onebot/events` 直接校验 X-Signature（`require_qq_onebot_event_authorization`），Bearer 认证同样保留。
  - 因此 `guard.py` 和 `control.py` 不再使用；它们的脱敏占位符也不能直接启用。
- OneBot HTTP API（`send_private_msg` / `send_group_msg`、Bearer 认证、数组消息段、正整数 message_id）、群 @、撤回 notice 与 Core 现有实现兼容。
  - 回调响应中不含 `reply` 字段，不会触发 NapCat 快速操作，因此不会重复发送。
- httpClient 不发送心跳；Core 忽略 meta_event。
- Web 登录管理所需的 login broker（T09 `apps/qq_broker`）不在当前仓库，目前改用 SSH 转发 WebUI 完成人工扫码。
- 已知风险：
  - entrypoint 中的“容器特征隐藏”`mount --bind` 在非特权容器中会静默失败（带 `|| true`），与历史非特权部署一致。
  - 首次启动时会把 NapCat 解压到容器层，并对 `/app`（含 config 挂载）执行 `chown 1000`。
