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
if ($port -lt 1024 -or $port -gt 65535 -or $threads -lt 1 -or $threads -gt 16) {
    throw 'Invalid Embedding port or CPU thread count'
}
$pidFile = Join-Path $root 'r13-07-embedding.pid.json'
$stopFile = Join-Path $root 'r13-07-embedding.stop'
$worktree = Split-Path -Parent $PSScriptRoot
$base = "http://127.0.0.1:$port/v1"
$guard = [IO.File]::Open((Join-Path $root 'r13-07-embedding.ctl.lock'), 'OpenOrCreate', 'ReadWrite', 'None')

function Get-OwnedProcess {
    if (-not (Test-Path -LiteralPath $pidFile)) { return $null }
    $owned = Get-Content -LiteralPath $pidFile -Raw | ConvertFrom-Json
    $process = Get-Process -Id ([int]$owned.pid) -ErrorAction SilentlyContinue
    if ($process -and $owned.started -eq $process.StartTime.ToUniversalTime().Ticks) { return $process }
    return $null
}

function Get-EmbeddingStatus {
    $key = [IO.File]::ReadAllText($keyFile).Trim()
    return Invoke-RestMethod -Uri "$base/status" -Headers @{Authorization = "Bearer $key"} -TimeoutSec 2
}

function Show-Embedding {
    $owned = Get-OwnedProcess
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

function Start-Embedding {
    $process = Get-OwnedProcess
    if (-not $process) {
        if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
            throw 'Embedding port belongs to an unidentified listener'
        }
        if (Test-Path -LiteralPath $stopFile) { Remove-Item -LiteralPath $stopFile }
        $args = @('-u','-m','apps.local_model_worker.r12c_embedding_service','--model-directory',"`"$model`"",
                  '--api-key-file',"`"$keyFile`"",'--port',$port,'--device','cpu','--cpu-threads',$threads,
                  '--managed-stop')
        $process = Start-Process -FilePath $python -ArgumentList $args -WorkingDirectory $worktree -PassThru `
                   -WindowStyle Hidden -RedirectStandardOutput (Join-Path $root 'embedding.stdout.log') `
                   -RedirectStandardError (Join-Path $root 'embedding.stderr.log')
        @{pid=$process.Id;started=$process.StartTime.ToUniversalTime().Ticks} | ConvertTo-Json -Compress |
            Set-Content -LiteralPath $pidFile -Encoding ascii
    }
    $until = [DateTime]::UtcNow.AddSeconds(60)
    do {
        if (-not (Get-OwnedProcess)) { throw 'Embedding exited before readiness; check the private runtime log' }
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
    $process = Get-OwnedProcess
    if ($process) {
        Set-Content -LiteralPath $stopFile -Value 'stop' -Encoding ascii
        if (-not $process.WaitForExit(45000)) { throw 'Embedding drain timed out; stopped accepting requests' }
    }
    foreach ($file in @($pidFile, $stopFile)) {
        if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file }
    }
    Show-Embedding
}

try {
    switch ($Action) {
        'start' { Start-Embedding }
        'status' { Show-Embedding }
        'stop' { Stop-Embedding }
        'restart' { Stop-Embedding; Start-Embedding }
    }
} finally {
    $guard.Dispose()
}
