[CmdletBinding()]
param(
    [int]$Port = 8000,
    [string]$DatabasePath = ".local\inaba-t09-dev.db",
    [string]$LocalConfigPath = ""
)

$projectRoot = Split-Path -Parent $PSScriptRoot
$databaseFullPath = Join-Path $projectRoot $DatabasePath
$databaseDirectory = Split-Path -Parent $databaseFullPath
New-Item -ItemType Directory -Path $databaseDirectory -Force | Out-Null

$env:APP_ENV = "test"
$env:ENABLE_DEV_AUTH = "true"
$env:QQ_CHANNEL_TOKEN = "dev-qq-channel-token"
$env:QQ_OUTBOUND_ENABLED = "false"
$env:QQ_NAPCAT_API_BASE_URL = ""
$env:QQ_NAPCAT_ACCESS_TOKEN = ""
$env:DATABASE_URL = "sqlite:///$($databaseFullPath -replace '\\', '/')"

if ($LocalConfigPath) {
    $configPath = if ([System.IO.Path]::IsPathRooted($LocalConfigPath)) {
        $LocalConfigPath
    }
    else {
        Join-Path $projectRoot $LocalConfigPath
    }
    if (-not (Test-Path $configPath -PathType Leaf)) {
        throw "Local QQ configuration file was not found."
    }

    $allowedSettings = @{
        "QQ_CHANNEL_TOKEN" = $true
        "QQ_OUTBOUND_ENABLED" = $true
        "QQ_NAPCAT_API_BASE_URL" = $true
        "QQ_NAPCAT_ACCESS_TOKEN" = $true
        "QQ_NAPCAT_TIMEOUT_SECONDS" = $true
    }
    foreach ($line in Get-Content $configPath) {
        $trimmed = $line.Trim()
        if (-not $trimmed -or $trimmed.StartsWith("#") -or $trimmed -notmatch "^([^=]+)=(.*)$") {
            continue
        }
        $name = $matches[1].Trim()
        if ($allowedSettings.ContainsKey($name)) {
            [Environment]::SetEnvironmentVariable($name, $matches[2].Trim(), "Process")
        }
    }
}

if ($env:QQ_OUTBOUND_ENABLED -notin @("true", "false")) {
    throw "QQ_OUTBOUND_ENABLED must be true or false."
}
if ($env:QQ_OUTBOUND_ENABLED -eq "true" -and (-not $env:QQ_NAPCAT_API_BASE_URL -or -not $env:QQ_NAPCAT_ACCESS_TOKEN)) {
    throw "Outbound NapCat requires a local API URL and access token in the private configuration file."
}

& (Join-Path $projectRoot ".venv\Scripts\python.exe") (Join-Path $projectRoot "scripts\local_e2e\run_t09_backend.py") --port $Port