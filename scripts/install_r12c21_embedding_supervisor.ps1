$ErrorActionPreference = 'Stop'

$RepoRoot = 'D:\AIGC\wmtewi'
$ConfigPath = Join-Path $env:LOCALAPPDATA 'WMTEWI\R12-C\worker-identity\r12c21-embedding-supervisor.json'
$TaskName = 'WMTEWI-R12-C-21-GTE-Supervisor'

if (-not (Test-Path -LiteralPath $ConfigPath -PathType Leaf)) {
    throw 'R12C21_EMBEDDING_CONFIG_MISSING'
}

$Config = Get-Content -LiteralPath $ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
$Python = [string]$Config.supervisor_python_executable
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw 'R12C21_EMBEDDING_PYTHON_MISSING'
}

$Existing = Get-ScheduledTask -TaskPath '\' -TaskName $TaskName -ErrorAction SilentlyContinue
if ($Existing) {
    throw 'R12C21_EMBEDDING_TASK_ALREADY_EXISTS'
}

$env:PYTHONPATH = $RepoRoot
Push-Location $RepoRoot
try {
    & $Python -u -m apps.local_model_worker.r12c_embedding_supervisor --config $ConfigPath --check-config
    if ($LASTEXITCODE -ne 0) {
        throw 'R12C21_EMBEDDING_CONFIG_VALIDATION_FAILED'
    }
} finally {
    Pop-Location
}

$User = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$Action = New-ScheduledTaskAction `
    -Execute $Python `
    -Argument "-u -m apps.local_model_worker.r12c_embedding_supervisor --config `"$ConfigPath`"" `
    -WorkingDirectory $RepoRoot
$Trigger = New-ScheduledTaskTrigger -AtLogOn -User $User
$Settings = New-ScheduledTaskSettingsSet `
    -MultipleInstances IgnoreNew `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -StartWhenAvailable
$Principal = New-ScheduledTaskPrincipal -UserId $User -LogonType Interactive -RunLevel Limited

Register-ScheduledTask `
    -TaskPath '\' `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Principal $Principal `
    -Description 'Supervise the loopback-only pinned R12-C GTE service for the current Windows user.' |
    Out-Null

$RegisteredTask = Get-ScheduledTask -TaskPath '\' -TaskName $TaskName -ErrorAction SilentlyContinue
if (-not $RegisteredTask) {
    throw 'R12C21_EMBEDDING_TASK_REGISTRATION_FAILED'
}

Write-Output "REGISTERED_TASK=$TaskName"
Write-Output 'TASK_NOT_STARTED_BY_INSTALLER=true'
