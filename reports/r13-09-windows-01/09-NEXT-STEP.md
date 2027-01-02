# 09 下一步与恢复记录

## ch17 恢复 R13-07 日常环境

1. `scripts\r13_07_windows_cloud_entry.cmd stop --r13-09 --no-pause`：R13-09 Worker 正常排空（`WORKER_DRAINED`），R13-09 GTE 和反向隧道都已停止，GPU 锁释放。
2. 第一次用正式 ctl 启动 R13-07 时，输出被接到 PowerShell 管道，执行方在启动器返回前结束了该会话。R13-07 Worker 当时已经 ONLINE（Worker 自身继承了这个管道），管道断开后 Worker 随之退出，状态变为 effective OFFLINE。整个过程没有用户任务在运行。
3. 改为把输出重定向到文件，再次执行 `scripts\r13_07_windows_cloud_entry.cmd start --no-browser --no-pause`。结果：
   - `CORE_HEALTH=ok`，`WORKER_STARTED worker_id=r13-07-web-01`，`REGISTER_HEARTBEAT=ONLINE`，能力为 `llm.inference,tts`，均为 available。
   - `CORE_SHA=1adbdfce9ed0eaeaf05bc7b5ecba172a4413b188`（未变），`EMBEDDING=HTTP_READY device=cpu dimensions=1536`，`REVERSE_GTE=READY`。
   - GPU 锁归属为新的 R13-07 Worker 进程（`--worker-id r13-07-web-01`）。
4. 日常冒烟：`DAILY-QWEN PASS`（HTTP 200，真实本地 Qwen），`DAILY-GTE-WEB PASS`（1536 维，Web 版本 `1adbdfce…`）。
5. 桌面快捷方式 “未梦 R13-07 日常试用” 仍指向 `D:\AIGC\wmtewi-r13-07-daily-trial\启动未梦.cmd`，本轮没有修改。R13-07 的 Core、数据库、账号和数据均未触碰。
6. R13-09 候选保留：阿里云 `inaba-core-r13-09:608c25ca`（加上保留的上一个容器）、合成契约容器、数据库 0045；Windows 上的 `*-R13-09.cmd` 和私有身份目录保留。真实 QQ 未登录，外发只指向合成契约。

以后启动时，不要把启动器输出接到会被提前关闭的管道，应重定向到文件，或直接使用桌面入口。

## 需要用户决定的事项

1. **真实 QQ 传输方案（决定裁决 C）**
   - QQ 官方机器人平台：合规，身份是独立机器人，不是个人号。需要注册并通过审核，再提供 AppID 和凭据（放进受控本地配置，不入库）。开发工作是新增官方平台的入站适配器和出站发送器；群规则、合并、记忆和追踪都可以复用。
   - 非官方 OneBot v11 客户端（LLOneBot/LuckyLilliaBot 或 Lagrange）：只需替换传输端，但需要用户自行承担账号风控和合规风险，并提供专用测试 QQ 号。
   - 不建议使用未审计的 NapCat AppImage 镜像。
2. **外部模型**：本轮全部为 `LOCAL_ONLY`。如果 QQ 需要外部模型，先完成下面第 1 项。

## 遗留开发项

| 优先级 | 项目 | 说明 |
|---|---|---|
| P1 | 供应商跨用户、跨模型总次数限制 | 上一轮交接就未完成，本轮没有处理 |
| P1 | 记忆纠正或遗忘后清洗短期历史 | P16/P17：同一 QQ 会话中，模型会从短期历史复述旧值 |
| P2 | 普通用户 Web 自助绑定 QQ 界面 | 目前绑定入口只在管理员的对话实验室 |
| P2 | 撤回墓碑清理 | 每个没有对应消息的撤回会留下一条 `RECALLED` 墓碑，需要定期清理 |
| P2 | 候选 Core 的 `SERVICE_TOKEN` | 未配置，部分管理操作只能在容器内执行 |
| P3 | ch12 为 G3 配置的用户白名单 | 测试残留配置，真实接入前需要重置 |
| P3 | 紧急停止的语义 | 目前同时阻止推理和外发，需要确认是否符合运营预期 |
| P3 | Web lint 31 个 warning | 原有问题 |

## 进入真实 QQ 接入前的检查清单

- [ ] 用户选定传输方案并提供受控凭据
- [ ] 实现或接入对应的传输适配器，继续保留合成契约做回归
- [ ] 完成供应商跨用户总次数限制
- [ ] 重置测试残留的群策略和白名单
- [ ] 单独授权后才允许首次真实登录和小范围群测试
