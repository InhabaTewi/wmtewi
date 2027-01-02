# 03 部署

## 代码

- 阿里云上一轮成果 `feature/wmtewi-r13-09-qq-integration` = `3c1aa79854f0eb6a6b276072edf88a080f0f2c79`。它由两个 bundle 导入（首包前置 `7b4b654` → `e75c47c`，R1 增量 `e75c47c` → `3c1aa79`），SHA256 与交接清单一致，并已原样推送 GitHub，未改写历史。
- Windows 集成分支 `integration/wmtewi-r13-09-windows-qq` 基于 `3c1aa79`，本轮共 14 个提交：

| 提交 | 内容 |
|---|---|
| `0da356c` | 群回复规则、持久化入站缓冲、事件轨迹、传输状态（迁移 `20270105_0045`） |
| `febbb8c` | Web QQ 运维面板；合成契约出站捕获 |
| `f0d0cfa` / `878772f` | 阿里云 R13-09 候选控制工具；备份通过 stdin 校验 |
| `4fe13dc` / `aa21a3d` | Windows R13-09 启动器；Core 经 edge 网络发布；契约服务固定 IP |
| `d53f5d3` | Worker ctl 准入 R13-09 候选 Worker |
| `2733dfd` | 已绑定的 QQ 私聊身份使用个人记忆；第三个合成群 |
| `cfe634d` `8d843bb` `b32ed22` `41edc99` `18c635c` `608c25c` | 真实测试发现的 6 个根因修复（见 [08-STABILITY.md](08-STABILITY.md)） |

## 阿里云 R13-09 独立候选

- 控制工具：[scripts/r13_09_candidate_ctl.sh](../../scripts/r13_09_candidate_ctl.sh)，动作包括 `prepare / backup / build / migrate / deploy / contract / web / status / restart / rollback-core / rollback-web / rollback-db`。`build` 和 `web` 要求源码 HEAD 与 build-info 提交一致。
- 代码由 Windows 通过增量 bundle 经 scp 传到 `/proj/wm/source/r13-09-windows-qq`，再 `fetch` 加 `merge --ff-only`（阿里云 Git 只读）。
- 部署前备份：`pre-r13-09-w01-20270102T071456Z`（库版本 `20270104_0044`）。迁移后为 `20270105_0045`。
- Core：容器 `inaba-core-r13-09`，当前镜像 `localhost/inaba-core-r13-09:608c25ca`，只发布到 `127.0.0.1:25246`。
  - 它同时加入非内部的 edge 网络和内部 R1 网络。R1 网络的 CNI portmap 会吞掉发布端口，ctl 已将其移除并做断言。
  - 每次部署都会保留上一个容器（如 `inaba-core-r13-09-pre-18c635c2-20270102T091942Z`），可用 `rollback-core` 回滚。
- Web：nginx `127.0.0.1:25247/tewi/` 反代到 25246，Web 构建为 `2733dfd`（其后无 Web 源码变更）。旧 nginx 配置已备份。
- 出站：`QQ_NAPCAT_API_BASE_URL` 指向合成 OneBot 契约容器（`10.89.16.7:8081`），该容器只记录外发，**不连接 QQ**。
- 模型：`QQ_CHAT_MODE=LOCAL_ONLY`，`LLM_PROVIDER_MODE=local_worker`，`WEB_POOL_WORKER_ID=r13-09-web-01`。外部供应商未配置。
- GTE：Windows CPU GTE（1536 维）通过受控 SSH 反向 Unix socket 接入，路径 `/var/lib/r13-09-gte/embedding/gte.sock`（目录 700）。Bearer 和 Worker bootstrap 以 podman secret 注入。
- 不受影响：R13-07、R13-08 Core 和生产系统均未修改，旧 `wmtewi-r13-09-r1-core` 保留。

## Windows

- 启动器：`启动未梦-R13-09.cmd`、`停止未梦-R13-09.cmd`、`查看未梦状态-R13-09.cmd`、`打开未梦-R13-09.cmd`。它们统一调用 `scripts\r13_07_windows_cloud_entry.cmd --r13-09`，支持 `--no-browser` 和 `--no-pause`。
- 私有配置在 `%LOCALAPPDATA%\WMTEWI-R13-09-W01\identity`（ACL 已校验，不入库）。
- 端口：本地转发 25346 → Core，25347 → Web。R13-09 GTE 端口 25133（CPU，4 线程）。
- GPU 切换：先用正式 ctl 有序排空 R13-07 Worker `r13-07-web-01`（空闲，无任务），确认 GPU 锁释放，再启动 R13-09 Worker `r13-09-web-01`。测试结束后按相同方式恢复（见 [09-NEXT-STEP.md](09-NEXT-STEP.md) 的恢复记录）。
- 当前状态输出中，`CORE_SHA` 为 `608c25ca957e17c38751a387898a9865cd862704`，`WORKER_BINDING=READY`，`REVERSE_GTE=READY`，`EMBEDDING=HTTP_READY dimensions=1536`，Worker ONLINE，模型 `Qwen3.5-9B`。

## 安全边界

- 未登录真实 QQ，真实 QQ 外发为 0。
- 未调用付费模型，未训练，未激活 V5。
- 未修改生产、R13-07 和 R13-08。
- 仓库、报告和 Excel 中没有 Token、Bearer、密码或 SSH 配置。
