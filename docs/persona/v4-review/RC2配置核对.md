# RC2 实际人格配置 vs 第 11 章 —— 核对报告

> 核对对象：
> - **规范正文（第 11 章）**：`docs/persona/v4/INABA-PERSONA-V4-CORE.txt` + `INABA-PERSONA-V4-CHANNELS.md`
> - **RC2 实际配置**：`D:/AIGC/wmtewi-r13-03-rc2/configs/persona/v4/*.yaml` + 运行时组装 `packages/context_builder/builder.py`
>
> 原则：只列出差异，**不覆盖任何运行中配置**。

## 一、逐字一致结论（核心 + 4 通道）

| 配置项 | RC2 YAML | 规范正文 | 逐字一致 | 长度 |
|---|---|---|---|---|
| 核心人格 | `inaba-core-4.yaml` | `INABA-PERSONA-V4-CORE.txt` | ✅ | 734 字符 |
| Web 私聊 | `inaba-web-4.yaml` | `CHANNELS.md · Web` | ✅ | 47 字符 |
| QQ 私聊 | `inaba-qq-private-4.yaml` | `CHANNELS.md · QQ 私聊` | ✅ | 45 字符 |
| QQ 群聊 | `inaba-qq-group-4.yaml` | `CHANNELS.md · QQ 群聊` | ✅ | 62 字符 |
| 语音 | `inaba-voice-4.yaml` | `CHANNELS.md · 语音` | ✅ | 43 字符 |

校验脚本：`Z:\tmp\_verify_rc2_vs_ch11.py`（sha256 逐字比对，5/5 MATCH）。

## 二、运行时差异（均为「组装层」差异，非人格正文改动）

以下差异由 `ContextBuilder.build()` / `to_messages()` 在运行时注入，**不改变第 11 章人格正文本身**：

| # | 差异点 | 规范（第 11 章） | 运行中实际 | 性质 |
|---|---|---|---|---|
| 1 | 通道激活范围 | 4 通道全定义 | 仅 `web` 通道 addon 被接线（`CHANNEL_ADDON_PERSONA_IDS={"web":"inaba-web"}`）；QQ 私聊/群聊/语音为候选 YAML（`is_active=false`，不注入） | 预期内（本轮仅 Web 通道） |
| 2 | 安全策略附加段 | 无 | `to_messages` 追加 `Follow safety policy. Use tools only when explicitly authorized.` | 附加（工程安全策略） |
| 3 | 版本标签前缀 | 无 | `to_messages` 首段加 `Persona version: inaba-core-4 + inaba-web-4` | 附加（可追溯标签） |
| 4 | 记忆段注入 | 无 | `to_messages` 逐条注入 `Memory: <content>`（当前 0 行） | 附加（动态） |
| 5 | 知识段注入 | 无 | `to_messages` 注入 `Knowledge: <chunk>`（当前 0 行） | 附加（动态） |

## 三、激活状态（DB）

| persona_id | version | is_active | 说明 |
|---|---|---|---|
| inaba | inaba-1 | false | 旧 31 字符占位，保留不激活 |
| inaba | **inaba-core-4** | **true** | 当前生效核心 |
| inaba-web | **inaba-web-4** | **true** | 当前生效 Web addon |
| inaba-qq-private | inaba-qq-private-4 | false | 候选，不注入 |
| inaba-qq-group | inaba-qq-group-4 | false | 候选，不注入 |
| inaba-voice | inaba-voice-4 | false | 候选，不注入 |

## 四、结论

1. **人格正文无差异**：RC2 运行中的核心人格与 Web 通道附加段，与第 11 章规范逐字一致（5/5 MATCH）。
2. **差异仅在组装层**：版本标签、安全策略、记忆/知识注入、QQ/语音通道未接线，均属工程组装/范围裁剪，未改动人格正文。
3. **无需修复**：本核对未发现需回写配置的差异；所有差异均为预期设计。
4. **后续实验引用**：R13-04 实验的「原始人格」= `inaba-core-4` + `inaba-web-4`（Web 通道），与保存的 4 份规范文件一致。
