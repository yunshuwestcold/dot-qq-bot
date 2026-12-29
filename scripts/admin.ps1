$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Join-Path $PSScriptRoot '..')
if (Test-Path '.venv\Scripts\python.exe') {
    & .\.venv\Scripts\python.exe -I .\scripts\admin.py
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 -I .\scripts\admin.py
} else {
    & python -I .\scripts\admin.py
}
exit $LASTEXITCODE
