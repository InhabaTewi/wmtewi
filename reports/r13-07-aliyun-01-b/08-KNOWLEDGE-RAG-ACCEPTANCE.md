# 知识库与 RAG K01–K25

**本轮业务验收：0 PASS / 0 FAIL / 25 BLOCKED。** 缺少正式登录与合成文档 fixture，真实候选用户上传、索引和问答链路未执行。

| ID | 验收点 | 本轮 |
|---|---|---|
| K01 | 创建知识库 | BLOCKED |
| K02 | TXT 上传 | BLOCKED |
| K03 | Markdown 上传 | BLOCKED |
| K04 | DOCX 上传 | BLOCKED |
| K05 | 可提取文字 PDF 上传 | BLOCKED |
| K06 | XLSX 上传 | BLOCKED |
| K07 | 文本解析 | BLOCKED（业务端到端）；历史 parser 独测覆盖五种格式 |
| K08 | 文档分块 | BLOCKED |
| K09 | 持久化索引任务 | BLOCKED |
| K10 | Windows GTE 向量生成 | BLOCKED（仅 provider 探针通过） |
| K11 | pgvector 实际写入 | BLOCKED |
| K12 | 精确关键词检索 | BLOCKED |
| K13 | 语义检索 | BLOCKED（provider 已启用，业务查询未做） |
| K14 | 同义改写检索 | BLOCKED |
| K15 | 聊天自动引用 | BLOCKED |
| K16 | 结构化来源准确 | BLOCKED |
| K17 | 文档更新/重新索引 | BLOCKED |
| K18 | 删除后不再召回 | BLOCKED |
| K19 | A/B 索引隔离 | BLOCKED |
| K20 | 无答案不虚构来源 | BLOCKED |
| K21 | 记忆与知识联合问答 | BLOCKED |
| K22 | GTE 中断时索引重试 | BLOCKED |
| K23 | GTE 恢复后完成索引 | BLOCKED |
| K24 | 删除后旧任务不复活 | BLOCKED |
| K25 | 浏览器展示真实索引状态 | BLOCKED |

Windows-03 历史统计为 K01–K25：1 PASS / 0 FAIL / 23 BLOCKED / 1 PARTIAL。历史 parser 对 TXT、Markdown、DOCX、PDF、XLSX 提取过非空文本，但不能替代本轮上传、索引、检索、上下文与来源验证。

历史 503 根因定位为 `personal_gte_available()` 在 `PERSONAL_GTE_ENABLED=false` 时拒绝 private embedding；不是解析器故障。当前 gate 已开启，但因无认证上传未确认业务路径是否完整恢复。
