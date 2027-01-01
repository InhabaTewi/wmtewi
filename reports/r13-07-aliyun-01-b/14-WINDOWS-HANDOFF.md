# Windows 联合验收交接

## 当前版本

- Core：`1adbdfce9ed0eaeaf05bc7b5ecba172a4413b188`。
- Web：`1adbdfce9ed0eaeaf05bc7b5ecba172a4413b188`。
- Worker 运行文件基线：`4f2a8b7260ba731736ac023ace35a8d2397eefb2`；本轮未改动。

## 执行前

1. 保持现有 Windows Worker 与 GTE 进程/SSH 隧道运行；不得使用 R13-06 的固定端口或工具配置连接 R13-07。
2. 通过 Windows 私有渠道检查 `candidate.json` 中 Core/Web SHA 是否仍 pin 在旧值。若是，先由授权运维者更新至上列 SHA；本轮没有读取或修改该私有文件。
3. 核对主机指纹、SSH 登录和隧道目标，不要将 token、GTE key 或密码写入命令行、日志、报告或 Git。
4. 仅在候选 Web 端口 `25327` 的既有转发/启动配置经核对后访问；不要假设云端端口变更自动同步至 Windows。
5. 使用管理员通过受批准私有渠道发放的普通用户账号；本交接不含密码。

## 建议执行顺序

- 先确认 Web `/tewi/` 登录与普通用户权限。
- 再做手动记忆、跨会话召回、策略/审核/遗忘。
- 再做五类合成文档上传、任务状态、GTE/pgvector 与来源检查。
- 最后做 Qwen/TTS 与 900 秒双用户混合业务验收。

由于当前完整认证验收仍被凭据/fixture 阻塞，本交接不代表 Windows 已连接到新候选版本，也不要求重启 Worker。

## 离线 Git 交付

受限交付目录另有 `WMTEWI-R13-07-ALIYUN-01-B.bundle`、包含二进制文件差异的 `.patch`、`SHA256SUMS.txt` 和获取说明。Bundle 以集成提交 `c99a0e737b8c1f7ac22217dfd21b322763229f21` 为 prerequisite；先确认 Windows 仓库已包含该 commit，再校验 checksum 和执行 `git bundle verify`。GitHub push 未尝试；未 force-push 或修改 main。
