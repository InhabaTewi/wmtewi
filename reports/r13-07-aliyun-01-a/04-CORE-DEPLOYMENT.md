# 04 · Core 部署

| 项目 | 结果 |
| --- | --- |
| 容器 | `inaba-core-r13-07` |
| 镜像 | `localhost/inaba-core-r13-07:ead207a` |
| 镜像 ID | `840373e498a23379b70e5c850b598206bdbb60bc57c6e243d8ae57f6b80d82e3` |
| 完整源代码 SHA | `ead207a209aabd669f56beb7266f4f035906e086` |
| 监听 | 容器 8080 → 宿主机 `127.0.0.1:25226` |
| 进程 UID:GID | `1000:1000` |
| Core live | PASS，HTTP 200 |
| Core ready | BLOCKED/预期 503：database/persona 正常，模型、Embedding、Worker、TTS 不可用 |

为遵守最小权限，候选 Core 已以同一镜像、环境文件、网络、端口和凭据只读挂载重新创建；GTE socket **目录**对 Core 可读/可遍历但不可写。重新创建前后的 Core 镜像 ID 与代码 SHA 相同，Web 预览仍可用。旧的可写 mount 容器已停止保留；不得直接重启，复用前必须重建只读 mount。

`PERSONAL_GTE_ENABLED=false`、`PERSONAL_BACKGROUND_WORK_ENABLED=false`、`ENABLE_DEV_AUTH=false`。QQ 外发、外部分析也关闭。无需 Windows 模型即可验证的存活、API 错误状态和登录不代表模型就绪。

重启策略为 `no`。未配置主机启动单元；不得把当前状态描述为宿主机重启后自动恢复。
