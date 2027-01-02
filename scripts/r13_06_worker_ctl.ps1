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
  stop   : 排空工作节点和管理的模型；保留现有 Core SSH 隧道。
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
    [switch]$EmbeddingOnly,
    [switch]$LocalCore,
    [switch]$SkipForward,
    [int]$LegacyIdleHandoffPid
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
if ($LocalCore -or $SkipForward) {
    if ($Core -notmatch '^http://127\.0\.0\.1:(\d+)$') {
        throw 'An external forward or LocalCore requires a separate loopback Core'
    }
    $requestedPort = [int]$Matches[1]
    $r1308 = $SkipForward -and $requestedPort -eq 25336 -and $WorkerId -cmatch '^r13-08-[a-z0-9-]+$'
    $r1309 = $SkipForward -and $requestedPort -eq 25346 -and $WorkerId -cmatch '^r13-09-[a-z0-9-]+$'
    $r1307 = $requestedPort -notin @($CoreTunnelPort,25336,25337,25346,25347) -and $WorkerId -cmatch '^r13-07-[a-z0-9-]+$'
    if (-not ($r1307 -or $r1308 -or $r1309)) {
        throw 'Core port and Worker identity do not belong to the same candidate'
    }
    $CoreHealthUrl = "$Core/health"
    $LogFile = Join-Path $Root "$WorkerId.log"
    $PidFile = Join-Path $Root "$WorkerId.pid"
    $WebEntry = $null
}
if ($LocalCore -and $SkipForward) { throw 'LocalCore and SkipForward cannot be used together' }
if ($LegacyIdleHandoffPid -and ($Action -ne 'stop' -or $LocalCore -or $SkipForward -or $EmbeddingOnly)) {
    throw 'LegacyIdleHandoffPid is limited to stopping a verified idle legacy Worker'
}

if (-not $EmbeddingConfig -and -not ($LocalCore -or $SkipForward)) {
    $defaultEmbedding = Join-Path $Root 'r13-07-embedding.json'
    if (Test-Path -LiteralPath $defaultEmbedding) { $EmbeddingConfig = $defaultEmbedding }
}
if ($LocalCore -and $EmbeddingConfig) {
    $spec = Get-Content -LiteralPath $EmbeddingConfig -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($spec.remote_socket) { throw 'LocalCore must not manage a remote Embedding tunnel' }
}
if ($EmbeddingOnly) {
    if (-not $EmbeddingConfig) { throw 'EmbeddingOnly requires an Embedding configuration' }
    & (Join-Path $PSScriptRoot 'r13_07_embedding_ctl.ps1') $Action -Config $EmbeddingConfig
    return
}
$embeddingManagementFailed = $false
if ($EmbeddingConfig -and $Action -eq 'status') {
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

function Get-ScopedStopFile {
    return [IO.Path]::ChangeExtension((Get-WorkerTokenPath), '.stop')
}

function Get-VerifiedOwner([int]$ExpectedPid) {
    $snapshot = Get-PoolSnapshot
    if (-not $snapshot -or [int]$snapshot.owner_pid -ne $ExpectedPid) {
        throw 'GPU snapshot owner changed'
    }
    $process = Get-CimInstance Win32_Process -Filter "ProcessId=$ExpectedPid"
    $live = Get-Process -Id $ExpectedPid
    $idPattern = '(?:^|\s)--worker-id\s+"?' + [regex]::Escape($WorkerId) + '"?(?:\s|$)'
    $corePattern = '(?:^|\s)--core\s+"?' + [regex]::Escape($Core) + '"?(?:\s|$)'
    if (-not $process -or $process.CommandLine -notmatch '\bscripts\.gpu_chat_worker\b' -or
        $process.CommandLine -notmatch $idPattern -or $process.CommandLine -notmatch $corePattern -or
        ($SkipForward -and $process.CommandLine -notmatch '(?:^|\s)--windows-cloud(?:\s|$)') -or
        @($snapshot.owner_identity).Count -ne 2 -or $process.ExecutablePath -ine $snapshot.owner_identity[0] -or
        [math]::Abs(([DateTimeOffset]::Parse([string]$snapshot.owner_identity[1]).UtcDateTime -
                    $live.StartTime.ToUniversalTime()).TotalMilliseconds) -ge 1) {
        throw 'GPU lock owner does not match the requested Worker and Core'
    }
    return $snapshot
}

function Stop-ScopedWorker([int]$ExpectedPid) {
    $owner = Get-Process -Id $ExpectedPid
    $null = Get-VerifiedOwner $ExpectedPid
    $stopFile = Get-ScopedStopFile
    Set-Content -LiteralPath $stopFile -Value 'stop' -Encoding ascii
    if (-not $owner.WaitForExit(180000)) { throw 'Worker drain timed out; resources were not force-stopped' }
    Remove-Item -LiteralPath $stopFile
    Write-Host 'WORKER_DRAINED (forward SSH preserved)'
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
        if ($LocalCore -or $SkipForward) {
            Write-Host 'TUNNEL=UNCHANGED (externally managed loopback Core)'
        } elseif (-not $tunnelPid) {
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
            if ($SkipForward) {
                $snap = Get-PoolSnapshot
                if ($snap -and $snap.owner_pid -and (Get-Process -Id $snap.owner_pid -ErrorAction SilentlyContinue)) {
                    $null = Get-VerifiedOwner ([int]$snap.owner_pid)
                }
            }
            try {
                & (Join-Path $PSScriptRoot 'r13_07_embedding_ctl.ps1') 'start' -Config $EmbeddingConfig
            } catch [System.Management.Automation.RuntimeException] {
                if ($SkipForward) { throw }
                Write-Warning ("EMBEDDING=DEGRADED ({0}); continuing with chat/voice" -f $_.Exception.GetType().Name)
            }
        } elseif (-not $SkipForward) {
            Write-Host 'EMBEDDING=NOT_CONFIGURED'
        }

        # [R9] 重复启动保护（owner_pid 存活则安全跳过，不产生重复实例）
        $snap = Get-PoolSnapshot
        if ($snap -and $snap.owner_pid) {
            $alive = Get-Process -Id $snap.owner_pid -ErrorAction SilentlyContinue
            if ($alive) {
                if ($LocalCore -or $SkipForward) { $null = Get-VerifiedOwner ([int]$snap.owner_pid) }
                if ($SkipForward -and (Get-CoreWorker).effective_status -notin @('ONLINE','BUSY')) {
                    throw 'The owned candidate Worker is running but its authenticated heartbeat is not online'
                }
                if ($SkipForward) {
                    Write-Host ("[3] WORKER_ALREADY_RUNNING pid={0}" -f $snap.owner_pid)
                    return
                }
                Write-Host ("[3] WORKER_ALREADY_RUNNING pid={0}（服务已在运行，未重复创建实例）" -f $snap.owner_pid)
                if ($WebEntry -and $OpenBrowser -and -not $NoBrowser) {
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
        if ($SkipForward) { $args += '--windows-cloud' }
        if ($Bootstrap) { $args += @('--bootstrap', "`"$Bootstrap`"") }
        $stopFile = Get-ScopedStopFile
        if (Test-Path -LiteralPath $stopFile) { Remove-Item -LiteralPath $stopFile }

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
            if ($SkipForward -and $proc.HasExited) { break }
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
        if (($LocalCore -or $SkipForward) -and -not $online) { throw 'Candidate Worker did not register and heartbeat' }
        if ($SkipForward) {
            $owned = Get-PoolSnapshot
            $null = Get-VerifiedOwner ([int]$owned.owner_pid)
            Set-Content -LiteralPath $PidFile -Value $owned.owner_pid -Encoding ascii
        }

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
        if ($WebEntry -and $OpenBrowser -and -not $NoBrowser) {
            Start-Process $WebEntry
            Write-Host "[6] WEB_OPEN=$WebEntry"
        } elseif (-not $SkipForward) {
            Write-Host "[6] WEB_ENTRY=$WebEntry (静默模式：未自动打开浏览器，人工启动请双击 启动未梦.cmd 或传 -OpenBrowser)"
        }

        if ($SkipForward) {
            Write-Host ("DONE start: worker_pid={0} core_health={1} online={2}" -f $owned.owner_pid, $healthy, $online)
        } else {
            Write-Host ("DONE start: worker_pid={0} tunnel_pid={1} core_health={2} online={3} log={4}" -f `
                $proc.Id, $tunnelPid, $healthy, $online, $LogFile)
        }
    }

    'stop' {
        $snap = Get-PoolSnapshot
        if ($SkipForward -and $snap -and (Get-Process -Id $snap.owner_pid -ErrorAction SilentlyContinue)) {
            $launchPid = if (Test-Path -LiteralPath $PidFile) { (Get-Content -LiteralPath $PidFile -Raw).Trim() }
            $ownerProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$($snap.owner_pid)"
            if (-not $launchPid -or
                ($launchPid -ne [string]$snap.owner_pid -and $launchPid -ne [string]$ownerProcess.ParentProcessId)) {
                Write-Host 'WORKER=OTHER_OWNER_PRESERVED'
                $snap = $null
            }
        }
        if ($LegacyIdleHandoffPid) {
            $owner = Get-Process -Id $LegacyIdleHandoffPid
            $wi = Get-CoreWorker
            if (-not $wi -or $wi.effective_status -ne 'ONLINE' -or $wi.current_task_id) {
                throw 'Cannot prove legacy Worker is idle on Core'
            }
            $snap = Get-VerifiedOwner $LegacyIdleHandoffPid
            if (@($snap.models | Where-Object { $_.active_requests -or $_.pid -or $_.loaded -or
                        $_.state -notin @('SUSPENDED','UNLOADED') }).Count) {
                throw 'Legacy model processes must already be drained and unloaded'
            }
            Stop-Process -Id $owner.Id -ErrorAction Stop
            if (-not $owner.WaitForExit(10000)) { throw 'Legacy Worker did not exit' }
            Write-Host 'LEGACY_IDLE_WORKER_STOPPED (SSH preserved)'
            return
        }
        if ($snap -and (Get-Process -Id $snap.owner_pid -ErrorAction SilentlyContinue)) {
            if (-not ($LocalCore -or $SkipForward -or $snap.supports_scoped_stop)) {
                throw 'Legacy Worker has no drain endpoint; verify its queue before requesting an explicit idle handoff'
            }
            Stop-ScopedWorker ([int]$snap.owner_pid)
        } else {
            Write-Host 'WORKER_NOT_RUNNING'
        }
        if (Test-Path -LiteralPath $PidFile) { Remove-Item -LiteralPath $PidFile }
        if ($EmbeddingConfig) {
            & (Join-Path $PSScriptRoot 'r13_07_embedding_ctl.ps1') 'stop' -Config $EmbeddingConfig
        }
    }

    'status' {
        # [R7] 综合只读状态（隧道 + Core 健康 + worker 注册/心跳 + 能力 + 池快照）
        $healthy = Test-CoreHealth
        Write-Host ("[2] CORE_HEALTH={0}" -f $(if ($healthy) { 'ok' } else { 'unreachable' }))
        if (-not $SkipForward) {
            $tunnelPid = Get-ListenerPid $CoreTunnelPort
            Write-Host ("[1] TUNNEL pid={0} (port {1})" -f $tunnelPid, $CoreTunnelPort)
        }

        try {
            $wi = Get-CoreWorker
            if ($wi) {
                Write-Host ("[4] WORKER status={0} effective={1} last_heartbeat={2}" -f `
                    $wi.status, $wi.effective_status, $wi.last_heartbeat_at)
                Write-Host ("[5] CAPABILITIES={0}" -f (@($wi.capabilities) -join ','))
                Write-Host ("    loaded_model={0} service_version={1}" -f $wi.loaded_model, $wi.service_version)
                Write-Host ("    current_task={0}" -f $wi.current_task_id)
            }
        } catch { Write-Host "[4] WORKER not queryable (no token or core unreachable)" }

        $snap = Get-PoolSnapshot
        if ($SkipForward -and $snap) {
            try { $null = Get-VerifiedOwner ([int]$snap.owner_pid) }
            catch [System.Management.Automation.RuntimeException] {
                Write-Host 'WORKER=NO_OWNED_GPU_SNAPSHOT'
                $snap = $null
            }
        }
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
        if (-not $SkipForward) { Write-Host ("[6] WEB_ENTRY=$WebEntry") }
    }
}
if ($embeddingManagementFailed) {
    throw 'Embedding management failed; see the status above and verify the private configuration and service log'
}
