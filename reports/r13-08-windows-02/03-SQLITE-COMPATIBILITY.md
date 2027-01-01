# SQLite 旧版任务领取

阿里云原项目测试虚拟环境：Python 3.12.16、SQLite 3.26.0、SQLAlchemy 2.1.10。最小 SQL 的 `UPDATE … RETURNING` 在 `returning` 处产生 `OperationalError`。原代码 3 PASS / 7 FAIL；Windows Python 3.13.14、SQLite 3.50.4 未复现该语法限制。

SQLite 改用同事务内带旧状态条件的 UPDATE，并检查恰好更新一行。前序恢复 UPDATE 已取得 SQLite 写锁；仍保留租约、失效条件、尝试计数及事务原子性。PostgreSQL 保留 `FOR UPDATE SKIP LOCKED` 与 `RETURNING`。

在未更换系统 SQLite 的原 Linux 虚拟环境及独立源码快照中：11 PASS（原 10 项及双消费者一条租约、一次计数）。Windows 同组 11 PASS。两组均保留过期租约重领、失效向量、超时重试、删除后旧索引的原断言。
