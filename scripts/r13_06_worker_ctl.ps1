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
    [string]$Port     = '25122',

    # 默认不打开浏览器：一键启动/停止/重启必须可被自动化脚本反复调用而
    # 不干扰用户默认浏览器（验收要求 #5）。仅当人工显式传入 -OpenBrowser 时打开。
    # 兼容 -NoBrowser 显式静默参数（优先于 -OpenBrowser）。
    [switch]$OpenBrowser,
    [switch]$NoBrowser,
    [string]$EmbeddingConfig,
    [switch]$EmbeddingOnly
)

$ErrorActionPreference = 'Stop'

# --- 运行环境（与手动运行保持一致） ---
$Worktree = Split-Path -Parent $PSScriptRoot
$VenvPy   = 'D:/AIGC/wmtewi-r13-03-rc1/.venv-win/Scripts/python.exe'
$Root     = Join-Path $env:LOCALAPPDATA 'WMTEWI-R13-GPU'
$PidFile  = Join-Path $env:TEMP 'r13-06-worker.pid'
$LogFile  = Join-Path $env:TEMP 'r13-06-worker.log'

# --- SSH 隧道（要求 R1）---
$SshHost        = 'AliyunServer2'
$CoreTunnelPort = 25316
$CoreRemotePort = 25216
$WebTunnelPort  = 25317
$WebRemotePort  = 25217
$TunnelPidFile  = Join-Path $env:TEMP 'r13-06-tunnel.pid'
$WebEntry       = "http://127.0.0.1:$WebTunnelPort/tewi/"
$CoreHealthUrl  = "http://127.0.0.1:$CoreTunnelPort/health"

if (-not $EmbeddingConfig) {
    $defaultEmbedding = Join-Path $Root 'r13-07-embedding.json'
    if (Test-Path -LiteralPath $defaultEmbedding) { $EmbeddingConfig = $defaultEmbedding }
}
if ($EmbeddingOnly) {
    if (-not $EmbeddingConfig) { throw 'EmbeddingOnly requires an Embedding configuration' }
    & (Join-Path $PSScriptRoot 'r13_07_embedding_ctl.ps1') $Action -Config $EmbeddingConfig
    return
}
$embeddingManagementFailed = $false
if ($EmbeddingConfig -and $Action -ne 'start') {
    try {
        & (Join-Path $PSScriptRoot 'r13_07_embedding_ctl.ps1') $Action -Config $EmbeddingConfig
    } catch [System.Management.Automation.RuntimeException] {
        $embeddingManagementFailed = $true
        Write-Warning ("EMBEDDING={0}_FAILED ({1}); continuing Worker management" -f
            $Action.ToUpperInvariant(), $_.Exception.GetType().Name)
    }
}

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

function Stop-ProcessTree([int]$procId) {
    if ($procId -le 0) { return }
    Get-CimInstance Win32_Process -Filter "ParentProcessId=$procId" -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-ProcessTree ([int]$_.ProcessId) }
    Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
}

function Get-Sha256Hex([string]$s) {
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $hash = $sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($s))
    $sha.Dispose()
    return (-join ($hash | ForEach-Object { $_.ToString('x2') }))
}

# Worker token 文件路径 = Root / sha256("core|worker_id") + ".worker"（不打印内容）
function Get-WorkerTokenPath {
    $scope = "{0}|{1}" -f $Core.TrimEnd('/'), $WorkerId
    return (Join-Path $Root ((Get-Sha256Hex $scope) + '.worker'))
}

function Read-WorkerToken {
    $p = Get-WorkerTokenPath
    if (-not (Test-Path $p)) { return $null }
    return ((Get-Content $p -Raw -Encoding UTF8).Trim())
}

function Get-SshPath {
    $cmd = Get-Command ssh -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    return $null
}

function Test-CoreHealth {
    try {
        $r = Invoke-RestMethod -Uri $CoreHealthUrl -TimeoutSec 5
        return ($r.status -eq 'ok')
    } catch { return $false }
}

function Get-CoreWorker {
    $token = Read-WorkerToken
    if (-not $token) { return $null }
    $headers = @{ Authorization = "Bearer $token" }
    return (Invoke-RestMethod -Uri "$Core/api/workers/$WorkerId" -Headers $headers -TimeoutSec 5)
}

switch ($Action) {
    'start' {
        if (-not (Test-Path $VenvPy)) { throw "venv python missing: $VenvPy" }
        if (-not (Test-Path $Worktree)) { throw "worktree missing: $Worktree" }

        # [R1] SSH 隧道 自动检测/启动（端口 25316 未监听才启动；复用则标记为未拥有）
        $tunnelPid = Get-ListenerPid $CoreTunnelPort
        if (-not $tunnelPid) {
            $ssh = Get-SshPath
            if (-not $ssh) { throw "ssh not found in PATH" }
            $fwd1 = "127.0.0.1:{0}:127.0.0.1:{1}" -f $CoreTunnelPort, $CoreRemotePort
            $fwd2 = "127.0.0.1:{0}:127.0.0.1:{1}" -f $WebTunnelPort, $WebRemotePort
            $tunnelArgs = @('-N', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
                            '-o', 'ExitOnForwardFailure=yes', '-o', 'ServerAliveInterval=20',
                            '-o', 'ServerAliveCountMax=3',
                            '-L', $fwd1, '-L', $fwd2, $SshHost)
            $tp = Start-Process -FilePath $ssh -ArgumentList $tunnelArgs -PassThru -WindowStyle Hidden
            Set-Content -Path $TunnelPidFile -Value $tp.Id -Encoding ASCII
            $tunnelPid = $tp.Id
            Write-Host "[1] TUNNEL_STARTED pid=$tunnelPid (owned)"
            Start-Sleep -Seconds 3
        } else {
            Write-Host "[1] TUNNEL_REUSE pid=$tunnelPid (pre-existing, not owned)"
        }

        # [R2] Core 健康检查
        $healthy = Test-CoreHealth
        Write-Host ("[2] CORE_HEALTH={0}" -f $(if ($healthy) { 'ok' } else { 'FAIL' }))
        if (-not $healthy) { throw "Core health check failed at $CoreHealthUrl" }
        if ($EmbeddingConfig) {
            try {
                & (Join-Path $PSScriptRoot 'r13_07_embedding_ctl.ps1') 'start' -Config $EmbeddingConfig
            } catch [System.Management.Automation.RuntimeException] {
                Write-Warning ("EMBEDDING=DEGRADED ({0}); continuing with chat/voice" -f $_.Exception.GetType().Name)
            }
        } else {
            Write-Host 'EMBEDDING=NOT_CONFIGURED'
        }

        # [R9] 重复启动保护（owner_pid 存活则安全跳过，不产生重复实例）
        $snap = Get-PoolSnapshot
        if ($snap -and $snap.owner_pid) {
            $alive = Get-Process -Id $snap.owner_pid -ErrorAction SilentlyContinue
            if ($alive) {
                Write-Host ("[3] WORKER_ALREADY_RUNNING pid={0}（服务已在运行，未重复创建实例）" -f $snap.owner_pid)
                if ($OpenBrowser -and -not $NoBrowser) {
                    Start-Process $WebEntry
                    Write-Host "[6] WEB_OPEN=$WebEntry"
                } else {
                    Write-Host "[6] WEB_ENTRY=$WebEntry (静默模式：未自动打开浏览器)"
                }
                return
            }
        }

        # [R3] 启动 worker
        $args = @('-u', '-m', 'scripts.gpu_chat_worker',
                  '--worker-id', $WorkerId, '--core', $Core)
        if ($Bootstrap) { $args += @('--bootstrap', $Bootstrap) }

        $env:PYTHONUTF8   = '1'
        $env:PYTHONPATH   = $Worktree
        $proc = Start-Process -FilePath $VenvPy -ArgumentList $args `
                -WorkingDirectory $Worktree -RedirectStandardOutput $LogFile `
                -RedirectStandardError ($LogFile + '.err') -PassThru -WindowStyle Hidden
        Set-Content -Path $PidFile -Value $proc.Id -Encoding ASCII
        Write-Host "[3] WORKER_STARTED worker_id=$WorkerId pid=$($proc.Id)"

        # [R4] 注册 + 心跳确认（Core 视角 effective_status=ONLINE）
        $online = $false
        $hb = $null
        $workerInfo = $null
        for ($i = 0; $i -lt 30; $i++) {
            Start-Sleep -Seconds 2
            try {
                $workerInfo = Get-CoreWorker
                if ($workerInfo -and $workerInfo.effective_status -eq 'ONLINE') {
                    $online = $true
                    $hb = $workerInfo.last_heartbeat_at
                    break
                }
            } catch { }
        }
        Write-Host ("[4] REGISTER_HEARTBEAT={0} last_heartbeat={1}" -f `
            $(if ($online) { 'ONLINE' } else { 'NOT_ONLINE' }), $hb)

        # [R5] 能力确认
        if ($workerInfo) {
            Write-Host ("[5] CAPABILITIES={0}" -f (@($workerInfo.capabilities) -join ','))
            Write-Host ("    capability_statuses={0}" -f `
                (($workerInfo.capability_statuses.PSObject.Properties | ForEach-Object { "$($_.Name)=$($_.Value)" }) -join ','))
        } else {
            Write-Host "[5] CAPABILITIES=unknown"
        }

        # [R6] Web 入口（默认不打开浏览器，避免自动化反复打开用户默认浏览器；
        # 仅人工显式传入 -OpenBrowser 且未传 -NoBrowser 时打开，验收要求 #5）
        if ($OpenBrowser -and -not $NoBrowser) {
            Start-Process $WebEntry
            Write-Host "[6] WEB_OPEN=$WebEntry"
        } else {
            Write-Host "[6] WEB_ENTRY=$WebEntry (静默模式：未自动打开浏览器，人工启动请双击 启动未梦.cmd 或传 -OpenBrowser)"
        }

        Write-Host ("DONE start: worker_pid={0} tunnel_pid={1} core_health={2} online={3} log={4}" -f `
            $proc.Id, $tunnelPid, $healthy, $online, $LogFile)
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

        # [R8] 安全停止本工具拥有的隧道；复用/未知隧道保留
        if (Test-Path $TunnelPidFile) {
            $tp = Get-Content $TunnelPidFile -ErrorAction SilentlyContinue
            if ($tp) {
                $tproc = Get-Process -Id ([int]$tp) -ErrorAction SilentlyContinue
                if ($tproc -and $tproc.ProcessName -match 'ssh') {
                    Stop-ProcessTree ([int]$tp)
                    Write-Host "STOPPED own tunnel pid=$tp"
                }
            }
            Remove-Item $TunnelPidFile -ErrorAction SilentlyContinue
        } else {
            $stillListening = Get-ListenerPid $CoreTunnelPort
            if ($stillListening) { Write-Host "TUNNEL_PRESERVED pid=$stillListening (not owned by this tool)" }
        }

        if (-not $llama -and $ownerPid -eq 0) { Write-Host "NOT_RUNNING (no worker, no llama-server)" }
    }

    'status' {
        # [R7] 综合只读状态（隧道 + Core 健康 + worker 注册/心跳 + 能力 + 池快照）
        $healthy = Test-CoreHealth
        Write-Host ("[2] CORE_HEALTH={0}" -f $(if ($healthy) { 'ok' } else { 'unreachable' }))
        $tunnelPid = Get-ListenerPid $CoreTunnelPort
        Write-Host ("[1] TUNNEL pid={0} (port {1})" -f $tunnelPid, $CoreTunnelPort)

        try {
            $wi = Get-CoreWorker
            if ($wi) {
                Write-Host ("[4] WORKER status={0} effective={1} last_heartbeat={2}" -f `
                    $wi.status, $wi.effective_status, $wi.last_heartbeat_at)
                Write-Host ("[5] CAPABILITIES={0}" -f (@($wi.capabilities) -join ','))
                Write-Host ("    loaded_model={0} service_version={1}" -f $wi.loaded_model, $wi.service_version)
            }
        } catch { Write-Host "[4] WORKER not queryable (no token or core unreachable)" }

        $snap = Get-PoolSnapshot
        if (-not $snap) { Write-Host "NO_SNAPSHOT (worker never started)" } else {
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
        Write-Host ("[6] WEB_ENTRY=$WebEntry")
    }
}
if ($embeddingManagementFailed) {
    throw 'Embedding management failed; see the status above and verify the private configuration and service log'
}
