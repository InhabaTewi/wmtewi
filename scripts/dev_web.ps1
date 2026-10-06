[CmdletBinding()]
param(
    [int]$Port = 5173,
    [int]$BackendPort = 8000
)

$projectRoot = Split-Path -Parent $PSScriptRoot
$env:VITE_API_PROXY_TARGET = "http://127.0.0.1:$BackendPort"
Remove-Item Env:VITE_API_BASE_URL -ErrorAction SilentlyContinue
$npmCommand = Get-Command npm.cmd -ErrorAction SilentlyContinue
$npmPath = if ($npmCommand) { $npmCommand.Source } else { Join-Path $env:ProgramFiles "nodejs\npm.cmd" }
if (-not (Test-Path $npmPath)) { throw "npm.cmd was not found. Install Node.js LTS or add it to PATH." }
$env:Path = "$(Split-Path -Parent $npmPath);$env:Path"

Push-Location (Join-Path $projectRoot "apps\web")
try {
    & $npmPath run dev -- --host 127.0.0.1 --port $Port
}
finally {
    Pop-Location
}