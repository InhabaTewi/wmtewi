# 未解决问题与风险

1. 缺少受保护管理员密码文件和合成文档 fixture，认证浏览器、M01–M20、K01–K25 实际业务验收被阻塞。
2. GTE provider 真实向量探针通过，但真实用户 memory/knowledge embedding、pgvector 写入、上下文注入和引用来源未验证。
3. 后台 gate 已开，但没有真实 task enqueue/claim/retry/recovery；30 秒 claim timeout 尚无 Windows Worker 负载验证。
4. Worker/TTS readiness 为 OK，但真实 Qwen 推理、TTS 合成和停止语音未执行。
5. 900 秒双用户业务负载未执行；任务丢失、重复、积压和隔离不能裁决。
6. Core 容器 restart policy 为 `no`；主机重启持久化未验证。
7. 候选网络的出站过滤未验证；应用级外部 LLM/QQ 外发开关关闭。
8. Windows 私有 `candidate.json` 未读取或修改；如果 SHA pin 仍为旧值，需要经授权更新 Core/Web SHA 后再运行启动脚本。
9. 5530 字符 409 根因未复现；不得标记为长度问题。
10. 真实 rollback 未执行；目前只有已验证备份、旧 Core 容器和回滚控制逻辑。

这些限制意味着当前不是长期记忆/知识库日常试用就绪状态。
