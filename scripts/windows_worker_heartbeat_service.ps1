# Background launcher for the Windows local worker heartbeat.
#
# Runs the heartbeat-only worker (claim="NONE") detached from any editor/terminal:
#   - single-instance guard (WMI process check + the worker's own file lock)
#   - auto-restart on crash (with a short delay)
#   - log redirection to a file for diagnostics
#
# Intended to be launched by Windows Task Scheduler at user logon. It never
# claims inference jobs and never trains.

$ErrorActionPreference = 'Stop'

$RepoRoot        = 'D:\AIGC\wmtewi'
$WorkerDir       = 'D:\inaba-local-model\worker'
$LogDir          = 'D:\inaba-local-model\logs'
$Python          = Join-Path $RepoRoot '.venv\Scripts\python.exe'
$HeartbeatScript = Join-Path $RepoRoot 'scripts\windows_worker_heartbeat.py'
$LogFile         = Join-Path $LogDir 'worker-heartbeat.service.log'
$RestartDelaySec = 10

function Write-Log {
    param([string]$Message)
    "$((Get-Date).ToString('o')) $Message" | Out-File -FilePath $LogFile -Append -Encoding utf8
}

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

# Single-instance guard: do not start if a heartbeat worker is already running.
$existing = Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -match 'windows_worker_heartbeat\.py' }
if ($existing) {
    Write-Log "HEARTBEAT_ALREADY_RUNNING pid=$($existing.ProcessId)"
    exit 0
}

while ($true) {
    Write-Log "HEARTBEAT_START"
    Push-Location $WorkerDir
    try {
        $env:PYTHONPATH = $RepoRoot
        [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
        & $Python $HeartbeatScript *>> $LogFile
        $code = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    Write-Log "HEARTBEAT_EXIT code=$code"

    # Exit code 0 means "another instance already holds the lock" (clean,
    # no restart needed). Any other exit is a crash -> restart.
    if ($code -eq 0) {
        break
    }

    Write-Log "HEARTBEAT_RESTART_IN ${RestartDelaySec}s"
    Start-Sleep -Seconds $RestartDelaySec
}
