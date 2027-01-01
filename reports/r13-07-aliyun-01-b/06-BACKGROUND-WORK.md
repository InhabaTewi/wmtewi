# 持久化后台任务

## 当前配置

- `PERSONAL_BACKGROUND_WORK_ENABLED=true`。
- `PERSONAL_GTE_ENABLED=true`。
- `LOCAL_JOB_CLAIM_TIMEOUT_SECONDS=30`。
- 最终 Core capabilities：database、embedding、worker_pool、tts 均为 `ok`。
- promotion 后数据库未发现待处理任务记录。

## 处理结论

配置已启用，但本轮未获得登录凭据，无法创建真实记忆向量或文档索引任务。因此没有观察到 enqueue、Worker claim、成功、重试、恢复或完成后的向量写入；也无法验证任务没有丢失。

30 秒是有上限的候选等待参数，针对历史约 5.13 秒 `JOB_EXPIRED` 证据进行受控调整；尚未在真实 Windows Worker 冷加载/任务负载下验收。不能由 `worker_pool: ok` 推断后台业务处理通过。

## 下一步门槛

使用授权普通用户上传/创建一个合成任务，记录 task ID、claim/lease 状态、重试和最终结果；至少覆盖 Worker 短暂不可用后的恢复。不要重启现有 Windows Worker/GTE 服务来制造故障。
