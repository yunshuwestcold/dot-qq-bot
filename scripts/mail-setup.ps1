$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Join-Path $PSScriptRoot '..')
if (Test-Path '.venv\Scripts\python.exe') {
    & .\.venv\Scripts\python.exe -I .\scripts\mail_setup.py
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 -I .\scripts\mail_setup.py
} else {
    & python -I .\scripts\mail_setup.py
}
exit $LASTEXITCODE
