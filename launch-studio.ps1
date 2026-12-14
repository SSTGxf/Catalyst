$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (!(Test-Path ".studio-venv\Scripts\python.exe")) {
    python -m venv .studio-venv
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
$python = ".studio-venv\Scripts\python.exe"
& $python -m pip install -r requirements-studio.txt -r requirements-profile.txt -r requirements-validation.txt
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $python -m studio.app
exit $LASTEXITCODE
