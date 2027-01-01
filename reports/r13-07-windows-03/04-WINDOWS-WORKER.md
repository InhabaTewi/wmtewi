# Windows-03 · 04-WINDOWS-WORKER

本机 Windows 11、PowerShell 5.1、RTX 5090（32,607 MiB）。R1 `r13-07-w02r1-local` 校验身份、执行中及排队/恢复任务为零，正式排空退出，文件锁已验证释放。初次切换因候选 Core UID 无权限读取其 bootstrap 返回 401/403 类鉴权失败，自动恢复 R1。只给实际 UID 加读取 ACL 后按原流程切换成功。保留原有密码、Token、模型和回滚目录。

正式 Worker：`r13-07-web-01`，候选运行代码 `4f2a8b7260ba731736ac023ace35a8d2397eefb2`，实际模型进程已核对 Qwen3.5-9B Q8_0 及 `8192` context，保留旧模型模板。Windows 模型及资源：96 个采样：显存最高 18683 MiB，最低剩余 13419 MiB，GPU 利用率最高 83%，主机已用内存最高 46492 MiB（不是 900 秒压力峰值）；另采 Windows 主机 CPU 瞬时占用 5–31%（8 次）。已验证首次合法注册、重启绑定 Token 不变、心跳、模型状态及正式 Core 任务结果。结构化后台提取仍未正式验证。
