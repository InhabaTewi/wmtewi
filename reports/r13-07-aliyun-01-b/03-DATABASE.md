# 数据库与备份

## 当前候选数据库

- PostgreSQL：17.12。
- pgvector：`1.0.0`。
- Alembic revision：`20270102_0042`。
- 最终 promotion 后查询未发现个人后台任务队列记录。

## 备份与恢复证据

- 既有 predeploy 备份通过文件哈希、gzip 完整性及隔离 PostgreSQL 恢复检查。
- Web promotion 前新建的 R13-07-B 保护快照中，Core/PostgreSQL inspect、镜像、环境快照、数据库 dump、Nginx 与 Web 静态归档均通过 SHA256 检查。
- 本次快照的恢复检查报告 revision `20270102_0042`、pgvector `1.0.0`。
- 历史 0040→0041→0042 升级、重复升级及个人数据/未完成任务降级保护已在隔离副本验证。

## 数据完整性边界

本轮没有创建真实业务用户、会话、记忆、集合或文档；没有通过 SQL 伪造验收数据。直接 GTE 探针只取回向量，没有写入个人知识向量表。因此不能据此回答“真实 pgvector 写入已通过”。

## 注意

备份目录含运行时快照，应维持受限访问并留在 Git 之外。不得把数据库 dump、环境配置或 Secret 纳入报告提交。
