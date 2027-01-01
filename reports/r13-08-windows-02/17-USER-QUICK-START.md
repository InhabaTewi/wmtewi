# Windows R13-08 独立入口

仅从本集成分支工作区运行。原 R13-07 桌面和配置不变。

- `启动未梦-R13-08.cmd --no-browser --no-pause`
- `查看未梦状态-R13-08.cmd --no-browser --no-pause`
- `停止未梦-R13-08.cmd --no-browser --no-pause`
- `打开未梦-R13-08.cmd -NoBrowser`（仅验证；去掉参数才会打开）。

部署方在 `%LOCALAPPDATA%\WMTEWI-R13-08-W02\identity` 创建仅属于当前 Windows 用户、有显式保护 ACL 的配置。`candidate.json` 固定 `worker_id`、`core_sha`、`web_sha`、`core_local_port=25336`、`web_local_port=25337`、`core_remote_port=25236`、`web_remote_port=25237`、`web_path=/tewi/`。使用现有授权 SSH 别名及严格主机校验。

完整启动另需专用 bootstrap（只用于首次注册）或已绑定身份，以及 `r13-08-embedding.json`、受保护的 `embedding.key`。Embedding 配置包含私有 Python/模型位置、`port=25123`、`cpu_threads=4`、属于 R13-08 的专用反向 socket，必要时指定专用所有者 UID。不得拷贝另一环境的凭据。

只验候选 Web 可先用 `scripts\r13_07_windows_cloud_ctl.ps1 forward -Candidate R13-08 -NoBrowser`，再用入口访问。`CANDIDATE_RUNTIME=DEGRADED` 表示链接存在不等于模型上线。若 GPU 归其它环境，请使用其本人已验证的控制器排空，不能删除管理锁或终止未知进程。
