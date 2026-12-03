$ErrorActionPreference = "Stop"
$TaskName = "O3CloudCentralAgent"
$InstallDir = Join-Path $env:ProgramFiles "O3Cloud Central"
$DataDir = Join-Path $env:ProgramData "O3Cloud Central"
$ServiceScript = Join-Path $InstallDir "windows_service.py"
$TrayScript = Join-Path $InstallDir "tray.pyw"
$VenvPython = Join-Path $InstallDir "venv\Scripts\python.exe"

if (-not ([System.Security.Principal.WindowsPrincipal] [System.Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Execute este desinstalador em um PowerShell aberto como Administrador."
}
Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
Remove-ItemProperty -Path "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Run" -Name "O3CloudCentralTray" -ErrorAction SilentlyContinue
Stop-Service -Name $TaskName -Force -ErrorAction SilentlyContinue
if ((Test-Path -LiteralPath $VenvPython) -and (Test-Path -LiteralPath $ServiceScript)) {
    & $VenvPython $ServiceScript stop 2>$null
    & $VenvPython $ServiceScript remove 2>$null
}
Stop-Service -Name $TaskName -Force -ErrorAction SilentlyContinue
sc.exe delete $TaskName | Out-Null

$TrayProcesses = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($TrayScript, [StringComparison]::OrdinalIgnoreCase) -ge 0 }
foreach ($TrayProcess in $TrayProcesses) {
    Stop-Process -Id $TrayProcess.ProcessId -Force -ErrorAction SilentlyContinue
}
for ($Attempt = 0; $Attempt -lt 20; $Attempt++) {
    $RemainingTray = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($TrayScript, [StringComparison]::OrdinalIgnoreCase) -ge 0 }
    $RemainingService = Get-Service -Name $TaskName -ErrorAction SilentlyContinue
    if (-not $RemainingTray -and -not $RemainingService) { break }
    if ($RemainingService -and $RemainingService.Status -ne "Stopped") {
        Stop-Service -Name $TaskName -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Seconds 1
}
Remove-Item -LiteralPath $InstallDir -Recurse -Force -ErrorAction Stop
if (Test-Path -LiteralPath $InstallDir) {
    throw "O diretório do agente permaneceu após a desinstalação: $InstallDir"
}
$IdentityFiles = @(
    "agent.json", "agent.key", "agent.crt", "agent.ca.crt",
    "agent.idempotency", "agent.policy.json"
)
foreach ($Name in $IdentityFiles) {
    $Path = Join-Path $DataDir $Name
    if (Test-Path -LiteralPath $Path) {
        Remove-Item -LiteralPath $Path -Force -ErrorAction Stop
    }
}
Write-Host "Agente, serviço e credenciais locais removidos. Os logs permanecem em $DataDir. O registro no Manager passa para OFFLINE após até 3 minutos sem comunicação; para bloqueá-lo imediatamente, revogue o terminal no painel."
