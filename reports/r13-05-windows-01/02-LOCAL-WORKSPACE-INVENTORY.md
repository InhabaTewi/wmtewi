# 02 — 本地工作区盘点（Local Workspace Inventory）

审计范围：`<WORKSPACE>` 顶层 39 个目录。以下为只读盘点结果。

## 一、Git 仓库 / 工作树（16 个）

| 目录 | 类型 | 分支 | HEAD | 脏文件 |
|---|---|---|---|---|
| `wmtewi` | repo（主） | cloud-sync-fa7221d | 0a3b1309a4 | **302** |
| `wmtewi-audit-f935` | worktree | (detached) | f935e28ffa | 0 |
| `wmtewi-c22-publish` | worktree | feature/wmtewi-r12c-runtime | cabd0d3d0a | 0 |
| `wmtewi-gpu-lifecycle-b81-process` | worktree | feature/gpu-manager-restart-ready | 1968d28d22 | 3 |
| `wmtewi-gpu-lifecycle-dev` | worktree | feature/wmtewi-gpu-lifecycle | b81e53253e | 4 |
| `wmtewi-gpu-manager-process-1968d28` | worktree | feature/r13-02-core-chat-voice | a4019a42b0 | 0 |
| `wmtewi-r12ab-dev` | worktree | feature/wmtewi-r12ab-chat-preference | c90384bad1 | 0 |
| `wmtewi-r12c-desktop-dev` | worktree | feature/wmtewi-r12c-gte-call-gate | 0347939c30 | 73 |
| `wmtewi-r13-01-sync-a67cee7` | worktree | fix/wmtewi-r13-03-runtime-stability | 45f364d507 | 0 |
| `wmtewi-r13-03-eval` | worktree | evaluation/wmtewi-r13-03-persona-v4 | 061a333ec6 | 0 |
| `wmtewi-r13-03-rc1` | worktree | fix/wmtewi-r13-03-precise-cancellation | 8d705f64fc | 5 |
| `wmtewi-r13-03-rc2` | worktree | integration/wmtewi-r13-03-rc2 | ad5a86a25d | 2 |
| `wmtewi-r13-04-eval` | worktree | evaluation/wmtewi-r13-04-persona-optimization | 0d29d6235f | 0 |
| `wmtewi-r13-04-v5` | worktree | evaluation/wmtewi-r13-04-persona-v5 | 2779e220fb | 0 |
| `wmtewi-t09-15e` | worktree | t09-15e-dialogue-rolecard-rebuild | 43a974654a | 6 |
| `wmtewi_R11_windows` | worktree | r11-windows-local-control | d270414549 | 0 |

> 主仓库 `wmtewi` 有 **302 个脏文件**（本地工作态，审计全程未触碰）。

## 二、非 Git 目录（23 个，按用途归类）

- **模型/运行时**：`models`、`runtimes`
- **交付/交接**：`inaba-deploy`、`inaba-images`、`inaba-source-recovery`、`wmtewi-migration-handoff-202612`、`wmtewi_R9_handoff`、`wmtewi_R9_inputs`、`wmtewi-r12ab-source-inbox`、`wmtewi-recovery`
- **历史任务产物**：`_r13_03_artifacts`、`wmtewi_R13-03-W05`、`wmtewi-r12-c1-poc`、`wmtewi-r12-c2`、`wmtewi-r12-c3`、`wmtewi-lumine2-04d`、`wmtewi-gpu-manager-admin-release`、`wmtewi-gpu-manager-test-env-py312`、`wmtewi-gpu-pytest-0a1c979-1/2/3/4`、`music`

## 三、主仓库 `wmtewi` 顶层结构（关键项）

- 应用：`apps/`（control_api、gpu_worker、local_model_worker、qq_broker、web）
- 领域包：`packages/`（21 个包，见 04 章）
- 脚本：`scripts/`（35 个，worker/训练/评测/迁移）
- 配置：`configs/`、`docker-compose.cloud.yml`、`alembic.ini`、`.env*.example`
- 文档/报告：数百份 T09/R12/R13 报告（历史验收证据，见 10 章）

## 四、待整合代码（关键结论）

- `main`（755e107）仅含 **T01–T06** 云端就绪核心，之后 **T08/t09/R12/R13 全部功能均未合并回 main**。
- 未合并分支量（相对 main 领先提交数）：t09-productization +36、feature/wmtewi-r13-03-integration +32、rc1 +40、rc2 +47、persona-v5 +58 等。
- 主仓库 `wmtewi` 自身处于 `cloud-sync-fa7221d` 分支（HEAD `0a3b1309a4`），与远程 `origin/main`（755e107）分叉，是云端同步的权威工作副本。
