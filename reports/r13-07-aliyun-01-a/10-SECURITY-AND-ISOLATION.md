# 10 · 安全与隔离

| 控制 | 结果 |
| --- | --- |
| R13-06 | 保留；本任务未改端口、容器、数据库或 Worker |
| R13-07 服务监听 | Core/Web 均为宿主机 loopback |
| 候选数据库 | 独立 PostgreSQL 容器/网络 |
| Core UID | `1000:1000` |
| GTE mount | 目录只读；Core 可遍历但不可写 |
| dev auth / GTE / background | 关闭 |
| 外部分析 / QQ 外发 | 关闭 |
| 管理员凭据和运行 secrets | 仅受限本地文件；未写入 Git/报告 |
| bootstrap token | 一次性副本受 SSH 用户目录 0700 与文件 0600 保护 |

Chromium 使用合成管理员/viewer 验证 RBAC 和 A/B 所有权隔离；viewer 对管理员会话、记忆和集合不可读写。测试数据完成清理。

SELinux 当前 Disabled，本轮未改动。候选使用 bridge 网络，OS/容器层出站阻断未验证；外部分析和 QQ 外发由应用配置关闭。不要将应用开关等同于网络隔离。

Git 交付扫描必须在提交前执行；本报告及其他 GitHub 文档不得包含受限本地 socket/凭据完整路径。
