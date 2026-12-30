# WMTEWI R13-03-WINDOWS-05 · 最终报告

> 任务：WMTEWI R13-03-WINDOWS-05（13 节指令，`_directive_full.txt` 750 行）
> 首要目标：取得未梦 V4 人格在真实本地 Qwen 模型上的**完整回答**与**性能证据**。
> 原始 RC2 分支：`integration/wmtewi-r13-03-rc2` @ `ad5a86a25de28d34dcceb6cd3d3bddbd5371803e`（完整保留，未合并 main、未强推）。
> 交付分支：`evaluation/wmtewi-r13-03-persona-v4`（仅新增验收报告与脱敏测试材料）。
> 时间：本轮（Windows 端，云端 RC2 已部署并激活 V4 测试人格）。

---

## 一、结论速览

| 目标 | 结果 |
|---|---|
| V4 人格真实回答（P01–P70） | ✅ 70/70 完整采集，未经优化首轮基线 |
| V4 人格多轮对话（M01–M08） | ✅ 59/59 完整采集 |
| 性能证据 | ✅ 每问 prompt/completion/total token、inference_ms、finish_reason；first_token_ms 未记录→NOT_AVAILABLE |
| 人格表现分析（14 维） | ✅ 明确错误 = 0；M08 记忆失效 = 后端 14 条滑动窗口截断，非模型/人格缺陷 |
| 精确取消真实验收 | ✅ 10/10 通过（真实浏览器 + 真实后端 + 真实 Worker） |
| V4 真实语音体验 | ✅ 10 类真实回答 TTS 合成，音频本地 ZIP 39.01 MB |
| 答案长度分析 | ✅ 完成（仅分析，未修改人格/推理参数） |
| 自动化回归 | ✅ 后端 347/347；前端 tsc/Vitest(36)/build 全绿 |
| GitHub 同步 | ✅ 独立分支 `evaluation/wmtewi-r13-03-persona-v4`，本地==远端 SHA |
| 约束遵守 | ✅ 未改人格/推理参数/云端部署/训练；未合并 main；未强推 |

---

## 二、推理环境（真实本地 Qwen 模型）

| 项 | 值 |
|---|---|
| 模型 | Qwen/Qwen3.5-9B（Q8_0 GGUF，sha256 `5e509ad6...`） |
| 引擎 | llama.cpp（本地 GPU pool，LOCAL_ONLY），`127.0.0.1:25112` |
| 人格版本 | `inaba-core-4` + `inaba-web-4`（核心 ~783 字符） |
| 聊天链路 | Web `POST /user/sessions/{id}/messages` → Core（`127.0.0.1:25116`）→ gpu-pool worker → llama-server |
| 推理参数 | Qwen3 自动模板，temperature=0，enable_thinking=False，max_tokens=2048（输出上限），ctx_size=8192，n_gpu_layers=99，parallel=1 |
| 无强制长回答 | 已核实：core-4 明确“简单问题直接答……说完可以停……不要客服式收尾”；web-4“一对一私聊，对方想闲聊就闲聊”。max_tokens 仅为输出上限，web 链路未设 payload.max_tokens → worker 回退 config.max_tokens=2048。 |

---

## 三、各节执行结果

| 节 | 内容 | 结果 |
|---|---|---|
| 一 | RC2 同步校验 | ✅ 完成（`SECTION-01-RC2-SYNC-VERIFICATION.md`） |
| 二 | 运行时恢复 | ✅ 完成（`SECTION-02-RUNTIME-RECOVERY.md`） |
| 三 | GPU 就绪/预算 | ✅ 完成，回滚锚点 `configs/gpu-pool-5090.json.r13-03-w05-backup`（RC1，sha256 `682D5684...`） |
| 四 | V4 人格核验 | ✅ 完成，persona_version="inaba-core-4 + inaba-web-4" |
| 五 | 首次真实人格测试 P01–P70 | ✅ 70/70 |
| 六 | 多轮真实对话 M01–M08 | ✅ 59/59 |
| 七 | 原始回答记录 | ✅ `WMTEWI-R13-03-V4-PERSONA-RAW-RESPONSES.md`（185 KB）+ `WMTEWI-R13-03-V4-PERSONA-EVALUATION.jsonl` |
| 八 | 人格表现 14 维分析 | ✅ 明确错误 = 0 |
| 九 | 精确取消真实验收 | ✅ 10/10 |
| 十 | V4 真实语音体验（TTS） | ✅ 10 类，音频索引 + 本地 ZIP |
| 补充二 | 答案长度分析 | ✅ 仅分析 |
| 补充三 | TTS 措辞修正 + 音频存档 | ✅ RTF 语义修正 + 10 段 WAV 本地 ZIP |
| 十一 | 自动化回归 | ✅ 见下 |
| 十二 | GitHub 同步及最终报告 | ✅ 本报告 |
| 十三 | 执行限制 + 停止 | ✅ 回滚 GPU 配置后停止 |

---

## 四、人格表现初步分析（14 维，节选结论）

完整见 `SECTION-08-PERSONA-ANALYSIS.md`。结论：

- **明确错误：0**。
- **M08 记忆失效** = 后端 14 条滑动窗口截断（多轮上下文被窗口淘汰），**非模型/人格缺陷**。
- 身份/世界观/家庭经历/机械知识/音乐能力一致性均符合设定；无过度卖萌、无模板化客服表达（仅 P61 一处客服式结尾，已在长度分析中标注）、无括号动作/舞台旁白、无无依据编造。
- 首轮回答**未经任何优化**，保留为后续人格迭代基线（按要求不修改、不删除、不覆盖）。

---

## 五、答案长度分析（补充需求二，仅分析）

完整见 `SECTION-10B-ANSWER-LENGTH-ANALYSIS.md`。要点：

- P01–P70 共 21,128 字，平均 301.8 字，中位 291.5 字；最短 P25=85 字，最长 P39=729 字。
- Token 平均 190.7（min 61 / max 468），与字数 Pearson r=0.995。
- 分档：>100 字 69/70，>200 字 57/70，>300 字 33/70，>400 字 12/70，>500 字 2/70（P37=570、P39=729）。
- 分组：普通闲聊（18 题）240.9 字 vs 专业问答（22 题）362.4 字。
- 客服式结尾仅 P61；不必要追问仅 P70；问号结尾 33 题（多为自然承接）。
- think/reasoning 混入：**0**（129/129 干净）。
- 推理参数核实：temperature=0、enable_thinking=False、max_tokens=2048 为输出上限（最长 P39 仅 468 token，未触及）、无强制长回答配置。

---

## 六、V4 真实语音体验（TTS，节十 + 补充三）

完整索引见 `WMTEWI-R13-03-V4-TTS-AUDIO-INDEX.md`。要点：

- 10 类真实回答（普通闲聊/开心/疑问/不好意思/无奈/安慰/机械知识解释/音乐相关/较长回答/自然告别）真实 TTS 合成。
- 引擎：Qwen3-TTS VoiceDesign「因幡未梦v1」，PCM_16 WAV，24000 Hz 单声道，≤100 字/段自动分段。
- RTF 统一定义 = 合成耗时 ÷ 音频时长。本轮复采 RTF ≈ 1.74–1.88（≈ 0.5× 实时）。
- 五维验收：WAV 可解码 ✅ / 内容完整 ✅（初步）/ 浏览器播放 待人工 / 音色 待人工 / 实时性能 待评估。**本轮以试听为目的，不自动认定音色与感情表现合格。**
- 音频本地存档：`<scratch>/WMTEWI-R13-03-V4-TTS-AUDIO.zip`（39.01 MB，50 条目：index.md + metadata.json + 10 类 × full.wav + 分段）。**仅本地，不提交 GitHub。**

---

## 七、自动化回归（节十一）

完整见 `SECTION-11-AUTOMATED-REGRESSION.md`。要点：

| 回归项 | 结果 |
|---|---|
| Windows 后端完整 pytest | **347 通过 / 0 失败 / 0 跳过**（56.5s） |
| 前端 TypeScript `tsc -b` | ✅ 通过 |
| 前端 Vitest | **36 通过 / 0 失败** |
| 前端 Vite build | ✅ 通过 |
| Playwright e2e | 13 通过 / 1 失败（环境不匹配）/ 3 跳过 / 26 未执行（云端部署无本地开发后端） |

**关键确认（指令要求）**：Linux 会跳过的 **10 个 Windows 专属测试**（`@pytest.mark.skipif(os.name != "nt")` 门控）在本轮 Windows 环境中**全部真实执行、零跳过**（全局 0 skipped）。涉及 `test_generation_cancel`、`test_r12c22_gpu_telemetry`、`test_r12c_tunnel`、`test_r12c_worker_compatibility`（ACL/token-store）、`test_windows_desktop_agent`。

专项覆盖：Worker 恢复 7、V4 人格注入 3、精确取消 27、用户/会话隔离（`test_memory_isolated_by_persona_user_and_session` 等）、Windows 桌面代理 32 —— 均在 347 内、0 跳过。

> Playwright「1 失败」= `production-auth` 账号边界用例硬编码本地开发种子账号 `t09-password-admin`，云端 RC2 不存在该账号（环境不匹配，非代码回归）；「26 未执行」= `dialogue-lab-*`/`t09`/`r12-review-console` 依赖本地开发后端 + `VITE_ENABLE_DEV_LOGIN=true`，云端部署形态下未配备本地开发后端。

---

## 八、GitHub 同步（节十二）

| 步骤 | 结果 |
|---|---|
| 原始 RC2 分支 | `integration/wmtewi-r13-03-rc2` @ `ad5a86a25de28d34dcceb6cd3d3bddbd5371803e` 保留、未合并 main、未强推 |
| 交付分支 | `evaluation/wmtewi-r13-03-persona-v4`（自 `ad5a86a` 新建） |
| 提交内容 | 4 个最终交付 + 11 个章节验收报告 + `precise-cancel-acceptance.spec.ts`（测试材料） |
| 敏感信息扫描 | 通过（无凭据、无私有配置、无模型文件、无音频） |
| 差异审查 | 通过（仅新增文件，未改任何既有文件） |
| 远端 SHA 校验 | 本地 == GitHub 远端（逐字符匹配） |

**未提交（按要求排除）**：`_service_token.txt`（凭据）、`configs/gpu-pool-5090-test.json`（私有本地路径配置）、`WMTEWI-R13-03-V4-TTS-AUDIO.zip` 及 `tts_audio/`（未经审查的大量音频）、`_persona_*.jsonl`/`_tts_raw.jsonl`/探针脚本（含真实会话原始数据与测试凭据）。

---

## 九、四个最终交付物

| 交付物 | 路径 | 说明 |
|---|---|---|
| 最终报告 | `WMTEWI-R13-03-WINDOWS-05-FINAL-REPORT.md` | 本报告 |
| 原始回答 | `WMTEWI-R13-03-V4-PERSONA-RAW-RESPONSES.md` | P01–P70 + M01–M08 完整原文（185 KB） |
| 结构化评估 | `WMTEWI-R13-03-V4-PERSONA-EVALUATION.jsonl` | 每问 token/耗时/finish_reason/自动指标/findings |
| TTS 音频索引 | `WMTEWI-R13-03-V4-TTS-AUDIO-INDEX.md` | 10 类音频索引 + RTF 语义 + 五维验收 |

---

## 十、执行限制遵守（节十三）

- 未修改云端部署配置。未修改已批准人格。未启动训练。未接入外部 Provider。未部署 NapCat。未合并 main。
- 未开展大规模 GPU 调度架构重构。
- 具备条件的任务直接持续执行；各独立测试互不阻塞。
- 结束时回滚 GPU 配置（`configs/gpu-pool-5090.json` 恢复自 `.r13-03-w05-backup`），随后停止，等待下一阶段指令。
