$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
$env:PYTHONPATH = (Join-Path (Get-Location) 'src')
if (-not (Test-Path '.venv\Scripts\python.exe')) { throw 'Run py -m venv .venv; .venv\Scripts\python.exe -m pip install -r requirements.txt first' }
& .venv\Scripts\python.exe -m dotbot @args
exit $LASTEXITCODE
