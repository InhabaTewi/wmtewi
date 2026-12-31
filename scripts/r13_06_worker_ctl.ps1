#Requires -Version 5.1
<#
.SYNOPSIS
  WMTEWI R13-06 Windows GPU 聊天工作节点 一键 启动 / 停止 / 状态检查 工具。

.DESCRIPTION
  封装 scripts.gpu_chat_worker.py 的启动、停止与只读状态检查。
  启动使用专用 venv (wmtewi-r13-03-rc1/.venv-win) 与 worktree PYTHONPATH，
  与运行中的池保持一致的运行方式。所有敏感凭据均不落盘于本脚本。

.PARAMETER Action
  start  : 后台启动工作节点（需已注册过 token；首次注册需配合 -Bootstrap）。
  stop   : 停止工作节点（先停 llama-server，再停工作进程）。
  status : 只读状态（池快照 + GPU 实时 + Core 健康）。

.EXAMPLE
  .\r13_06_worker_ctl.ps1 status
  .\r13_06_worker_ctl.ps1 start -WorkerId r13-06-web-01 -Core http://127.0.0.1:25316
  .\r13_06_worker_ctl.ps1 stop
#>
[CmdletBinding()]
param(
    [Parameter(Position = 0, Mandatory = $true)]
    [ValidateSet('start', 'stop', 'status')]
    [string]$Action,

    [string]$WorkerId = 'r13-06-web-01',
    [string]$Core     = 'http://127.0.0.1:25316',
    [string]$Bootstrap = '',
    [string]$Port     = '25122'
)

$ErrorActionPreference = 'Stop'

# --- 运行环境（与手动运行保持一致） ---
$Worktree = 'D:\AIGC\wmtewi-r13-06-integration'
$VenvPy   = 'D:/AIGC/wmtewi-r13-03-rc1/.venv-win/Scripts/python.exe'
$Root     = Join-Path $env:LOCALAPPDATA 'WMTEWI-R13-GPU'
$PidFile  = Join-Path $env:TEMP 'r13-06-worker.pid'
$LogFile  = Join-Path $env:TEMP 'r13-06-worker.log'

function Get-PoolSnapshot {
    $p = Join-Path $Root 'status.json'
    if (-not (Test-Path $p)) { return $null }
    return (Get-Content $p -Raw -Encoding UTF8 | ConvertFrom-Json)
}

function Get-ListenerPid([int]$Port) {
    $c = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
         Select-Object -First 1
    if ($c) { return $c.OwningProcess }
    return $null
}

function Stop-ProcessTree([int]$Pid) {
    if ($Pid -le 0) { return }
    Get-CimInstance Win32_Process -Filter "ParentProcessId=$Pid" -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-ProcessTree ([int]$_.ProcessId) }
    Stop-Process -Id $Pid -Force -ErrorAction SilentlyContinue
}

switch ($Action) {
    'start' {
        if (-not (Test-Path $VenvPy)) { throw "venv python missing: $VenvPy" }
        if (-not (Test-Path $Worktree)) { throw "worktree missing: $Worktree" }

        $snap = Get-PoolSnapshot
        if ($snap -and $snap.owner_pid) {
            $alive = Get-Process -Id $snap.owner_pid -ErrorAction SilentlyContinue
            if ($alive) { throw "GPU_POOL_BUSY: worker already running (pid $($snap.owner_pid))" }
        }

        $args = @('-u', '-m', 'scripts.gpu_chat_worker',
                  '--worker-id', $WorkerId, '--core', $Core)
        if ($Bootstrap) { $args += @('--bootstrap', $Bootstrap) }

        $env:PYTHONUTF8   = '1'
        $env:PYTHONPATH   = $Worktree
        $proc = Start-Process -FilePath $VenvPy -ArgumentList $args `
                -WorkingDirectory $Worktree -RedirectStandardOutput $LogFile `
                -RedirectStandardError ($LogFile + '.err') -PassThru -WindowStyle Hidden
        Set-Content -Path $PidFile -Value $proc.Id -Encoding ASCII
        Write-Host "STARTED worker_id=$WorkerId pid=$($proc.Id) core=$Core"
        Write-Host "log=$LogFile"
    }

    'stop' {
        $snap = Get-PoolSnapshot
        $llama = Get-ListenerPid ([int]$Port)
        if ($llama) { Stop-ProcessTree $llama; Write-Host "STOPPED llama-server pid=$llama (port $Port)" }

        $ownerPid = if ($snap -and $snap.owner_pid) { [int]$snap.owner_pid } else { 0 }
        if ($ownerPid -gt 0) { Stop-ProcessTree $ownerPid; Write-Host "STOPPED worker pid=$ownerPid" }

        if (Test-Path $PidFile) {
            $p = Get-Content $PidFile -ErrorAction SilentlyContinue
            if ($p -and $p -ne $ownerPid) { Stop-ProcessTree ([int]$p) }
            Remove-Item $PidFile -ErrorAction SilentlyContinue
        }
        if (-not $llama -and $ownerPid -eq 0) { Write-Host "NOT_RUNNING (no worker, no llama-server)" }
    }

    'status' {
        $snap = Get-PoolSnapshot
        if (-not $snap) { Write-Host "NO_SNAPSHOT (worker never started)"; exit 0 }
        $ownerAlive = Get-Process -Id $snap.owner_pid -ErrorAction SilentlyContinue
        $llama = Get-ListenerPid ([int]$Port)
        Write-Host ("run_id={0}" -f $snap.run_id)
        Write-Host ("worker_pid={0} alive={1}" -f $snap.owner_pid, [bool]$ownerAlive)
        Write-Host ("llama_pid={0} port={1}" -f $llama, $Port)
        Write-Host ("gpu total={0} used={1} free={2} reserve={3}" -f `
            $snap.gpu.total_mib, $snap.gpu.used_mib, $snap.gpu.free_mib, $snap.reserve_mib)
        foreach ($m in $snap.models) {
            Write-Host ("model {0}: state={1} loaded={2} pid={3} budget={4} active={5} error={6}" -f `
                $m.model_instance_id, $m.state, $m.loaded, $m.pid, $m.budget_mib, $m.active_requests, $m.error)
        }
    }
}
