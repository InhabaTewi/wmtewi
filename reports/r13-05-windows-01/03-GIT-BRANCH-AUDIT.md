# 03 — GitHub 全分支审计（Git Branch Audit）

远程：`https://github.com/InhabaTewi/wmtewi.git`
本机 git：2.54.0.windows.1（网络间歇性重置，最终经 `http.sslBackend=openssl` 有界重试 fetch 成功）。

## 一、远程分支（origin，26 个，含 HEAD）

按 HEAD 提交时间排序（`+N` = 相对 `main` 领先提交数）：

| 分支 | SHA | 提交时间 | 领先 main | 提交说明 |
|---|---|---|---|---|
| `evaluation/wmtewi-r13-04-persona-v5` | 2779e22 | 12-31 06:25 | +58 | persona 对比报告 + 盲审 |
| `evaluation/wmtewi-r13-04-persona-optimization` | 0d29d62 | 12-30 22:51 | +54 | 记录最终实验 SHA |
| `evaluation/wmtewi-r13-03-persona-v4` | 061a333 | 12-30 17:24 | +48 | V4 persona 证据与验收 |
| `integration/wmtewi-r13-03-rc2` | ad5a86a | 12-30 14:34 | +47 | RC2 提交链记录 |
| `fix/wmtewi-r13-03-precise-cancellation` | 8d705f6 | 12-30 12:51 | +43 | W04 第 10 节交付 |
| `integration/wmtewi-r13-03-rc1` | 0e0443e | 12-30 08:41 | +40 | 8 能力就绪 + not_configured |
| `fix/wmtewi-r13-03-runtime-stability` | 45f364d | 12-30 06:49 | +34 | 回填提交 SHA |
| `feature/wmtewi-r13-03-integration` | 471d89e | 12-30 04:35 | +32 | A/E 验收 PASS |
| `fix/wmtewi-r13-historical-test-drift` | 2ce05b4 | 12-29 23:21 | +32 | 历史测试漂移治理 |
| `r13-03-aliyun-02-readiness` | 9a1ad74 | 12-30 04:23 | +31 | worker_pool 能力分离 |
| `feature/wmtewi-r13-02-core-chat` | df9f208 | 12-29 17:50 | +27 | 认证 Web Chat 路由到 GPU worker |
| `feature/wmtewi-r12c-desktop-agent` | e8bd8bc | 12-22 10:32 | +23 | 桌面 03 核心验收 |
| `feature/wmtewi-r12ab-chat-preference` | c90384b | 12-21 22:04 | +13 | 偏好来源与证据 |
| `feature/wmtewi-r12c-runtime` | cabd0d3 | 12-21 19:45 | +7 | 知识源版本保留 |
| `m01-cloud-core` | 65b1dcd | 09-23 23:08 | +19 | 云端核心验收 |
| `t09-productization` | 315d5f0 | 10-02 16:12 | +36 | 产品化基线规划 |
| `t08-7-latency-hardening` | a73b17d | 10-02 15:27 | +35 | 生产验收 |
| `t08-llm-readiness-diagnostics` | 195db58 | 09-28 00:28 | +30 | LLM 就绪诊断 |
| `t08-7-readiness-diagnostics-rebased` | 7b49cf9 | 09-27 20:56 | +33 | DB 就绪诊断 |
| `t08-7-db-readiness-diagnostics` | 04deb5d | 09-27 18:57 | +20 | DB 就绪诊断 |
| `t08-6-local-cloud-fallback` | 75b67d3 | 09-26 23:50 | +30 | 生产故障转移验收 |
| `t08-5-failover-semantics` | 45d0a5c | 09-26 11:07 | +28 | 本地提供方故障转移语义 |
| `t08-4-cloud-local-inference` | 047a8e3 | 09-26 11:03 | +27 | 云端本地生产验收 |
| `t08-gpu-worker` | 0eeb13b | 09-25 18:44 | +25 | 本地推理验收 |
| `main` | 755e107 | 09-21 17:05 | 0 | T01–T06 云端就绪核心 |

## 二、关键结论

1. **`main` = 最旧基线**（仅 T01–T06），**26 个远程分支中 25 个领先 main 且均未合并**。
2. **三条时间线**：
   - T08/m01/t09（09-21 ~ 10-02）：云核心/推理诊断/产品化。
   - R12（12-21 ~ 12-22）：聊天偏好、桌面智能体、运行时。
   - R13-02/03/04（12-29 ~ 12-31）：核心聊天、集成、RC1/RC2、人格 V4/V5。
3. **功能顶端** = `evaluation/wmtewi-r13-04-persona-v5`（+58），但它是评估分支（含报告/证据），**代码功能顶端 = `integration/wmtewi-r13-03-rc2`（+47）**。
4. **无 `main` 合并** → 存在“功能散落在多条分支、主分支不可直接部署”的结构性风险。

## 三、本地分支补充（40 个，超出远程的部分）

本地另有未推送分支：`backup/t09-productization-*`、`feature/gpu-manager-*`、`feature/r13-01-multi-model-gpu`、`feature/r13-02-core-chat-voice`、`sync/r13-01-gpu`、`sync/r13-02-core-chat`、`recovery/t08-*`、`t08-prefer-local-health-diagnostics`、`t09-productization-finalbase`、`t09-15e-*`、`cloud-sync-*` 等。这些是本地工作/备份分支，未推送到 GitHub。
