# 06 外发授权

仅使用 R13-08 专属合成数据（虚构用户偏好、产品资料、设备参数、日程表）。

| 用例 | 第一轮 | 第二轮（有效） | 授权范围 | 契约抓包记录范围 | 泄漏标记数 | HTTP |
|---|---|---|---|---|---|---|
| AUTH1-question-only-contract-wire | PASS | PASS | question | question | 0 | — |
| AUTH1-question-only-4sapi | PASS | PASS | question | question | — | 200 |
| AUTH1-question-only-deepseek | PASS | PASS | question | question | — | 200 |
| AUTH2-memory-contract-wire | FAIL | PASS | question+memory | memory+question | 0 | — |
| AUTH2-memory-4sapi | PASS | PASS | question+memory | memory+question | — | 200 |
| AUTH2-memory-deepseek | PASS | PASS | question+memory | memory+question | — | 200 |
| AUTH3-knowledge-contract-wire | FAIL | PASS | question+knowledge | knowledge+question | 0 | — |
| AUTH3-knowledge-4sapi | PASS | PASS | question+knowledge | knowledge+question | — | 200 |
| AUTH3-knowledge-deepseek | PASS | PASS | question+knowledge | knowledge+question | — | 200 |
| AUTH4-joint-contract-wire | FAIL | PASS | question+memory+knowledge | knowledge+memory+question | 0 | — |
| AUTH4-joint-4sapi | PASS | PASS | question+memory+knowledge | knowledge+memory+question | — | 200 |
| AUTH4-joint-deepseek | PASS | PASS | question+memory+knowledge | knowledge+memory+question | — | 200 |
| AUTH5-revoked-4sapi | PASS | PASS | — | — | — | 403 |
| AUTH5-revoked-deepseek | PASS | PASS | — | — | — | 403 |
| AUTH-CROSS-USER-B-deepseek | PASS | PASS | — | — | — | 200 |

- 第一轮 3 项 contract-wire FAIL 原因为检查脚本读取抓包字段位置错误（recorded_scopes 为空），真实外发内容未受影响；修正后第二轮 15/15 PASS。
- 撤销授权后再次请求返回 403，未产生外部调用。
- 用户B 不能使用用户A 的合成记忆/文档（AUTH-CROSS-USER-B PASS）；两家模型 allowed_user_ids 仅限两名测试账号。
- 闲聊 10 条全部 local_task，外部调用 0 次；assist=auto 20 次，外部调用 0 次。
- 未发送任何真实日常用户历史、记忆或文档。
