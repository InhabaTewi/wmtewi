#Requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true, Position=0)]
    [ValidateSet('start','stop','status','restart')]
    [string]$Action,
    [Parameter(Mandatory=$true)]
    [string]$Config
)

$ErrorActionPreference = 'Stop'
$configPath = (Resolve-Path -LiteralPath $Config).Path
$root = Split-Path -Parent $configPath
$spec = Get-Content -LiteralPath $configPath -Raw -Encoding UTF8 | ConvertFrom-Json
$python = (Resolve-Path -LiteralPath $spec.python).Path
$model = (Resolve-Path -LiteralPath $spec.model_directory).Path
$keyFile = Join-Path $root 'embedding.key'
if (-not (Test-Path -LiteralPath $keyFile -PathType Leaf)) {
    throw 'Embedding credential file is missing from the private configuration directory'
}
$port = [int]$spec.port
$threads = [int]$spec.cpu_threads
$remoteSocket = [string]$spec.remote_socket
$socketUid = $spec.remote_socket_uid
if ($port -lt 1024 -or $port -gt 65535 -or $threads -lt 1 -or $threads -gt 16) {
    throw 'Invalid Embedding port or CPU thread count'
}
if ($remoteSocket -and $remoteSocket -cnotmatch '\A/(?:[A-Za-z0-9_-]+/)+[A-Za-z0-9_-]+\.sock\z') {
    throw 'Invalid remote Embedding Unix socket path'
}
$pidFile = Join-Path $root 'r13-07-embedding.pid.json'
$stopFile = Join-Path $root 'r13-07-embedding.stop'
$tunnelPidFile = Join-Path $root 'r13-07-embedding-tunnel.pid.json'
$tunnelStopFile = Join-Path $root 'r12c14-embedding-tunnel.stop'
$launcher = Join-Path $PSScriptRoot 'r13_07_launch_embedding_process.py'
$base = "http://127.0.0.1:$port/v1"
$guard = [IO.File]::Open((Join-Path $root 'r13-07-embedding.ctl.lock'), 'OpenOrCreate', 'ReadWrite', 'None')

function Get-OwnedProcess([string]$IdentityFile) {
    if (-not (Test-Path -LiteralPath $IdentityFile)) { return $null }
    $owned = Get-Content -LiteralPath $IdentityFile -Raw | ConvertFrom-Json
    $process = Get-Process -Id ([int]$owned.pid) -ErrorAction SilentlyContinue
    if ($process -and $owned.started -eq $process.StartTime.ToUniversalTime().Ticks) { return $process }
    return $null
}

function Save-OwnedProcess($Process, [string]$IdentityFile) {
    @{pid=$Process.Id;started=$Process.StartTime.ToUniversalTime().Ticks} | ConvertTo-Json -Compress |
        Set-Content -LiteralPath $IdentityFile -Encoding ascii
}

function Start-OwnedProcess([string]$Module, [string]$LogPrefix, [string[]]$Arguments) {
    $idOutput = & $python $launcher (Join-Path $root "$LogPrefix.stdout.log") `
                                   (Join-Path $root "$LogPrefix.stderr.log") $Module @Arguments
    if ($LASTEXITCODE -ne 0 -or $idOutput -notmatch '^\d+$') {
        throw 'Unable to launch an owned Embedding process'
    }
    return Get-Process -Id ([int]$idOutput)
}

function Get-EmbeddingStatus {
    $key = [IO.File]::ReadAllText($keyFile).Trim()
    return Invoke-RestMethod -Uri "$base/status" -Headers @{Authorization = "Bearer $key"} -TimeoutSec 2
}

function Show-Embedding {
    $owned = Get-OwnedProcess $pidFile
    if (-not $owned) { Write-Host 'EMBEDDING=STOPPED'; return }
    try {
        $status = Get-EmbeddingStatus
    } catch [System.Net.WebException] {
        Write-Host 'EMBEDDING=NOT_READY (status request failed)'
        return
    }
    Write-Host ("EMBEDDING={0} model_ready={1} device={2} dimensions={3} active={4} queued={5} failed={6} last={7}" -f
        $status.state, $status.model_ready, $status.device, $status.dimensions, $status.active_requests,
        $status.queued_requests, $status.failed, $status.last_inference)
}

function Show-Tunnel {
    if (Get-OwnedProcess $tunnelPidFile) {
        Write-Host 'EMBEDDING_TUNNEL=SUPERVISING (Core container reachability not checked)'
    } elseif ($remoteSocket) {
        Write-Host 'EMBEDDING_TUNNEL=STOPPED'
    } else {
        Write-Host 'EMBEDDING_TUNNEL=NOT_CONFIGURED'
    }
}

function Start-Tunnel {
    if ($remoteSocket -and -not (Get-OwnedProcess $tunnelPidFile)) {
        if (Test-Path -LiteralPath $tunnelStopFile) { Remove-Item -LiteralPath $tunnelStopFile }
        $args = @('--identity-directory',$root,'--remote-socket',$remoteSocket,'--local-port',$port)
        if ($null -ne $socketUid) { $args += @('--socket-uid', [string]$socketUid) }
        $process = Start-OwnedProcess 'scripts.windows_r12c14_embedding_tunnel' 'embedding-tunnel' $args
        Save-OwnedProcess $process $tunnelPidFile
        if ($process.WaitForExit(1000)) { throw 'Embedding tunnel supervisor exited; check the private runtime log' }
    }
    Show-Tunnel
}

function Stop-Tunnel {
    $process = Get-OwnedProcess $tunnelPidFile
    if ($process) {
        Set-Content -LiteralPath $tunnelStopFile -Value 'stop' -Encoding ascii
        if (-not $process.WaitForExit(25000)) { throw 'Embedding tunnel supervisor did not stop before its deadline' }
    }
    foreach ($file in @($tunnelPidFile, $tunnelStopFile)) {
        if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file }
    }
    Show-Tunnel
}

function Start-Embedding {
    $process = Get-OwnedProcess $pidFile
    if (-not $process) {
        if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
            throw 'Embedding port belongs to an unidentified listener'
        }
        if (Test-Path -LiteralPath $stopFile) { Remove-Item -LiteralPath $stopFile }
        $process = Start-OwnedProcess 'apps.local_model_worker.r12c_embedding_service' 'embedding' `
            @('--model-directory',$model,'--api-key-file',$keyFile,'--port',$port,
              '--device','cpu','--cpu-threads',$threads,'--managed-stop')
        Save-OwnedProcess $process $pidFile
    }
    $until = [DateTime]::UtcNow.AddSeconds(60)
    do {
        if (-not (Get-OwnedProcess $pidFile)) { throw 'Embedding exited before readiness; check the private runtime log' }
        try {
            $status = Get-EmbeddingStatus
            if ($status.state -eq 'HTTP_READY' -and $status.model_ready -and $status.dimensions -eq 1536 -and
                $status.last_inference -eq 'PASS') { Show-Embedding; return }
        } catch [System.Net.WebException] {
            # The process binds only after pinned weights pass the real warmup.
        }
        Start-Sleep -Milliseconds 300
    } while ([DateTime]::UtcNow -lt $until)
    throw 'Embedding did not pass the readiness deadline'
}

function Stop-Embedding {
    $process = Get-OwnedProcess $pidFile
    if ($process) {
        Set-Content -LiteralPath $stopFile -Value 'stop' -Encoding ascii
        if (-not $process.WaitForExit(45000)) { throw 'Embedding drain timed out; stopped accepting requests' }
    }
    foreach ($file in @($pidFile, $stopFile)) {
        if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file }
    }
    Show-Embedding
}

function Stop-ManagedEmbedding {
    try { Stop-Tunnel } finally { Stop-Embedding }
}

try {
    switch ($Action) {
        'start' { Start-Embedding; Start-Tunnel }
        'status' { Show-Embedding; Show-Tunnel }
        'stop' { Stop-ManagedEmbedding }
        'restart' { Stop-ManagedEmbedding; Start-Embedding; Start-Tunnel }
    }
} finally {
    $guard.Dispose()
}
