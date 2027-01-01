# Windows-03 · 03-CLOUD-READINESS

Core OCI revision `ead207a209aabd669f56beb7266f4f035906e086`，Web build info 相同，Web `/tewi/`、Core `/health` HTTP 200。PostgreSQL 隔离实例的实际 Alembic revision 为 `20270102_0042`，pgvector 扩展 `1.0.0`。容器实际 UID/GID 为 1000，GTE socket 挂载只读。两项开关为 `PERSONAL_GTE_ENABLED=false`、`PERSONAL_BACKGROUND_WORK_ENABLED=false`。保留现有 Core 镜像、数据库及 R13-06 服务。
