$ErrorActionPreference = "Stop"
$Root = Join-Path $env:ProgramFiles "O3Cloud Central"
$Data = Join-Path $env:ProgramData "O3Cloud Central"
$Python = Join-Path $Root "venv\Scripts\python.exe"
$Agent = Join-Path $Root "o3central_agent.py"
$Config = Join-Path $Data "agent.json"
$Log = Join-Path $Data "agent.log"

while ($true) {
    & $Python $Agent --config $Config run *>> $Log
    if ($LASTEXITCODE -eq 0) { exit 0 }
    Start-Sleep -Seconds 15
}
