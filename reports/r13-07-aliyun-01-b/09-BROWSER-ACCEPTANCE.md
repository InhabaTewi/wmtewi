# Web / Chromium 验收

## 已通过

- 当前 Web build-info 为 `1adbdfce9ed0eaeaf05bc7b5ecba172a4413b188`。
- Chromium 访问候选 `/tewi/`；登录标题可见，开发登录按钮隐藏，页面无 JavaScript 错误。
- 390×844 视口无水平溢出。
- 反向代理 `GET /tewi/auth/login` 返回 JSON 405（路由已到达 Core，GET 方法不适用）。
- 未认证 `GET /tewi/user/memory` 返回 JSON 401，认证边界有效。

## BLOCKED

完整认证候选 Playwright 测试需要受保护管理员密码文件及合成文档 fixture；本轮两个环境变量均未设置。专用合成 acceptance 服务端口 25473、25577、25576 均未监听。未猜测密码、未启用 dev-auth、未以管理员测试代替普通用户验收。

因此登录后的会话、普通聊天、记忆管理、文档管理、索引重试、Worker 状态面板、模型名称与语音操作均未在本轮浏览器验收。
