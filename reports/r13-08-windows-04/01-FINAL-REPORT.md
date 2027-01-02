# R13-08-WINDOWS-04 真实外部供应商验收 — 最终报告

## 最终裁决

**READY_FOR_R13_09_QQ_DEVELOPMENT**

| 裁决条件 | 结果 | 证据 |
|---|---|---|
| 4sapi GPT 至少一个真实模型生成通过 | PASS | gpt-5.4-mini 直接回答 10/10，gpt-5 2/2；响应模型 gpt-5.4-mini-2026-03-17 |
| DeepSeek 官方至少一个真实模型生成通过 | PASS | deepseek-flash 直接回答 10/10，deepseek-v4-pro 2/2 |
| 真实仅线上模式通过 | PASS | Worker 全部 OFFLINE 时 B/C 组共 20 题全部完成（PASS） |
| 真实混合智能体通过 | PASS | GPT 辅助 9/10（1 项真实降级），DeepSeek 辅助 10/10 |
| 本地 Qwen 最终回答已验证 | PASS | 20 个混合回答 final_model={'qwen-test': 20}，Worker={'r13-08-web-01': 20} |
| 授权机制有效 | PASS | 授权第二轮 15/15 PASS，撤销后 403，0 泄漏 |
| 费用控制有效 | PASS | 用户日调用上限真实触发并降级为本地，0 次越限外发；每次调用预约与结算 |
| 无未授权外发 | PASS | 闲聊 10 次 0 外发；auto 探测 20 次 0 外发；契约抓包 scopes 与授权一致 |
| 真实回答和费用对照 | PASS | 五组逐字对照；4sapi 平台扣费与本地账本差 2 微 CNY |
| 恢复 R13-07 日常试用 | PASS | 每轮测试后 DAILY-QWEN、DAILY-GTE-WEB（1536 维）PASS |
| 临时供应商停止新增付费调用 | PASS | 两家 Provider/模型已禁用，Podman Secret 已删除，key_configured=false |

## 关键结果

- 五组十题正确数：本地 Qwen 10/10，GPT 直接 10/10，DeepSeek 直接 10/10，GPT 辅助 10/10，DeepSeek 辅助 10/10。
- 真实外部调用：4sapi 38 次，DeepSeek 50 次，全部 succeeded、metering=reported。
- 费用：4sapi ¥0.142354（平台扣 71176 quota ≈ ¥0.142352）；DeepSeek 峰时价计 ¥0.043101，实际空闲价约 ¥0.021551。
- Web 验收：最终运行 w04-5b3573 13/13 PASS。
- 缺陷修复：提交 f9001f5 修复 llama-server 加载失败后的孤儿进程（后端 856 项：848 PASS / 8 SKIP / 0 FAIL）。

## 如实记录的异常

| 事项 | 类别 | 说明 | 处理 |
|---|---|---|---|
| SETUP-ADMIN 首次 FAIL | 预检 | 首次 setup 判定条件使用的探针文案与实际 Core 返回不一致；第二次 setup PASS。两家 key_configured=true。 | 已作废首次结果 |
| 授权第一轮 3 项 contract-wire FAIL | 授权 | 第一轮线上抓包检查读取的 recorded_scopes 为空（脚本取数位置错误），真实外发不受影响；修正后第二轮 15/15 PASS。 | 保留两轮原始记录 |
| D/E 组 COMPLETED 误判 | 混合 | 脚本把 Worker 任务状态 COMPLETED 作为成功条件，而真实状态为 SUCCEEDED，导致 20 项全部误判 FAIL；依据原始证据离线重判。 | w04-rejudge.jsonl |
| D-Q06 local_context_budget | 混合 | 外部调用成功并计费，但外部参考超过本地上下文预算被丢弃，Qwen 独立作答（答案仍正确）。属真实降级，不计为有效混合。 | 保留 FAIL |
| E-Q04~Q10 用户A daily_calls | 费用控制 | 用户A触发 EXTERNAL_MODEL_USER_DAILY_CALLS=80 的用户日调用上限，系统降级为本地回答且 0 次外发。证明限额生效；改用用户B补测。 | 保留 FAIL 原始记录 |
| 用户B首轮 E-Q05~Q10 HTTP 503 | 本地推理 | Core 把本地推理任务失败/超时映射为 503。同时段 Windows 记录 nvlddmkm 事件153（GPU 驱动 TDR），llama-server 加载失败后卡死进程未被回收，形成孤儿进程（占 8.6GB 显存与端口 25122），后续任务全部超时。 | 修复 f9001f5 后补测 6/6 PASS |
| nvlddmkm 事件153 再次出现（11:11:13） | 硬件/驱动 | 发生时 WMTEWI 未在 GPU 加载模型（R13-07 Qwen 于 11:11:37 才开始加载并成功），说明驱动错误不依赖 WMTEWI 负载。与当时运行的游戏只存在时间相关性，不认定为根因。 | 记录为外部环境风险 |
| 浏览器 w04-eab2de / w04-e5d35b 作废 | Web | 两次浏览器运行期间本地 GPU 链路故障（上条 503）或脚本时序问题（新建会话后草稿被清空、授权预览覆盖勾选、dialog 处理器重复注册）。 | 修正脚本后重测 |
| BROWSER-USER-USAGE 18ms FAIL | Web | 等待条件匹配到已存在的预算说明段落（也包含 CNY），未等用量行加载即断言。改为等待同时含 token 与 CNY 的用量行后通过。 | 最终 w04-5b3573 13/13 |
| assist=auto 未触发外部辅助 | 路由 | D/E 两组 20 次 auto 探测全部路由为 local_task，0 次外发。自动判定对这 10 类题目偏保守。 | 列为剩余问题 |

详见 02–10 各分报告与 WMTEWI-R13-08-REAL-PROVIDER-RESULT.xlsx。
