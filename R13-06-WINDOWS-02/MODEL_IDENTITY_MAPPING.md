# 模型身份映射与占位名称修复报告

验收项：**R13-06-WINDOWS-02 三、模型身份真实性与占位名称修复**
结论：**已修复（代码 + 配置 + 测试），运行时验证见第 4 节。**

---

## 1. 问题确认

上一轮交付中，GPU 池 Worker 的心跳元数据字段 `loaded_model` 上报的是**内部实例 ID**
（`qwen-test` / `tts-test`），而不是真实模型名称。该值被写入 Core 的 Worker 注册表，
并在管理控制台（Worker 列表）中展示给用户，属于指令中禁止的“测试占位名称”。

- 内部实例 ID 是**路由键**（合法、必需，用于把任务路由到正确的模型槽位），
  不应作为**面向用户的模型名称**展示。
- 真实模型信息（`model_id`）一直存在于配置与 `gpu_pool.status()` 快照中，
  但 `pool_worker.metadata()` 未将其写入 `loaded_model`。

## 2. 五维身份区分（内部实例ID ↔ 实际模型ID ↔ 显示名称 ↔ 语音音色名称 ↔ 状态）

| # | 内部实例ID<br>(model_instance_id) | 实际模型ID<br>(model_id) | 显示名称<br>(display_name) | 语音音色名称<br>(voice_name) | 运行状态(state) | 能力 | 用途 |
|---|---|---|---|---|---|---|---|
| 1 | `qwen-test` | `Qwen/Qwen3.5-9B` | `Qwen3.5-9B` | — | SUSPENDED（验收前）/ READY（重载后） | LLM_INFERENCE | Web 聊天 / 本地推理 |
| 2 | `tts-test` | `Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign` | `Qwen3-TTS-12Hz-1.7B-VoiceDesign` | `因幡未梦v1` | REGISTERED（按需加载） | TTS | Web 语音合成 |
| 3 | `gte-test` | `Alibaba-NLP/gte-Qwen2-1.5B-instruct` | `gte-Qwen2-1.5B-instruct` | — | 独立 GTE 服务（验收 PASS） | Embedding | 向量化（独立 GTE venv 运行，不在池内） |
| 4 | `lumine2-test` | `LumineResearch/Lumine2` | `Lumine2` | — | DISABLED | Vision | 视觉（未启用：VISION_STARTUP_PEAK_NOT_VERIFIED） |

> 说明：`voice_name=因幡未梦v1` 是 TTS 音色设计名称（真实音色标识），
> 通过 `voice_history_id=c031105ad0134a47a718d55bfdb0a4e1` 与
> `voice_sha256=23d73da7…` 双重校验锁定，属于合法音色身份，**不是**掩盖模型信息的硬编码中文名称。
> 模型身份一律以真实英文 `model_id` / `display_name` 上报，不使用任何中文占位名称。

## 3. 字段用途约定（修复后）

| 字段 | 取值 | 语义 |
|---|---|---|
| `model_instance_id` | `qwen-test` / `tts-test` / … | **内部路由键**（仅在 CAPABILITIES / 配置 / 任务 claim 中使用） |
| `model_id` | `Qwen/Qwen3.5-9B` 等 | **真实模型 ID**（HuggingFace 规范 ID） |
| `display_name` | `Qwen3.5-9B` 等 | **面向用户的真实模型名称**（短名） |
| `voice_name` | `因幡未梦v1` | **TTS 音色名称**（仅 TTS） |
| `loaded_model`（心跳） | `Qwen3.5-9B,Qwen3-TTS-12Hz-1.7B-VoiceDesign` | **上报真实模型名称**（修复后），不再上报实例 ID |

## 4. 代码修复清单

1. `apps/local_model_worker/gpu_pool.py`
   - `ModelSpec` 增加 `display_name: str | None`、`voice_name: str | None` 两个字段。
   - `core_status()` 导出字段新增 `display_name`、`voice_name`，使真实身份可见于本地能力快照。
2. `configs/gpu-pool-5090.json`
   - 4 个模型分别补充 `display_name`；TTS 补充 `voice_name=因幡未梦v1`。
3. `apps/local_model_worker/pool_worker.py`
   - `metadata()` 中 `loaded_model` 由 `model_instance_id` 改为
     `display_name or model_id or model_instance_id`（真实名称优先）。
   - 内部 `model_instance_id` 仍作为路由键保留在 `CAPABILITIES` 与任务 claim 中，不参与面向用户的命名。
4. `tests/test_pool_worker_recovery.py`
   - 新增 2 条测试，断言 `loaded_model` 上报真实名称、不再包含 `qwen-test` / `tts-test`。

## 5. 验证证据

- 配置解析验证（`catalog()` → `ModelSpec`）：
  ```
  gte-test    => Alibaba-NLP/gte-Qwen2-1.5B-instruct | gte-Qwen2-1.5B-instruct | None
  qwen-test   => Qwen/Qwen3.5-9B                     | Qwen3.5-9B              | None
  tts-test    => Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign| Qwen3-TTS-12Hz-1.7B-VoiceDesign | 因幡未梦v1
  lumine2-test=> LumineResearch/Lumine2              | Lumine2                 | None
  ```
- 单测通过：`tests/test_gpu_pool.py`、`tests/test_pool_worker_recovery.py`（含 2 条新增）、
  `tests/test_web_pool_chat.py`、`tests/test_r13_06_worker_compat.py`、`tests/test_generation_cancel.py`
  共 97 项全部 PASS。
- 新增测试断言：
  - `loaded_model == "Qwen3.5-9B,Qwen3-TTS-12Hz-1.7B-VoiceDesign"`
  - `"qwen-test" not in loaded_model` / `"tts-test" not in loaded_model`
  - 无 `display_name` 时回退到 `model_id`（`"Qwen/Qwen3.5-9B"`）

> 运行时心跳验证（Worker 重启后由 `loaded_model` 上报真实名称）在 30 分钟混合负载
> 验收阶段一并确认，见 `30MIN_LOAD_RESULT.json` / 最终验收报告。
