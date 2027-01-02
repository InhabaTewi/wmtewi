# 02 NapCat 调查

观测时间：2027-01-02 14:48（UTC+8）。原始探测数据：[evidence/napcat-probe.json](evidence/napcat-probe.json)。本轮未拉取、未运行任何 NapCat 镜像或安装包，也未登录 QQ。

## 官方来源现状

| 对象 | 观测结果 | 判断 |
|---|---|---|
| github.com/NapNeko/NapCatQQ | API 200，未归档；最后提交 `105f38e docs: ending`（2026-11-12）；README 为 “Ending / 到这里告一段落” | 官方已宣布停止，未公布继任项目 |
| NapCatQQ Releases / Tags | 0 / 0 | 官方已无可下载的发布包 |
| NapCatQQ 许可证 | 当前树无许可证文件；历史为自定义“有限再分发许可” | 再分发与部署授权不明确 |
| github.com/NapNeko/NapCat-Docker | 404 | 官方 Docker 项目不可访问 |
| Docker Hub `mlikiowa/napcat-docker` | 仓库 404；命名空间公开仓库数 0；registry tags UNAUTHORIZED | 官方 Docker Hub 镜像不可取得 |
| GHCR `napneko/napcat-docker` | token 请求 403 | 不可拉取 |
| GHCR `napneko/napcatappimagebuild` | 仍可拉取：index `sha256:8ac310e7…2842`，amd64 `sha256:43aaffbb…cbee`，创建于 2026-10-30，5 层约 432 MB，CMD `napcat.AppImage`（QQ+NapCat，xvfb） | 源码标签指向 `NapNeko/NapCatAppImageBuild`，该仓库 404；license 标签为空 → **无法审计，不采用** |

## 历史安装包与本地资产

- Windows：有 `docker.exe`/`wsl.exe`，但 Docker 不可用；本机没有 NapCat 镜像或安装包。
- 阿里云 Podman：没有 NapCat、OneBot、Lagrange 或 LLOneBot 镜像。`qq-runtime-closure` 目录里只有 NoneBot/OneBot wheel、测试脚本和 T09 时期的 NapCat 文档，没有带可信摘要记录的镜像。
- Git 历史：T09 的 `f08181f`、`f335fe4` 只包含适配器代码，没有镜像摘要。
- 公开 issue 显示，QQ 9.9.37-54395 与旧版 NapCat 组合会出现“文件损坏”，说明即使取得旧包，也存在 QQ 客户端版本兼容风险。

结论：**不存在可信、可审计、授权明确的 NapCat 安装来源。**

## 可行的真实 QQ 接入方案对比

| 方案 | 身份 | 合规性 | 技术适配 | 风险 |
|---|---|---|---|---|
| QQ 官方机器人平台（bot.q.qq.com，`qq-botpy`，WebSocket） | 独立机器人身份，不是个人号 | 官方支持 | 需要新增适配器（不是 OneBot）；群聊默认仅响应 @，群主授权后可接收全部消息；主动消息有限额，被动回复有时间窗 | 需注册和审核；费用未核实 |
| LLOneBot / LuckyLilliaBot（GPL-2.0，2026-12-31 仍活跃） | 个人 QQ 号 | 非官方 | OneBot v11，可直接复用现有适配层 | 账号风控与平台合规风险 |
| Lagrange（V1 OneBot 已停止维护，GPL-3.0；V2 活跃） | 个人 QQ 号 | 非官方 | V1 兼容 OneBot；V2 接口需要重新评估 | 同上，且 V1 已停止维护 |
| 未经审计的 NapCat AppImage 镜像 | 个人 QQ 号 | 非官方、来源不可审计 | OneBot 兼容 | **不建议** |

本轮的 QQ 业务代码通过 OneBot v11 适配层和业务规则层解耦（[packages/channels/qq.py](../../packages/channels/qq.py)、[qq_rules.py](../../packages/channels/qq_rules.py)）。换用其他 OneBot 实现时只需替换传输端；接入官方平台需要新增一个入站适配器和一个出站发送器，群规则、合并、记忆和追踪都可以复用。

裁决 C `QQ_TRANSPORT_READY`：**NOT READY**。需要用户选择传输方案并提供机器人身份。
