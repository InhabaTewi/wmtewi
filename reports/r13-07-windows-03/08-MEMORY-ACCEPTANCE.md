# Windows-03 · 08-MEMORY-ACCEPTANCE

PASS/FAIL/BLOCKED/NOT_RUN：**12/3/3/2**。实际合成 A/B 账号，无生产数据。显式记忆和关键词路径与后台语义路径分别计分。M02/M03/M05 真实回复未使用手工记忆；候选数据库 trace 显示相关记忆 ID 未注入。根因是手工入口写入时无 persona，而读取无条件要求匹配。修复只允许同一用户的无 persona 手工记录进入默认人格；其他人格、群组和用户边界不放宽。补丁 `8fed02923fe8b75d53d56b9fc414c8d313b8f821` 定向回归通过，尚未部署到阿里云；不回填原失败。

实际停止 Windows GTE 及反向通道后，云端容器确认不可达，普通 LOCAL_ONLY 聊天仍获 HTTP 200；恢复 GTE 后再次通过容器鉴权。因旗标关闭，此项不等于开启语义检索时的降级通过。

| 编号 | 验收 | 结果 | 证据 |
|---|---|---|---|
| M01 | 显式记录偏好 | PASS | formal POST confirmed and listed |
| M02 | 新会话召回 | FAIL | 实际云端 trace 中目标记忆未注入；代码已修，等待部署实测 |
| M03 | 多会话召回 | FAIL | 实际云端 trace 中目标记忆未注入；代码已修，等待部署实测 |
| M04 | 超过 12 条后召回 | PASS | HTTP 200; prior message count=14, source in another session |
| M05 | 唯一事实 | FAIL | 实际云端 trace 中目标记忆未注入；代码已修，等待部署实测 |
| M06 | 修改偏好 | PASS | correction persisted with increased version |
| M07 | 新版本覆盖 | PASS | HTTP 200; fresh session after correcting a confirmed personal fact |
| M08 | 删除 | PASS | forget removes the current item from owned active list |
| M09 | 删除后不召回 | PASS | HTTP 200; fresh session after forgetting the whole confirmed chain |
| M10 | A/B 记忆隔离 | PASS | HTTP 200; B owner listing and mutation denied; unique name absent from reply |
| M11 | 会话专属隔离 | NOT_RUN | 未取得完整联合验收证据 |
| M12 | 人格隔离 | NOT_RUN | 未取得完整联合验收证据 |
| M13 | 审核候选 | PASS | HTTP 200; synchronous review candidate visible=True |
| M14 | 确认后召回 | PASS | HTTP 200; confirmed automatically extracted fact in a fresh session |
| M15 | 拒绝后不召回 | PASS | HTTP 200; rejected an unconfirmed candidate; looked up in a different session |
| M16 | explicit 策略 | PASS | HTTP 200; checked persisted policy and no automatic write |
| M17 | off 策略 | PASS | HTTP 200; checked persisted policy and no automatic write |
| M18 | 后台提取 | BLOCKED | 正式向量/后台功能未启用 |
| M19 | GTE 中断降级 | BLOCKED | 正式向量/后台功能未启用 |
| M20 | 恢复语义召回 | BLOCKED | 正式向量/后台功能未启用 |

工作簿“记忆历次实测”保留失败和复测，不用后续通过覆盖原始样本。
