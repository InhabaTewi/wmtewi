# GTE 运行时

## 代码与运行状态

修复 `check_embedding_readiness()`：只配置 Unix socket 时也视为已配置 embedding provider。回归测试覆盖该路径及资源清理。最终 Core capabilities 返回 `embedding: ok`，GTE 开关为真。

实际模型标识：`Alibaba-NLP/gte-Qwen2-1.5B-instruct`。

## 真实 Core provider 探针

- 3 条合成文本返回 3 条 1536 维向量；所有值有限、向量单位归一化。
- 相关/不相关语句的余弦相似度为 `0.8736 / 0.1636`。
- GTE-only 阶段再次验证 provider 返回 1536 维单位归一化向量。
- 最终启用后台 gate 后 capabilities 仍报告 embedding `ok`。

## 未验证

上述是对实际候选 Core 所用 GTE provider 的探针，不是用户记忆或知识库业务检索。没有完成用户认证后的 embedding、pgvector 写入、RAG 上下文注入、来源引用、故障中断/恢复或 2 秒真实业务检索预算验收。不得把这些项目标记为通过。
