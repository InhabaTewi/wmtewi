# 07 Chromium 浏览器验收

脚本：[scripts/r13_09_w01_web_acceptance.py](../../scripts/r13_09_w01_web_acceptance.py)。Playwright chromium-1243，无头模式，入口 `http://127.0.0.1:25347/tewi/`（转发到阿里云 R13-09 Web 和 Core）。静默执行，不打开用户浏览器。

| 轮次 | 结果 | 证据 |
|---|---|---|
| 第一次 | 30 PASS / 2 FAIL（W26、W28） | [attempt1](evidence/ch15-web.attempt1-harness.json)、`ch15-screens-attempt1/` |
| 第二次 | 31 PASS / 1 FAIL（W20） | [attempt2](evidence/ch15-web.attempt2-w20-race.json)、`ch15-screens-attempt2/` |
| 最终 | **32/32 PASS** | [ch15-web.json](evidence/ch15-web.json)、`ch15-screens/` |

失败原因均来自测试脚本，产品没有改动：

- W26/W28：紧急停止复选框是受控组件，保存成功后才翻转。Playwright 的 `check()` 会立即校验状态，因此报错。脚本改为 `click()` 后用 `expect(...).to_be_checked()` 等待。
- W20：聊天记录需要异步加载，计数时存在竞态。脚本改为最多轮询 10 秒，等待至少 5 行。
- 第一次中 W30 显示 `qq-private-session`，是 W29 残留的状态文本。脚本改为等待 `/qq-channel/simulate` 响应，并断言 UI 显示本次的 `reason` 和 `memory_scope`。真实结果为 `ignored / none / adapter_ignored`。

32 项覆盖：

- 管理员登录；普通用户无 QQ 管理入口，且直达链接和 API 均被拒绝。
- QQ 管理入口、机器人状态、NapCat 状态（未部署）、外发目标显示为“合成契约”。
- 私聊和群聊配置、群组独立策略、白名单（脱敏展示）、黑名单、回复模式、冷却、合并窗口、每分钟和每日限制。
- 身份绑定和解除绑定、聊天记录、事件轨迹、模型来源、忽略原因、失败原因、模拟出站结果。
- 紧急停止及其持久化、重新启用、合成私聊和群聊测试、刷新后恢复、移动端基础布局。

已知限制：普通用户没有 Web 自助绑定界面。绑定入口只在管理员的“对话实验室”中，但绑定 API 对任何已登录用户可用。
