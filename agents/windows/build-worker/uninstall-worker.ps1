$ErrorActionPreference = "Stop"
if (-not ([System.Security.Principal.WindowsPrincipal] [System.Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Abra o PowerShell como Administrador para remover o serviço."
}
$InstallDir = Join-Path $env:ProgramFiles "O3Cloud Central Build Worker"
$VenvPython = Join-Path $InstallDir "venv\Scripts\python.exe"
$ServiceScript = Join-Path $InstallDir "worker_service.py"
if (Test-Path $VenvPython) {
    & $VenvPython $ServiceScript stop 2>$null
    & $VenvPython $ServiceScript remove 2>$null
}
Write-Host "Serviço removido. A configuração e os logs foram preservados em $env:ProgramData\O3Cloud Central Build Worker. Apague essa pasta manualmente quando não precisar mais deles."
