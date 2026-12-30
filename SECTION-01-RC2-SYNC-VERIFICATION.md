# WMTEWI R13-03-WINDOWS-05 — Section 一 RC2 同步校验报告

日期：2026-12-30（会话时间）
范围：从阿里云拉取 RC2 分支、8 项校验、推送 GitHub。

## 结论

| 项 | 结果 |
|---|---|
| RC2 拉取 | PASS（Git 原生 SSH fetch，来自 `/proj/wm/source/r13-03-deploy/.git`） |
| 8 项校验 | 8/8 PASS |
| 推送 GitHub | PASS（`integration/wmtewi-r13-03-rc2`） |
| 远程 SHA == 云端 SHA | PASS（`ad5a86a25de28d34dcceb6cd3d3bddbd5371803e`） |
| 强推 / 合并 main / 覆盖 Windows 工作区 | 均未发生 |

## 提交链（云端 → 本地 → GitHub）

```
ad5a86a (HEAD) docs(wmtewi-r13-03-rc2): record final branch commit chain in report
b18f010      docs(wmtewi-r13-03-rc2): integration + persona V4 activation reports
94f0947      build(r13-03): use Aliyun PyPI mirror for image build
0d8036d      feat(wmtewi-r13-03): precise-cancel session scoping + V4 persona activation
8d705f6      docs(wmtewi-r13-03-windows-04): section 10 final deliverables  ← 上游基线
```

## 8 项校验明细

1. **RC2 包含 8d705f64 全部成果** — PASS。
   `git merge-base --is-ancestor 8d705f6 cloud-final/integration/wmtewi-r13-03-rc2` = exit 0；merge-base = `8d705f64…`。RC2 为 8d705f6 的线性后代。

2. **0d8036d 实际代码变更** — PASS。
   11 文件 +322/−11：
   - `configs/persona/v4/*.yaml`（5 个 V4 人格配置，新增）
   - `packages/context_builder/builder.py`（Web 通道追加 add-on 人格）
   - `packages/inference_jobs/service.py`（取消标记会话作用域）
   - `scripts/verify_v4_persona_yaml.py`、`scripts/diff_v4_persona_verbatim.py`
   - `tests/test_context_builder.py`、`tests/test_generation_cancel.py`

3. **94f0947 构建配置变更** — PASS。
   `Containerfile` +3/−1：新增 `PIP_INDEX_URL` 与 `PIP_TRUSTED_HOST` 指向阿里云 PyPI 镜像，仅影响镜像构建，不改变运行逻辑。

4. **最终文档提交未改变运行逻辑** — PASS。
   `b18f010`（+238 两篇 .md）、`ad5a86a`（+4/−3 一篇 .md）仅新增/修改 Markdown 报告，无代码。

5. **数据库迁移链连续** — PASS。
   `migrations/versions/` 0001→0039 线性连续（每项 down_revision 指向上一 revision），RC2 未新增迁移，与基线一致。

6. **V4 人格配置及导入机制存在** — PASS。
   - 配置：`configs/persona/v4/{inaba-core-4,inaba-web-4,inaba-qq-group-4,inaba-qq-private-4,inaba-voice-4}.yaml`。
   - 导入机制：`packages/persona/service.py` 的 `import_yaml()` / `import_package()` + `PersonaRepository.upsert_version()`。
   - 运行装配：`packages/context_builder/builder.py` 的 `CHANNEL_ADDON_PERSONA_IDS = {"web": "inaba-web"}` 在 core 之后追加 add-on。

7. **未包含真实凭据及私人数据** — PASS。
   对 `8d705f6..ad5a86a` 全 diff 做正则扫描（password/token/api_key/private_key/AKIA/sk-/ghp_/github_pat_/Bearer 等），仅命中文档中的「Token 预算」表格与凭据「描述性说明」，无任何真实值。

8. **未引入降低安全校验的修改** — PASS。
   `inference_jobs/service.py` 的取消标记改动为**加强**会话隔离（跨会话标记不覆盖、过期标记丢弃、未过期同会话才生效）；`context_builder` 为纯追加。无鉴权/校验放宽。

## 禁则遵守

- 未强推（普通 `git push origin integration/wmtewi-r13-03-rc2`，`* [new branch]`）。
- 未合并 main。
- 未覆盖 Windows 已有工作区（新建独立 worktree `<worktree>/wmtewi-r13-03-rc2`）。
