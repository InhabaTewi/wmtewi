# Git 交接及运行版本

- `integration/wmtewi-r13-08-aliyun`：原样保留 `f802a4354f91ae33f233075cf0a2caf324add2e6`，含 Windows-01 `4d4fb0f915cfe958f33cd5d2f390b030bb58a4df`。已核验原 bundle、patch、交接及清单的四个 SHA256 项；验证 bundle refs 和祖先。
- `integration/wmtewi-r13-08-windows-cloud`：由上述云端提交建立独立 worktree。SQLite 修复、路由/安全、Windows 工具及验收证据分批提交。分支交付 SHA 以远端 ref 为准。
- 实际候选 Core OCI revision：`6f1d18aafe5f68e23fe37ed88f926f8b499df58a`。
- 实际候选 Web build-info 和 Git 对象：`b6952a1f973431dfaecb17a9cba46439875389a3`。旧交接中的 39 位字符串缺少末位 `3`。
- Core/Web 实际部署版本不等于本轮 Git 交付版本。没有替换正在运行的候选 Core/Web，也没有合并 main 或强推。私有部署资料、账户、原始请求和模型权重不进 Git。
