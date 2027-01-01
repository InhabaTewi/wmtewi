# 15 · Git 交付记录

| 项目 | 状态 |
| --- | --- |
| 推送目标 | 仅 `integration/wmtewi-r13-07-aliyun` 独立分支 |
| 远端推送 | 未完成；GitHub HTTPS 要求 Username，但当前无可用非交互凭据 |
| 凭据变更 | 无；未申请权限、安装凭据或改写 Git 配置 |
| 离线 bundle | 从最终独立分支生成 |
| Patch | 从指定 R13-07 整合点生成，包含二进制文件差异 |
| 校验和 | `SHA256SUMS.txt`；`sha256sum -c` 通过 |
| Bundle 验证 | `git bundle verify` 通过 |
| Windows 取件/校验 | 见受保护本地 handoff；GitHub 文件中不记录敏感本机路径 |

离线交付包括候选 E2E 测试、脱敏报告和 20-sheet Excel，不包括受保护本地 handoff、运行 credentials 或模型资产。未合并 `main`，未 force-push。
