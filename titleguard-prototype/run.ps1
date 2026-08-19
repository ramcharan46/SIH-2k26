$ErrorActionPreference = "Stop"
$projectDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path
$workspaceDirectory = Split-Path -Parent $projectDirectory
$env:PRGI_CSV_PATH = Join-Path $workspaceDirectory "prgi_registered_titles_all.csv"

Set-Location -LiteralPath $projectDirectory
Write-Host "Starting TitleGuard at http://127.0.0.1:8000" -ForegroundColor Cyan
Write-Host "The first startup builds indexes for the complete PRGI CSV." -ForegroundColor DarkGray
python -m uvicorn app:app --host 127.0.0.1 --port 8000

