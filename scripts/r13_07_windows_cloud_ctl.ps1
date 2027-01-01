#Requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Position=0, Mandatory=$true)]
    [ValidateSet('start','stop','status','open','forward')]
    [string]$Action,
    [switch]$NoBrowser,
    [switch]$OpenBrowser
)

$ErrorActionPreference = 'Stop'
$OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$root = Join-Path $env:LOCALAPPDATA 'WMTEWI-R13-07-W03'
$identity = Join-Path $root 'identity'
$config = Join-Path $identity 'candidate.json'
if (-not (Test-Path -LiteralPath $config -PathType Leaf)) {
    throw 'Missing private candidate.json. See the Windows cloud handoff; no legacy services were changed.'
}
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User
foreach ($path in $root, $identity, $config) {
    $item = Get-Item -LiteralPath $path
    $acl = Get-Acl -LiteralPath $path
    if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -ne $sid.Value -or
        @($acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier]) |
          Where-Object {$_.IdentityReference.Value -ne $sid.Value}).Count) {
        throw 'Candidate configuration and state must be private and non-linked.'
    }
}
$spec = Get-Content -LiteralPath $config -Raw -Encoding UTF8 | ConvertFrom-Json
$webSha = if ($spec.PSObject.Properties['web_sha']) { $spec.web_sha } else { $spec.core_sha }
$ports = @($spec.core_local_port, $spec.web_local_port, $spec.core_remote_port, $spec.web_remote_port)
if (@($ports | Where-Object { ($_ -isnot [int] -and $_ -isnot [long]) -or $_ -lt 1024 -or $_ -gt 65535 -or
    $_ -in @(25216,25217,25316,25317) }).Count -or ($ports | Select-Object -Unique).Count -ne 4 -or
    $spec.worker_id -cnotmatch '^r13-07-[a-z0-9-]+$' -or
    $spec.core_sha -cnotmatch '^[a-f0-9]{40}$' -or $webSha -cnotmatch '^[a-f0-9]{40}$' -or
    $spec.web_path -cnotmatch '^/(?:[a-zA-Z0-9_-]+/)+$') {
    throw 'Invalid R13-07 candidate identity, source pin, or loopback endpoint.'
}
$core = "http://127.0.0.1:$($spec.core_local_port)"
$web = "http://127.0.0.1:$($spec.web_local_port)$($spec.web_path)"
$embedding = Join-Path $identity 'r13-07-embedding.json'
$worker = Join-Path $PSScriptRoot 'r13_06_worker_ctl.ps1'
$tunnelState = Join-Path $identity 'forward.json'
$timeout = 8

function Get-PortListeners([int]$Port) {
    @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
}

function Get-OwnedTunnel {
    if (-not (Test-Path -LiteralPath $tunnelState -PathType Leaf)) { return }
    $state = Get-Content -LiteralPath $tunnelState -Raw -Encoding UTF8 | ConvertFrom-Json
    $process = Get-Process -Id ([int]$state.pid) -ErrorAction SilentlyContinue
    if (-not $process) { return }
    if ($process.StartTime.ToUniversalTime().Ticks.ToString() -ne $state.started) { return }
    if ($process.Path -ine $state.executable -or $state.core -ne $core -or $state.web -ne $web) {
        throw 'Forward identity or endpoints changed; stop with the original private profile.'
    }
    return $process
}

function Test-ForwardOwner($Process) {
    if (-not $Process) { return $false }
    foreach ($port in $ports[0..1]) {
        $listeners = @(Get-PortListeners $port)
        if ($listeners.Count -ne 1 -or $listeners[0].LocalAddress -ne '127.0.0.1' -or
            $listeners[0].OwningProcess -ne $Process.Id) { return $false }
    }
    return $true
}

function Assert-CandidateEndpoints {
    if (-not (Test-ForwardOwner (Get-OwnedTunnel))) { throw 'Candidate forward is not ready or owned.' }
    $health = Invoke-RestMethod -Uri "$core/health" -TimeoutSec $timeout
    if ($health.service -ne 'inaba-core' -or $health.status -ne 'ok') { throw 'Candidate Core failed its health check.' }
    $build = Invoke-RestMethod -Uri "${web}build-info.json" -TimeoutSec $timeout
    if ($build.commit -ne $webSha -or $build.app_base -ne $spec.web_path -or
        $build.api_base -ne $spec.web_path.TrimEnd('/')) {
        throw 'Candidate Web identity does not match the pinned release.'
    }
}

function Get-CandidateCloudState {
    $probe = Join-Path $PSScriptRoot 'r13_07_windows_cloud_probe.sh'
    $command = "tr -d '\r' | LC_ALL=C sed '1s/^\xef\xbb\xbf//' | bash -s -- $($spec.core_sha) $($spec.core_remote_port) $($spec.worker_id)"
    $source = (Get-Content -LiteralPath $probe -Raw -Encoding UTF8).TrimStart([char]0xFEFF)
    $result = $source |
        & ssh.exe -T -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10 AliyunServer2 $command
    if ($LASTEXITCODE -ne 0) { throw 'Candidate Core identity or authenticated reverse probe failed.' }
    return @($result | Where-Object { $_ -match '^(REVERSE_GTE|PERSONAL_GTE_ENABLED|PERSONAL_BACKGROUND_WORK_ENABLED)=' })
}

function Start-Forward {
    $process = Get-OwnedTunnel
    if (-not $process) {
        foreach ($port in $ports[0..1]) {
            if (@(Get-PortListeners $port).Count) { throw 'A candidate port is owned by another process.' }
        }
        $ssh = (Get-Command ssh.exe -CommandType Application).Source
        $args = @('-N','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ExitOnForwardFailure=yes',
                  '-o','ConnectTimeout=10','-o','ServerAliveInterval=10','-o','ServerAliveCountMax=3',
                  '-L',("127.0.0.1:{0}:127.0.0.1:{1}" -f $ports[0],$ports[2]),
                  '-L',("127.0.0.1:{0}:127.0.0.1:{1}" -f $ports[1],$ports[3]),'AliyunServer2')
        $process = Start-Process -FilePath $ssh -ArgumentList $args -PassThru -WindowStyle Hidden
        @{pid=$process.Id;started=$process.StartTime.ToUniversalTime().Ticks.ToString();executable=$ssh;core=$core;web=$web} |
            ConvertTo-Json -Compress | Set-Content -LiteralPath $tunnelState -Encoding ascii
    }
    $deadline = [DateTime]::UtcNow.AddSeconds(15)
    while (-not (Test-ForwardOwner $process)) {
        if ($process.HasExited -or [DateTime]::UtcNow -ge $deadline) { throw 'Candidate forward could not bind both ports.' }
        Start-Sleep -Milliseconds 250
    }
    Assert-CandidateEndpoints
    Write-Host 'CANDIDATE_FORWARD=READY'
}

function Stop-Forward {
    $process = Get-OwnedTunnel
    if ($process) {
        Stop-Process -Id $process.Id -ErrorAction Stop
        if (-not $process.WaitForExit(5000)) { throw 'Owned candidate forward did not stop.' }
    }
    if (Test-Path -LiteralPath $tunnelState -PathType Leaf) { Remove-Item -LiteralPath $tunnelState }
}

$argsWorker = @{
    Core=$core; WorkerId=$spec.worker_id; SkipForward=$true; NoBrowser=$true; EmbeddingConfig=$embedding
}
$lock = [IO.File]::Open((Join-Path $identity 'candidate.ctl.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
try {
    switch ($Action) {
        'forward' { Start-Forward }
        'start' {
            Start-Forward
            & (Join-Path $PSScriptRoot 'r13_07_embedding_ctl.ps1') start -Config $embedding
            $deadline = [DateTime]::UtcNow.AddSeconds(30)
            do {
                $state = @(Get-CandidateCloudState)
                if ($state -contains 'REVERSE_GTE=READY') { break }
                if ($state -contains 'REVERSE_GTE=UNAUTHORIZED') { throw 'The current Core GTE credential was rejected.' }
                Start-Sleep -Seconds 2
            } while ([DateTime]::UtcNow -lt $deadline)
            $state | Write-Host
            if ($state -notcontains 'REVERSE_GTE=READY') { throw 'Core could not authenticate to the managed GTE service.' }
            $argsWorker.Bootstrap = Join-Path $identity 'worker-bootstrap.key'
            $argsWorker.Remove('EmbeddingConfig')
            & $worker start @argsWorker
            Write-Host "CANDIDATE_WEB=$web"
            if ($OpenBrowser -and -not $NoBrowser) { Start-Process $web }
        }
        'stop' { & $worker stop @argsWorker; Stop-Forward }
        'status' {
            Write-Host "CANDIDATE_WORKER=$($spec.worker_id)"
            try {
                Assert-CandidateEndpoints
                Write-Host 'CANDIDATE_FORWARD=READY CORE=OK WEB=OK'
                Get-CandidateCloudState | Write-Host
            }
            catch [System.Management.Automation.RuntimeException] {
                Write-Warning 'Candidate forward/Core/Web readiness could not be verified.'
            }
            & $worker status @argsWorker
            Write-Host "CANDIDATE_WEB=$web"
        }
        'open' {
            Assert-CandidateEndpoints
            Write-Host "CANDIDATE_WEB=$web"
            if (-not $NoBrowser) { Start-Process $web }
        }
    }
} finally {
    $lock.Dispose()
}
