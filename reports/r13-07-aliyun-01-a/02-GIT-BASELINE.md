# 02 · Git 基线

| 基线 | SHA / 状态 |
| --- | --- |
| R13-07 指定云端整合点 | `1e9d3a870d338cf2cc40152a0d87e1af08202cf7` |
| 本地候选分支 | `integration/wmtewi-r13-07-aliyun` |
| 实际 Core 与 Web 构建 SHA | `ead207a209aabd669f56beb7266f4f035906e086` |
| Windows R1 代码点 | `b43f84f23f35c45c576ee21ed41781410b037558`，为当前部署祖先 |
| R13-06 已部署代码 | `42046fb1f4d8629ad2748428a3c9dd524238b794`，为当前部署祖先 |
| R13-06 最终报告提交 | `6af8a0067b924b8f047af1a22db8ea13bb542ff2`，为当前部署祖先 |

远端目标整合分支当时指向指定 SHA `1e9d3a8…`；本地候选基于该点继续，包含个人记忆显式创建修复。Web `build-info.json` 和 Core 镜像均报告实际 SHA `ead207a…`。

本轮新增的候选 Chromium 测试及交付报告在完成审核后按测试、文档逻辑分开提交。交付 bundle、patch、校验和及远端推送结果以最终交付记录为准；不合并 `main`，不 force-push。

不在 GitHub 文件中保存运行密钥、数据库连接串、Worker token、SSH 私钥、模型权重或受限主机路径。
