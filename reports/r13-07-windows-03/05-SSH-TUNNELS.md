# Windows-03 · 05-SSH-TUNNELS

正向使用同一个已授权 SSH 别名、严格主机身份验证、ExitOnForwardFailure 和保活；仅绑定 Windows `127.0.0.1:25326/25327`，Web release 与 Core OCI pin 均核对。R13-06 正向监听未改变。

反向为 Windows 私有回环 → SSH Unix socket → 隔离 Core 容器。服务实际 UID 与现有 SSH UID 不同；专用 0700 目录保持不变，仅将实际新建且已验证的 socket 授权给 Core UID，socket 0600，拒绝 symlink、活跃监听和不匹配的目录。人工断开专用子进程，容器探针观察故障并于 8,000 ms 恢复。
