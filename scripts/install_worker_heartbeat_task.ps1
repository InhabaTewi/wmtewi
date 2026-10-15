# Installs (idempotently) the Windows Task Scheduler entry that starts the
# heartbeat-only worker at user logon, detached from any editor/terminal.
#
# Usage:
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_worker_heartbeat_task.ps1
#
# The task runs the launcher in a hidden window under the current user's
# account (no admin rights required), so no secrets are embedded in the task.

$ErrorActionPreference = 'Stop'

$TaskName     = 'InabaLocalWorkerHeartbeat'
$RepoRoot     = 'D:\AIGC\wmtewi'
$ServiceScript = Join-Path $RepoRoot 'scripts\windows_worker_heartbeat_service.ps1'

$principal = New-ScheduledTaskPrincipal `
    -UserId "$env:USERDOMAIN\$env:USERNAME" `
    -LogonType Interactive `
    -RunLevel Limited

# Trigger at logon; StartWhenAvailable covers missed triggers (e.g. resume from sleep).
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"

$action = New-ScheduledTaskAction `
    -Execute 'powershell.exe' `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$ServiceScript`"" `
    -WorkingDirectory $RepoRoot

$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Days 0) `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Principal $principal `
    -Settings $settings `
    -Description 'Heartbeat-only worker for the Windows local model node (windows-rtx5090-01). Never claims jobs.' `
    -Force | Out-Null

Write-Output "Scheduled task '$TaskName' installed."
