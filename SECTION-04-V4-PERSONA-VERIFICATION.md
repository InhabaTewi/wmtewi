# WMTEWI R13-03-WINDOWS-05 — Section 四 V4 人格真实本地模型端到端验证报告

日期：2026-12-30（会话时间）
范围：验证未梦 V4 人格在真实本地 Qwen 模型上的完整链路（云端 RC2 Core → gpu-pool Worker → 本地 Q8_0），并对人格装配与路由做逐项核验。

## 结论

| 项 | 结果 |
|---|---|
| 端到端链路 | Core(25116) → web chat → LOCAL_ONLY → PoolProvider → Worker `r13-web-01` → llama-server → Q8_0 ✅ |
| 首条真实回答 | HTTP 200，12.14 s，`trace_id=8703c776-b3a2-4ca7-a0f5-e4f321e1c9d9` |
| `runtime_mode` / `provider` | `local` / `gpu-pool`（真实本地模型，非 Mock、非外部 Provider）✅ |
| 模型实例 | `qwen-test` → Q8_0 GGUF（sha256 `5e509ad6…`），llama-server PID 29480，state `READY`，`--ctx-size 8192` ✅ |
| 人格版本标签 | `inaba-core-4 + inaba-web-4`（数据库 `inference_jobs.request_payload` 实测）✅ |
| 人设一致性 | 回复含竹林 / 旧收音机换零件 / 机械原理 / "嘿嘿"，自然中文，无固定开场、无客服式收尾 ✅ |

## 1. 端到端证据（真实回答）

输入：`你好呀，未梦！`（干净新会话，`LOCAL_ONLY`）

```
session_id   = 7d377262-a4d4-41bd-a966-db26114a34ab
HTTP 200  elapsed=12.14s  model_mode=LOCAL_ONLY
trace_id     = 8703c776-b3a2-4ca7-a0f5-e4f321e1c9d9
provider     = gpu-pool
runtime_mode = local

REPLY >>>
哟，是你啊！嘿嘿，今天竹林的风挺舒服的，我正琢磨着怎么给那个旧收音机换个新零件呢。

怎么啦？是看到什么有趣的东西想跟我分享，还是单纯路过想打个招呼？
要是有什么不懂的机械原理或者奇怪的声音，尽管问我，我虽然只懂个大概，但凑合能听两句！
<<< END
message_id   = 6341c541-b9e7-4a51-95b6-1d34e91d3642
```

## 2. 链路装配核验（10 项）

| # | 检查项 | 结论 | 证据 |
|---|---|---|---|
| 1 | 干净会话（无 inaba-1 历史污染） | ✅ | 新建 session `7d377262…`，首次消息 |
| 2 | 请求含 V4 core + Web 人格 | ✅ | `request_payload.messages` 首条 system 内容以 `Persona version: inaba-core-4 + inaba-web-4` 开头 |
| 3 | 无 QQ 群聊规则混入 | ✅ | Web addon 为"现在是一对一私聊……不假定群聊背景"；无群聊/频道 addon |
| 4 | 无重复装配 | ✅ | 仅 1 条 system：core + addon + safety，无二次拼接 |
| 5 | 无默认角色覆盖（学生/主人/老师） | ✅ | core 明示"没有校园、社团、学生身份，也不默认对方是老师或主人" |
| 6 | 人格未因截断丢失 | ✅ | 完整 ~783 字符 core 全文在 system 内（身份/身世/性格/语言/边界 5 段俱全） |
| 7 | LOCAL_ONLY 路由确认 | ✅ | `runtime_mode=local`、`provider=gpu-pool`、`model_alias=qwen-test`、`target_worker_id=r13-web-01` |
| 8 | addon 仅 web 通道注入 | ✅ | `CHANNEL_ADDON_PERSONA_IDS={"web":"inaba-web"}`；本次 channel=web 才带 web addon |
| 9 | 真实本地模型（非 Mock/外部） | ✅ | llama-server `--model …\Qwen3.5-9B-Q8_0.gguf --n-gpu-layers 99`，Q8_0 实际加载 |
| 10 | 端到端人设一致性 | ✅ | 回复贴合 V4（竹林/机械/自然语气/"嘿嘿"，无模板化） |

## 3. 关键发现（本次定位）

1. **正确 Web 聊天入口**：`POST /user/sessions/{session_id}/messages`（用户 token，`require_current_user`）。
   `/api/chat` 走全局 `LLM_PROVIDER_MODE`（未设 → `cloud`）返回 503，是**非 Web 路径**，已绕开。
2. **认证分三类**：用户 token（登录）／SERVICE token（`/api/*` 中间件）／worker token（`/api/workers`、`/api/inference/jobs/*`）。
   `/api/workers` 用 worker-service-token，SERVICE token 对其返回 401（属预期，非故障）。
3. **Web chat LOCAL_ONLY 依据**：`web_pool_worker_id=r13-web-01` + `web_models.chat_router` → `model_mode` 默认 `LOCAL_ONLY` →
   `PoolProvider(SessionLocal, r13-web-01, LLM_INFERENCE)`。全程不调用外部 Provider。
4. **人格装配来源**：`ContextBuilder` 用 `CHANNEL_ADDON_PERSONA_IDS` 组合 core+addon，version_label `inaba-core-4 + inaba-web-4`。

## 4. 回滚记录（Section 三锚点延续）

- 原 RC1 配置：`configs/gpu-pool-5090.json`，sha256 `682D56840ED19ED0DD3DA4198469C28AA82A204E39CA80A6D58BF75BF28D2FD4`
- 备份文件：`configs/gpu-pool-5090.json.r13-03-w05-backup`
- 测试配置：`configs/gpu-pool-5090-test.json`（sha256 `A3D0E3DAE109C6A1DFD422D5322A59A75195BF4190930C7F953967345A11DD67`）
- 回滚命令：`Copy-Item configs\gpu-pool-5090.json.r13-03-w05-backup configs\gpu-pool-5090.json -Force`

## 5. 状态

Section 四 核心目标（真实本地 Qwen 模型上取得 V4 人格完整回答与性能证据）**已达成**。
Worker `713c27099a0e45fe8a9b12902680e581`（owner_pid 48440）持续运行，Q8_0 已加载（`READY`），可直接进入 Section 五（P01-P70）、Section 六（M01-M08）。
