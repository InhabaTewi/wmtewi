# 06 记忆与知识隔离

证据：[ch14-memory-knowledge.json](evidence/ch14-memory-knowledge.json)（最终）、[ch14-…attempt1-core-port-dnat.json](evidence/ch14-memory-knowledge.attempt1-core-port-dnat.json)（首测，原样保留）。

使用真实 Windows CPU GTE（1536 维，经 SSH 反向 Unix socket 接入）和真实 Qwen。所有数据都是合成的。

## 结果

首测为 **12 PASS / 8 FAIL**。修复 3 个根因后复测为 **20/20 PASS**。

| 首测 FAIL | 根因 | 修复 |
|---|---|---|
| K16–K20（`Server disconnected`、`core did not return`） | Core 重启后，内部 R1 网络的 CNI portmap DNAT 把发布端口吞成黑洞 | `b32ed22`：ctl 移除内部网络 portmap，断言 Core 端口只在 edge 网络发布，并新增 `restart` 动作 |
| K01/K02（宠物名未写入，Web 新会话无法召回） | 规则不匹配“我家的猫叫豆包” | `41edc99`：宠物名确定性规则覆盖该表达 |
| K14（删除文档）及 GTE 断开时的群聊 | 无主体会话（群聊、未绑定 QQ）会等待个人 GTE 超时 | `18c635c`：无主体会话使用短 GTE 超时，并降级为关键词知识检索 |

## 20 项覆盖（最终全部 PASS）

- K01 QQ 私聊显式记忆写库；K02 Web 新会话跨渠道召回；K03 同一用户身份持久化。
- K04 B 问 A 的猫，不泄露；K05 G1 告知的事在 G3 不召回。
- K06 绑定前 Web 与 QQ 隔离；K07 绑定后按授权共享；K08 解绑后不再共享。
- K09 群聊不读取私人记忆；K10 群聊不读取未授权的私人知识库。
- K11 同名群成员不混淆；K12 不同群同一用户的上下文归属正确。
- K13 已遗忘的事实不再召回；K14 删除文档后不再引用；K15 A 的偏好不进入 B 的回复。
- K16 Core 重启后记忆仍在；K17 GTE 不可用时降级且聊天不中断；K18 GTE 恢复后向量召回（带 `memory_ids`），无积压的 memory_vector 任务。
- K19 群组允许的共享知识可以用；K20 私聊和群聊混合并发隔离，4 个外发目标全部正确。

## 说明

- QQ 私聊身份绑定 Web 账号后才会使用该账号的个人记忆（`2733dfd`）。未绑定时使用独立的渠道用户，群聊从不读取私人记忆。
- 已知限制：同一 QQ 会话的短期历史可能复述已遗忘或已修改的值（见 04 的 P16/P17）；长期记忆层本身是正确的。
- 候选 Core 未配置 `SERVICE_TOKEN`，K14 的管理员删除文档是在容器内通过正式服务函数执行的。
