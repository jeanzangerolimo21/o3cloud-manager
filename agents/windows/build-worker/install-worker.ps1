param(
    [Parameter(Mandatory = $true)]
    [string]$ManagerUrl,
    [string]$ISCCPath = (Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe")
)

$ErrorActionPreference = "Stop"
$ManagerUrl = $ManagerUrl.TrimEnd('/')
if ($ManagerUrl -notmatch '^https://[^/]+$') {
    throw "Use a URL HTTPS raiz do Manager, por exemplo https://o3manager.exemplo.com.br."
}
if (-not (Test-Path -LiteralPath $ISCCPath -PathType Leaf)) {
    throw "ISCC.exe não encontrado em '$ISCCPath'. Informe o caminho correto usando -ISCCPath."
}
if (-not ([System.Security.Principal.WindowsPrincipal] [System.Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Abra o PowerShell como Administrador para instalar o serviço."
}

$SecureToken = Read-Host "Cole o mesmo O3CENTRAL_BUILD_WORKER_TOKEN configurado no Manager" -AsSecureString
$TokenPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($SecureToken)
try {
    $WorkerToken = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($TokenPointer)
    if ($WorkerToken.Length -lt 40) { throw "O token do worker precisa ter pelo menos 40 caracteres." }
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($TokenPointer)
    Remove-Variable SecureToken -ErrorAction SilentlyContinue
}

$PythonCandidates = @(
    (Join-Path $env:ProgramFiles "Python312\python.exe"),
    (Join-Path $env:ProgramFiles "Python 3.12\python.exe")
)
foreach ($RegistryPath in @(
    "HKLM:\SOFTWARE\Python\PythonCore\3.12\InstallPath",
    "HKLM:\SOFTWARE\WOW6432Node\Python\PythonCore\3.12\InstallPath"
)) {
    if (Test-Path $RegistryPath) {
        $InstallPath = (Get-Item $RegistryPath).GetValue("")
        if ($InstallPath) { $PythonCandidates += (Join-Path $InstallPath "python.exe") }
    }
}
$PythonExe = $PythonCandidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
if (-not $PythonExe -or $PythonExe -notlike "$env:ProgramFiles\*") {
    throw "Python 3.12 x64 para todos os usuários não foi localizado em Program Files. Instale-o em C:\Program Files\Python312 e execute novamente. O launcher py.exe pode preferir uma instalação por usuário."
}
& $PythonExe -c "import sys; assert sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32"
if ($LASTEXITCODE -ne 0) { throw "A instalação Python encontrada não é Python 3.12 x64 válido." }

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$InstallDir = Join-Path $env:ProgramFiles "O3Cloud Central Build Worker"
$DataDir = Join-Path $env:ProgramData "O3Cloud Central Build Worker"

$ExistingService = Get-Service -Name "O3CloudCentralBuildWorker" -ErrorAction SilentlyContinue
if ($ExistingService) {
    Stop-Service -Name "O3CloudCentralBuildWorker" -Force -ErrorAction SilentlyContinue
    $ExistingPython = Join-Path $InstallDir "venv\Scripts\python.exe"
    if (Test-Path $ExistingPython) {
        & $ExistingPython (Join-Path $InstallDir "worker_service.py") remove 2>$null
    }
}
$RemainingService = Get-Service -Name "O3CloudCentralBuildWorker" -ErrorAction SilentlyContinue
if ($RemainingService) {
    throw "O serviço antigo ainda está registrado. Remova-o antes de atualizar o Worker."
}
if (Test-Path -LiteralPath $InstallDir) {
    $BackupName = "O3Cloud Central Build Worker.backup-" + (Get-Date -Format "yyyyMMdd-HHmmss")
    Rename-Item -LiteralPath $InstallDir -NewName $BackupName -ErrorAction Stop
    Write-Host "Instalação anterior preservada em $(Join-Path $env:ProgramFiles $BackupName)."
}

New-Item -ItemType Directory -Force -Path $InstallDir, $DataDir, (Join-Path $DataDir "work") | Out-Null
& icacls.exe $InstallDir /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-19:(OI)(CI)RX" /T /C | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Não foi possível proteger a pasta do worker." }
& icacls.exe $DataDir /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-19:(OI)(CI)M" /T /C | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Não foi possível proteger a configuração e os arquivos temporários do worker." }
Copy-Item (Join-Path $Root "worker_service.py") $InstallDir -Force
Copy-Item (Join-Path $Root "requirements.txt") $InstallDir -Force
if (-not (Test-Path (Join-Path $InstallDir "venv\Scripts\python.exe"))) {
    & $PythonExe -m venv (Join-Path $InstallDir "venv")
    if ($LASTEXITCODE -ne 0) { throw "Não foi possível preparar o Python do worker." }
}
$VenvPython = Join-Path $InstallDir "venv\Scripts\python.exe"
& $VenvPython -m pip install --disable-pip-version-check -r (Join-Path $InstallDir "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Não foi possível instalar as dependências do worker." }

$ServiceHostDir = Join-Path $InstallDir "venv\Scripts"
$Pywin32Host = Join-Path $InstallDir "venv\Lib\site-packages\win32\pythonservice.exe"
$Pywin32Dll = Join-Path $InstallDir "venv\Lib\site-packages\pywin32_system32\pywintypes312.dll"
$PythonDll = Join-Path (Split-Path -Parent $PythonExe) "python312.dll"
foreach ($RequiredFile in @($Pywin32Host, $Pywin32Dll, $PythonDll)) {
    if (-not (Test-Path -LiteralPath $RequiredFile -PathType Leaf)) {
        throw "Arquivo necessário para o serviço não encontrado: $RequiredFile"
    }
}
Copy-Item -LiteralPath $Pywin32Host -Destination (Join-Path $ServiceHostDir "pythonservice.exe") -Force
Copy-Item -LiteralPath $Pywin32Dll -Destination (Join-Path $ServiceHostDir "pywintypes312.dll") -Force
Copy-Item -LiteralPath $PythonDll -Destination (Join-Path $ServiceHostDir "python312.dll") -Force

$WorkerId = "o3builder-" + [guid]::NewGuid().ToString("N").Substring(0, 12)
$Config = [ordered]@{
    manager_url = $ManagerUrl
    worker_token = $WorkerToken
    worker_id = $WorkerId
    iscc_path = (Resolve-Path -LiteralPath $ISCCPath).Path
    work_path = (Join-Path $DataDir "work")
    log_path = (Join-Path $DataDir "worker.log")
    poll_seconds = 8
    ca_bundle = $null
}
$ConfigPath = Join-Path $DataDir "worker.json"
$Config | ConvertTo-Json -Depth 3 | Set-Content -LiteralPath $ConfigPath -Encoding UTF8

& $VenvPython (Join-Path $InstallDir "worker_service.py") --startup=auto "--username=NT AUTHORITY\LocalService" install
if ($LASTEXITCODE -ne 0) { throw "Não foi possível registrar o serviço Windows do worker." }
& $VenvPython (Join-Path $InstallDir "worker_service.py") start
if ($LASTEXITCODE -ne 0) { throw "O serviço foi registrado, mas não iniciou. Consulte o Visualizador de Eventos e o log do worker." }
Write-Host "Worker instalado como serviço LocalService. ID: $WorkerId. Log: $DataDir\worker.log"
