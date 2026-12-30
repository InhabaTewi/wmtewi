# 05 — Web 前端功能映射（Web Function Mapping）

前端目录：`apps/web/src/`（React + Vite + TS）。9 大功能区 + 运行时组件。

## 一、页面/视图清单

| 视图/组件 | 职责 | 后端路由 | 状态 |
|---|---|---|---|
| `ChatRuntime.tsx` / `App.tsx` | 主对话、会话、ChatMode 切换 | `/api/chat`、`/user/sessions/*` | ✅ 可用 |
| `MemoryWorkspace.tsx` | 记忆查看/编辑/审计 | `/admin/dialogue-lab/memory-workspace/*` | ✅ 可用 |
| `MemorySafeEditPanel.tsx` | 安全编辑（防破坏） | 同上 | ✅ |
| `SearchConsole.tsx` | 知识库/联网检索 + 证据 | `/admin/dialogue-lab/search/*` | ✅ |
| `DialogueLabView.tsx` | 对话实验室（发布/回滚/绑定） | `/admin/dialogue-lab/*` | ✅ |
| `DialogueDebugPanel.tsx` | 调试（模型/人格/追踪） | `/admin/dialogue-lab/overview`、`/traces` | ✅ |
| `CharacterLibrary.tsx` | 角色卡库 | `/admin/dialogue-lab/character-cards/*` | ✅ |
| `LocalModelConsole.tsx` | 本地模型控制台（数据/训练/评测） | `/admin/local-model/*` | ✅ |
| `ProviderConfigCards.tsx` | Provider 配置卡片 | `/api/providers/*` | ✅ |
| `ProviderProfileManager.tsx` | Provider 配置档管理 | `/api/providers/profiles` | ✅ |
| `SharedConfigPanel.tsx` | 共享配置（推理/检索/触发） | `/admin/dialogue-lab/shared-config` | ✅ |
| `SharedConfigControls.tsx` | 共享配置控件 | 同上 | ✅ |
| `ResolvedConfigPreview.tsx` | 生效配置预览 | `/admin/dialogue-lab/config/resolve` | ✅ |
| `SourceBadge.tsx` | 证据来源徽章 | （前端） | ✅ |
| `QQLoginPanel.tsx` | QQ QR 登录 | `/api/qq-login/*` | ⚠️ 后端 BLOCKED |
| `UserManagement.tsx` | 用户管理/RBAC | `/admin/users/*` | ✅ |
| `AdminView.tsx` | 管理后台外壳 | — | ✅ |

## 二、功能点枚举（对话页）

1. 会话列表 / 新建 / 删除（`/user/sessions`）。
2. ChatMode 三态切换：`LOCAL_ONLY / EXTERNAL_ONLY / HYBRID_AGENT`。
3. 流式回复（SSE）与来源徽章（本地/外部）。
4. 记忆/知识引用展示。
5. 人格卡展示与切换。

## 三、关键结论

- 前端 **9 大功能区代码全部存在**，且多数有对应后端路由（`_cloud_paths.txt` 可交叉验证）。
- 前端数量上**语音组件（Web Speech）引用最多**（215 处），其次记忆/知识/人格。
- **UI 有但后端缺真实外接**：QQLoginPanel（NapCat 未运行）、语音（缺流式 ASR 后端）。
- **UI 缺失**：Live2D、B 站、游戏、主动行为（后端也缺，见 04 章）。

## 四、区分：UI-only / backend-only / mock-only

- **UI-only（无后端）**：Live2D 相关字段展示位（无）、B 站、游戏。
- **backend-only（无 UI）**：`fixed_qa`（固定问答）、`graph_memory`（图谱记忆，仅 admin API）、`operations`（napcat/release，仅管理 API）。
- **mock-only**：无真正的 mock；语音前端用 Web Speech 兜底但非真实流式 ASR。
