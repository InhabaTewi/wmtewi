[CmdletBinding()]
param()

$projectRoot = Split-Path -Parent $PSScriptRoot
$npmCommand = Get-Command npm.cmd -ErrorAction SilentlyContinue
$npmPath = if ($npmCommand) { $npmCommand.Source } else { Join-Path $env:ProgramFiles "nodejs\npm.cmd" }
if (-not (Test-Path $npmPath)) { throw "npm.cmd was not found. Install Node.js LTS or add it to PATH." }
$env:Path = "$(Split-Path -Parent $npmPath);$env:Path"
Push-Location $projectRoot
try {
    & .\.venv\Scripts\python.exe -m pytest tests\test_t09_smoke.py tests\test_user_auth_api.py tests\test_user_chat_api.py tests\test_admin_api.py tests\test_qq_channel_api.py tests\test_qq_outbound_api.py -q
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Push-Location apps\web
    try {
        & $npmPath run lint
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        & $npmPath run typecheck
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        & $npmPath run test
        exit $LASTEXITCODE
    }
    finally {
        Pop-Location
    }
}
finally {
    Pop-Location
}