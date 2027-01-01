# Core / Web 版本

| 组件 | 实际版本 | 运行状态 |
|---|---|---|
| 集成基线 | `c99a0e737b8c1f7ac22217dfd21b322763229f21` | 当前分支祖先 |
| Core 与容器镜像 | `1adbdfce9ed0eaeaf05bc7b5ecba172a4413b188` | R13-07 候选运行、健康 |
| Web build-info | `1adbdfce9ed0eaeaf05bc7b5ecba172a4413b188` | R13-07 loopback 预览运行 |
| Windows Worker 文件 | `4f2a8b7260ba731736ac023ace35a8d2397eefb2` | 未重启、未修改 |

Core commit 是当前工作分支头，继承集成分支中 Windows-03 的代码提交。它不能证明 Windows Worker 已使用当前版本或推理链路已端到端通过。

Web runtime 源码从旧 `ead207a` 到集成基线没有功能性差异；当前构建从新候选 commit 重新生成，并更新 build-info，避免继续把旧 SHA 当成实际 Web 版本。API base 为 `/tewi`，app base 为 `/tewi/`。

Core 仅绑定宿主回环；当前容器 restart policy 为 `no`。R13-06 仍使用自己的运行容器且未被改动。
