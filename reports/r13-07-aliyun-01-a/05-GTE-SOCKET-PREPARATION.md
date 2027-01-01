# 05 · GTE socket 准备

| 验收项 | 结果 |
| --- | --- |
| 宿主机私有目录 | 已准备；属 `wmops:wmops`，mode 0700 |
| Core 运行 UID | `1000:1000` |
| bind mount | 目录挂载为只读；Core UID 可读/遍历且不能写 |
| 权限探针 | PASS：同镜像 UID 1000 对只读挂载的目录权限验证通过 |
| 实际 UDS 文件 | 未创建；Windows GTE 尚未连接 |
| GTE 鉴权/1536 维推理 | NOT_RUN |
| `PERSONAL_GTE_ENABLED` | `false` |

此阶段验证的是目录及 mount 权限，不是 socket 握手、Bearer 鉴权、模型身份、向量维度、超时或真实索引。等待 Windows 隧道后，再从 Core 容器发起真实认证向量请求。

宿主机和容器 socket 完整路径、密钥文件位置只放在受保护的本地 handoff。Git 版本不含这些内部路径。Podman Secret 可用；实际共享的 GTE key 尚未交付或启用。
