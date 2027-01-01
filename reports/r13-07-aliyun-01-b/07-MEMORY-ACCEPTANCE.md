# 长期记忆 M01–M20

**本轮当前业务裁决：0 PASS / 0 FAIL / 20 BLOCKED。** 缺少受保护管理员密码文件，未创建 A/B 普通用户，也未使用 dev-auth 或数据库写入伪造流程。

| ID | 验收点 | 本轮 | 历史证据 |
|---|---|---|---|
| M01 | 显式记录偏好 | BLOCKED | 当前未做认证业务写入 |
| M02 | 新会话召回 | BLOCKED | Windows-03 历史 FAIL：未注入真实模型上下文 |
| M03 | 多会话召回 | BLOCKED | Windows-03 历史 FAIL：未注入真实模型上下文 |
| M04 | 12 条以上历史消息后召回 | BLOCKED | 未做本轮真实模型对话 |
| M05 | 唯一事实跨会话召回 | BLOCKED | Windows-03 历史 FAIL：未注入真实模型上下文 |
| M06 | 修改偏好 | BLOCKED | 未做认证业务写入 |
| M07 | 新版本覆盖旧版本 | BLOCKED | 未做认证业务写入 |
| M08 | 删除记忆 | BLOCKED | 未做认证业务写入 |
| M09 | 遗忘后不再召回 | BLOCKED | 未做真实模型召回 |
| M10 | A/B 用户隔离 | BLOCKED | 未建立两个普通用户 |
| M11 | 会话专属记忆隔离 | BLOCKED | 未做跨会话边界测试 |
| M12 | 不同人格作用域隔离 | BLOCKED | 未做人格边界测试 |
| M13 | review 策略生成待审候选 | BLOCKED | 未做认证聊天 |
| M14 | 确认后可召回 | BLOCKED | 未创建候选或调用模型 |
| M15 | 拒绝后不可召回 | BLOCKED | 未创建候选或调用模型 |
| M16 | explicit 策略 | BLOCKED | 未切换真实用户策略 |
| M17 | off 策略 | BLOCKED | 未切换真实用户策略 |
| M18 | 自动提取及持久化 | BLOCKED | 无真实用户对话/后台任务 |
| M19 | GTE 中断时降级 | BLOCKED | 未执行受控依赖中断 |
| M20 | GTE 恢复后语义召回 | BLOCKED | 仅 GTE provider 向量探针通过 |

部署包含集成分支中的手工记忆代码修复；该代码已在 Core 镜像中，但本轮真实跨会话行为没有验证。Windows-03 历史统计为 M01–M20：12 PASS / 3 FAIL / 3 BLOCKED / 2 NOT_RUN；本表不覆盖这些历史结果。

聚焦后端记忆回归测试通过，不等同于真实模型上下文注入验收。
