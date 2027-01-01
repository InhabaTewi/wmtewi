# Web 和 Windows 入口

使用隔离的 headless Chromium 访问实际 `/tewi/` 候选页面，校验 Core/Web 完整 pin，登陆专用管理员及用户 A/B；管理表单、普通用户拒绝、目录、费用和实际会话行为见各专报。没有打开或切换用户默认浏览器。

四个独立 CMD 入口已提供。实际验证正向 SSH、静默 status/open、候选未就绪的 fail-closed start 及独立停止。状态区分契约目录、会话默认模式、现有 GPU 所属候选、未配置 Worker/GTE。普通用户自助改密及旧会话撤销由隔离回归覆盖，不修改已交接的实际候选密码。
