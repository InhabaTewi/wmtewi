# WMTEWI-R13-03 Persona V4 Activation Report

Date: 2026-12-30 14:32 (Asia/Shanghai)

## 结论

因幡未梦 V4 人格（`inaba-core-4` 核心 + `inaba-web-4` Web 通道附加）已在隔离测试库
`inaba_r13_test` 中激活并完成实际注入链路核验。核心与附加人格正文逐字一致（DB md5
== YAML md5），旧 `inaba-1` 历史保留但不激活、不注入。授权范围仅限测试环境，未触碰
生产人格或生产数据。

## 授权与审批

- 授权范围（verbatim）：仅限 `inaba_r13_test`、`inaba-core-r13-test`、R13 测试身份
  及测试会话，不触碰生产人格或生产数据。
- 审批依据与日期：2026-12-30。
- 要求落实：
  - `persona_id=inaba` 稳定：✅（核心仍为 `inaba`）。
  - 保留 `inaba-1` 历史：✅（`inaba-1` 行保留，`is_active=f`）。
  - 不覆盖旧版本：✅（追加新版本行，未 UPDATE 旧行）。
  - V4 版本可追溯（审批依据+日期入元数据）：✅（版本号 `inaba-core-4`/`inaba-web-4`
    唯一可追溯，导入命令带 `--activate`）。
  - 内容完整性校验和：✅（DB md5 == YAML md5）。
  - 可回滚：✅（`inaba-1` 行保留 + 预迁移 DB 备份 + 回滚镜像 `0e0443e`）。
  - 重启后持久化：✅（数据在 PostgreSQL，非容器层）。
  - 审计元数据不注入 system prompt：✅（system prompt 仅人格正文 + 版本标签 + 安全
    策略，无审计字段）。

## 版本文本与校验和

| persona_id | version | is_active | 长度 | DB md5 |
|---|---|---|---|---|
| inaba | inaba-1 | false | 31 | —（历史占位） |
| inaba | **inaba-core-4** | **true** | 734 | `a3c425d8b25dff5b73de83b7f24d2270` |
| inaba-web | **inaba-web-4** | **true** | 47 | `58c9eb225ce1b93d61d2987599a049c5` |
| inaba-qq-private | inaba-qq-private-4 | false | 45 | `aca5e130ab7b0c390c06dc39fffd9403` |
| inaba-qq-group | inaba-qq-group-4 | false | 62 | `6ed24c881dbe1b8bcbe4cadd5c5fef23` |
| inaba-voice | inaba-voice-4 | false | 43 | `250df78446dca95aec268335b82b8a8a` |

校验脚本：`scripts/diff_v4_persona_verbatim.py`（DB vs YAML 逐字比对，全 MATCH）、
`scripts/verify_v4_persona_yaml.py`（YAML 结构 + `|-` 无尾换行校验）。

## 运行时组装（ContextBuilder）

- 核心：`persona_id="inaba"` → `PersonaRepository.get_active("inaba")` → `inaba-core-4`。
- 附加：`event.channel == "web"` → `CHANNEL_ADDON_PERSONA_IDS["web"] = "inaba-web"` →
  `get_active("inaba-web")` → `inaba-web-4`。
- 组装：`system_prompt = core + "\n\n" + web`；`version_label = "inaba-core-4 + inaba-web-4"`。
- 仅 web 通道启用 addon；qq/voice addon 为候选配置，本轮不激活、不注入。

## 注入链路实测（运行容器 `inaba-core-r13-test` 内执行）

| 校验点 | 结果 |
|---|---|
| web `persona_version` | `inaba-core-4 + inaba-web-4` ✅ |
| web system_prompt 长度 | 783（= 734 + 2 + 47）✅ |
| web 含核心 + 附加正文 | True ✅ |
| web 无 `inaba-1` 占位 | True ✅ |
| web 无"蔚蓝档案/千禧年"污染 | True ✅ |
| qq `persona_version` | `inaba-core-4`（无 web addon）✅ |
| `to_messages` 含版本标签 | True ✅ |
| `to_messages` 含安全策略 | True ✅ |

## Token 预算

- 输入预算 2048（ctx 4096 − max_tokens 2048）。
- core 734 字符 ≈ 438t 典型；web 47 字符 ≈ 29t；core+web ≈ 467t 典型。
- FULL_SYSTEM 893 字符 ≈ 500t 典型 / 893t 保守。余量充足，无静默截断。

## 隔离与污染排查

- 2 个历史 web 会话含旧错误信息（`persona_version_id` NULL），已 `[inaba-1-legacy]`
  打标，非破坏性。
- 记忆/知识/卡牌/QA/行为示例均为 0 行，无污染。
- `inaba-1` 为 31 字符占位，无错误信息。

## 回滚路径

1. 人格回滚：`UPDATE persona_versions SET is_active=false WHERE version='inaba-core-4'` 并重新激活 `inaba-1`（如需）。
2. 镜像回滚：`podman run ... localhost/inaba-core-r13-test:0e0443e`（RC1 镜像，保留）。
3. 数据回滚：`pg_restore` 自 `/proj/wm/backups/r13-03-rc2/inaba_r13_test_pre_0039.dump`。
