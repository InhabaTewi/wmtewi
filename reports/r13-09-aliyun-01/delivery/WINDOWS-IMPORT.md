# Windows 源码导入说明

交付包只含源码提交，不含 QQ 登录凭据、模型 Key、Worker Token、GTE Bearer 或运行配置。目标仓库须已包含基线 commit `7b4b6542ceec9e0423befe413ca75b0ba8239c89`。

## 校验

在 PowerShell 中进入交付文件夹并检查 `SHA256SUMS`。逐个使用 `Get-FileHash -Algorithm SHA256 <文件名>` 与清单比对。再运行：

```powershell
git bundle verify .\r13-09-qq-integration.bundle
git bundle list-heads .\r13-09-qq-integration.bundle
```

Bundle 的前置条件是指定 R13-08 基线；若目标仓库缺少该 commit，应先从可信来源导入基线，不要跳过校验。

## 从 bundle 导入

在目标仓库中确认工作区干净且当前不在同名 feature branch，然后运行：

```powershell
git fetch .\r13-09-qq-integration.bundle feature/wmtewi-r13-09-qq-integration:refs/heads/feature/wmtewi-r13-09-qq-integration
git switch feature/wmtewi-r13-09-qq-integration
git log -3 --oneline
```

## 或从 patch 导入

只选择 bundle 或 patch 其中一种方式。Patch 是三个本地功能提交的邮件格式导出：

```powershell
git switch -c feature/wmtewi-r13-09-qq-integration 7b4b6542ceec9e0423befe413ca75b0ba8239c89
git am .\r13-09-qq-integration.patch
git log -3 --oneline
```

完成后先运行离线测试和迁移验证。此包不授权生产部署、真实 QQ 扫码/消息、付费模型调用或修改 R13-07/R13-08。
