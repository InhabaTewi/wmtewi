# WMTEWI-R13-06-ALIYUN-03 部署与回滚方案（06-ROLLBACK）

> 适用范围：仅限阿里云 R13-06 候选隔离环境（`inaba-core-r13-06`、`inaba-r13-06-pg`、`/proj/wm/staging/r13-06-cloud/`、`127.0.0.1:25217`）。严禁触碰旧 T09、R13-03 RC2 或其他隔离环境。

## 1. 部署前快照清单

部署前已在 `/proj/wm/backups/r13-06-aliyun-03/` 完整留存回滚快照，且旧 Core 镜像保留未删除：

| 组件 | 部署前版本 / 位置 | 备份位置 / 保留方式 | 大小 / 状态 |
| --- | --- | --- | --- |
| Core 镜像 | `localhost/inaba-core-r13-06:78de5d9`（Image ID `ee7317e029bb`） | 本地 Podman 镜像仓库完整保留 | `221 MB` |
| Core 容器配置 | `inaba-core-r13-06`（原运行态） | `/proj/wm/backups/r13-06-aliyun-03/inaba-core-r13-06-inspect.json` | `14,954 B` |
| PostgreSQL 数据库 | `inaba_r13_06`（Alembic `20261225_0040`） | `/proj/wm/backups/r13-06-aliyun-03/inaba_r13_06_pre_deploy.dump` | `93,415,853 B`（~89.1 MiB） |
| Web 静态资源 | `/proj/wm/staging/r13-06-cloud/web-static/` | `/proj/wm/backups/r13-06-aliyun-03/web-static-pre-deploy/` | 完整目录备份 |
| Nginx 配置 | `/proj/wm/staging/r13-06-cloud/config/nginx-r13-06.conf` | `/proj/wm/backups/r13-06-aliyun-03/nginx-r13-06.conf` | `4,141 B`（本次未改动） |

> 说明：本次升级**未执行新的数据库 schema migration**（Alembic 仍为 `20261225_0040`），因此绝大多数情况下仅需回滚 Core 镜像与 Web 静态文件即可无损恢复，无需覆盖数据库。

## 2. 快速应用层回滚（无需回滚 DB，约 15 秒）

适用于仅回退 Core 代码与 Web 前端到 `78de5d9` 的场景：

```bash
# 1. 回滚 Web 静态资源（原子切换）
rm -rf /proj/wm/staging/r13-06-cloud/web-static.rollback-tmp
cp -a /proj/wm/backups/r13-06-aliyun-03/web-static-pre-deploy /proj/wm/staging/r13-06-cloud/web-static.rollback-tmp
mv /proj/wm/staging/r13-06-cloud/web-static /proj/wm/staging/r13-06-cloud/web-static.failed-$(date +%Y%m%d%H%M%S)
mv /proj/wm/staging/r13-06-cloud/web-static.rollback-tmp /proj/wm/staging/r13-06-cloud/web-static

# 2. 停止并移除新 Core 容器，使用原镜像 78de5d9 与原 env/网络参数重建
podman stop inaba-core-r13-06 && podman rm inaba-core-r13-06
# 参考 /proj/wm/backups/r13-06-aliyun-03/inaba-core-r13-06-inspect.json 中的原网络、挂载、端口与 env-file：
podman run -d --name inaba-core-r13-06 \
  --network r13-06-net \
  --env-file /proj/wm/staging/r13-06-cloud/credentials/core.env \
  -v /proj/wm/staging/r13-06-cloud/credentials/worker-token.real.txt:/run/secrets/worker_token:ro,Z \
  -p 127.0.0.1:25216:8080 \
  --restart unless-stopped \
  localhost/inaba-core-r13-06:78de5d9

# 3. 校验回滚结果
curl -sS http://127.0.0.1:25216/health/ready
curl -sS -o /dev/null -w "%{http_code}\n" http://127.0.0.1:25217/tewi/
```

## 3. 完整数据库回滚（仅当数据库发生异常写入时执行）

仅在确认数据库需要退回部署前快照时执行（会丢失部署后产生的新会话数据）：

```bash
# 1. 停止 Core，避免写入冲突
podman stop inaba-core-r13-06

# 2. 使用部署前 pg_dump 自定义格式快照恢复
podman cp /proj/wm/backups/r13-06-aliyun-03/inaba_r13_06_pre_deploy.dump inaba-r13-06-pg:/tmp/restore.dump
podman exec inaba-r13-06-pg pg_restore -U inaba_r13_06 -d inaba_r13_06 --clean --if-exists /tmp/restore.dump
podman exec inaba-r13-06-pg rm -f /tmp/restore.dump

# 3. 启动回滚后的 Core 并校验健康状态
podman start inaba-core-r13-06
curl -sS http://127.0.0.1:25216/health/ready
```

## 4. Git 分支回退参考

- 同步前 Windows 基线：`integration/wmtewi-r13-06-windows-gpu` (`3a771768628dcc05ca0378511732c8825f66642d`)
- 候选环境部署前镜像基线：`78de5d9`
- 本次云端最终分支：`integration/wmtewi-r13-06-aliyun-final`
- 如需撤回本次云端提交而不影响 Windows 分支，可直接在 `integration/wmtewi-r13-06-aliyun-final` 上使用 `git revert` 对应 commit，绝不修改 `integration/wmtewi-r13-06-windows-gpu`。

## 5. 回滚后必查项

1. `curl -sS http://127.0.0.1:25216/health/ready` 返回 `status: "ready"` 且 `worker_pool: "ok"`、`tts: "ok"`。
2. `curl -sS http://127.0.0.1:25217/tewi/` 返回 HTTP `200`。
3. 确认 Windows 真实 Worker `r13-06-web-01` 心跳恢复在线（15 秒内重新上报）。
4. 确认其他隔离容器（旧 T09、R13-03 RC2、R12C 等）均未受影响。
