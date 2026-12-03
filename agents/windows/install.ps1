param(
    [Parameter(Mandatory = $true)]
    [string]$ManagerUrl,
    [string]$EnrollmentTicket = "",
    [string]$EnrollmentTicketFile = ""
)

$ErrorActionPreference = "Stop"
$InstallLogPath = Join-Path $env:TEMP ("O3CloudCentralAgent-install-{0}.log" -f (Get-Date -Format "yyyyMMdd-HHmmss"))
$InstallStage = "Inicialização"
Start-Transcript -LiteralPath $InstallLogPath -Force | Out-Null
trap {
    $InstallError = $_
    Write-Host "FALHA NA ETAPA: $InstallStage"
    Write-Host "ERRO: $($InstallError.Exception.Message)"
    Write-Host "Detalhes: $InstallLogPath"
    try { Stop-Transcript | Out-Null } catch { }
    exit 1
}
if (-not [string]::IsNullOrWhiteSpace($EnrollmentTicketFile)) {
    $EnrollmentTicket = [System.IO.File]::ReadAllText($EnrollmentTicketFile).Trim()
    Remove-Item -LiteralPath $EnrollmentTicketFile -Force -ErrorAction SilentlyContinue
}
$InstallStage = "Validando permissões e URL do Manager"
$TaskName = "O3CloudCentralAgent"
$ServiceScript = Join-Path $PSScriptRoot "windows_service.py"
$TrayScript = Join-Path $PSScriptRoot "tray.pyw"
$InstallDir = Join-Path $env:ProgramFiles "O3Cloud Central"
$DataDir = Join-Path $env:ProgramData "O3Cloud Central"
$AgentScript = Join-Path $InstallDir "o3central_agent.py"
$ConfigPath = Join-Path $DataDir "agent.json"

function Set-IdentityDataPermissions {
    param([Parameter(Mandatory = $true)][string]$Path)

    & icacls.exe $Path /inheritance:r /grant:r `
        "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Não foi possível proteger o diretório da identidade local." }

    foreach ($IdentityItem in Get-ChildItem -LiteralPath $Path -Force -Recurse) {
        & icacls.exe $IdentityItem.FullName /reset /C | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "Não foi possível aplicar as permissões herdadas em $($IdentityItem.Name)."
        }
    }
}

if (-not ([System.Security.Principal.WindowsPrincipal] [System.Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Execute este instalador em um PowerShell aberto como Administrador."
}
if ($ManagerUrl -notmatch '^https://[^/]+(?:/.*)?$') {
    throw "A URL do Manager precisa começar com https://."
}

$InstallStage = "Encerrando instâncias anteriores do serviço e do tray"
Stop-Service -Name $TaskName -Force -ErrorAction SilentlyContinue
$PreviousTrayProcesses = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($TrayScript, [StringComparison]::OrdinalIgnoreCase) -ge 0 }
foreach ($PreviousTrayProcess in $PreviousTrayProcesses) {
    Stop-Process -Id $PreviousTrayProcess.ProcessId -Force -ErrorAction SilentlyContinue
}
for ($Attempt = 0; $Attempt -lt 15; $Attempt++) {
    $PreviousService = Get-Service -Name $TaskName -ErrorAction SilentlyContinue
    if (-not $PreviousService -or $PreviousService.Status -eq "Stopped") { break }
    Start-Sleep -Seconds 1
}

function Find-Python312 {
    # winget can update the persistent PATH without updating this PowerShell
    # process. Refresh it before resolving py.exe/python.exe.
    $MachinePath = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = (@($MachinePath, $UserPath, $env:Path) | Where-Object { $_ }) -join ";"

    $Launcher = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($Launcher) {
        return [pscustomobject]@{ Path = $Launcher.Source; Args = @("-3.12-64") }
    }

    $Candidates = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Launcher\py.exe"),
        (Join-Path $env:WINDIR "py.exe"),
        (Join-Path $env:ProgramFiles "Python Launcher\py.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"),
        (Join-Path $env:ProgramFiles "Python312\python.exe")
    )
    foreach ($RegistryPath in @(
        "HKCU:\SOFTWARE\Python\PythonCore\3.12\InstallPath",
        "HKLM:\SOFTWARE\Python\PythonCore\3.12\InstallPath",
        "HKLM:\SOFTWARE\WOW6432Node\Python\PythonCore\3.12\InstallPath"
    )) {
        $InstallKey = Get-Item -LiteralPath $RegistryPath -ErrorAction SilentlyContinue
        $InstallPath = if ($InstallKey) { $InstallKey.GetValue("") }
        if ($InstallPath) { $Candidates += (Join-Path $InstallPath "python.exe") }
    }
    foreach ($Candidate in $Candidates | Select-Object -Unique) {
        if (Test-Path -LiteralPath $Candidate -PathType Leaf) {
            if ($Candidate -like "*\py.exe") {
                return [pscustomobject]@{ Path = $Candidate; Args = @("-3.12-64") }
            }
            return [pscustomobject]@{ Path = $Candidate; Args = @() }
        }
    }
    return $null
}

function Install-Python312 {
    $Winget = Get-Command winget.exe -ErrorAction SilentlyContinue
    if ($Winget) {
        Write-Host "Python 3.12 x64 não encontrado. Tentando instalar automaticamente pelo winget..."
        & $Winget.Source install --id Python.Python.3.12 --source winget --exact --silent --disable-interactivity --accept-package-agreements --accept-source-agreements
        $WingetExitCode = $LASTEXITCODE
        $Found = Find-Python312
        if ($Found) {
            $FoundArgs = $Found.Args
            & $Found.Path @FoundArgs -c "import sys; assert sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32" *> $null
            if ($LASTEXITCODE -eq 0) { return $Found }
        }
        Write-Host "O winget não concluiu uma instalação utilizável (código $WingetExitCode). Tentando o instalador oficial assinado..."
    } else {
        Write-Host "Python 3.12 x64 não encontrado. Baixando o instalador oficial assinado..."
    }

    # 3.12.10 é a última versão 3.12 com instalador Windows oficial.
    $InstallerUrl = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe"
    $InstallerPath = Join-Path $env:TEMP ("python-3.12.10-amd64-{0}.exe" -f ([guid]::NewGuid().ToString("N")))
    $PreviousSecurityProtocol = [Net.ServicePointManager]::SecurityProtocol
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $InstallerUrl -OutFile $InstallerPath -UseBasicParsing
        $Signature = Get-AuthenticodeSignature -FilePath $InstallerPath
        if ($Signature.Status -ne "Valid" -or $Signature.SignerCertificate.Subject -notmatch "CN=Python Software Foundation") {
            throw "A assinatura digital do instalador Python não pôde ser validada."
        }
        $TargetDir = Join-Path $env:ProgramFiles "Python312"
        $InstallerArguments = "/quiet InstallAllUsers=1 Include_launcher=1 Include_pip=1 Include_test=0 PrependPath=0 TargetDir=`"$TargetDir`""
        $Process = Start-Process -FilePath $InstallerPath -ArgumentList $InstallerArguments -Wait -PassThru
        if ($Process.ExitCode -notin @(0, 3010)) {
            throw "O instalador oficial do Python retornou o código $($Process.ExitCode)."
        }
    }
    finally {
        [Net.ServicePointManager]::SecurityProtocol = $PreviousSecurityProtocol
        Remove-Item -LiteralPath $InstallerPath -Force -ErrorAction SilentlyContinue
    }

    $Found = Find-Python312
    if (-not $Found) { throw "Python foi instalado, mas não foi localizado no computador." }
    $FoundArgs = $Found.Args
    & $Found.Path @FoundArgs -c "import sys; assert sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32"
    if ($LASTEXITCODE -ne 0) { throw "O Python instalado não é 3.12 x64." }
    return $Found
}

$InstallStage = "Localizando e validando Python 3.12 x64"
$PythonCommand = Find-Python312
$PythonArgs = @()
$PythonReady = $false
if ($PythonCommand) {
    $PythonArgs = $PythonCommand.Args
    & $PythonCommand.Path @PythonArgs -c "import sys; assert sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32"
    $PythonReady = ($LASTEXITCODE -eq 0)
}
if (-not $PythonReady) {
    $PythonCommand = Install-Python312
    if ($PythonCommand) { $PythonArgs = $PythonCommand.Args }
}
if (-not $PythonCommand) { throw "Python 3.12 foi instalado, mas não foi localizado." }
& $PythonCommand.Path @PythonArgs -c "import sys; assert sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32"
if ($LASTEXITCODE -ne 0) { throw "Instale Python 3.12 de 64 bits e execute novamente." }

$InstallStage = "Preparando diretórios e copiando arquivos"
New-Item -ItemType Directory -Force -Path $InstallDir, $DataDir | Out-Null
Copy-Item (Join-Path $PSScriptRoot "o3central_agent.py") $AgentScript -Force
Copy-Item $ServiceScript (Join-Path $InstallDir "windows_service.py") -Force
Copy-Item $TrayScript (Join-Path $InstallDir "tray.pyw") -Force
Copy-Item (Join-Path $PSScriptRoot "o3cloud-icon.png") (Join-Path $InstallDir "o3cloud-icon.png") -Force
Set-IdentityDataPermissions -Path $DataDir

$InstallStage = "Criando ambiente virtual Python"
$VenvDir = Join-Path $InstallDir "venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$VenvHealthy = $false
if (Test-Path -LiteralPath $VenvPython -PathType Leaf) {
    & $VenvPython -m pip --version *> $null
    $VenvHealthy = ($LASTEXITCODE -eq 0)
}
if (-not $VenvHealthy) {
    if (Test-Path -LiteralPath $VenvDir) {
        $BrokenVenvName = "venv.partial-" + (Get-Date -Format "yyyyMMdd-HHmmss")
        Rename-Item -LiteralPath $VenvDir -NewName $BrokenVenvName -ErrorAction Stop
    }
    & $PythonCommand.Path @PythonArgs -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) { throw "Não foi possível preparar o ambiente Python do agente." }
}
$InstallStage = "Instalando dependências Python"
& $VenvPython -m pip install --disable-pip-version-check -r (Join-Path $PSScriptRoot "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Não foi possível instalar a dependência criptográfica do agente." }

$InstallStage = "Preparando o host do serviço pywin32"
$ServiceHostDir = Join-Path $InstallDir "venv\Scripts"
$Pywin32Host = Join-Path $InstallDir "venv\Lib\site-packages\win32\pythonservice.exe"
$Pywin32Dll = Join-Path $InstallDir "venv\Lib\site-packages\pywin32_system32\pywintypes312.dll"
$PythonBase = (& $VenvPython -c "import sys; print(sys.base_prefix)" | Out-String).Trim()
if ($LASTEXITCODE -ne 0 -or -not $PythonBase) { throw "Não foi possível localizar a instalação-base do Python 3.12." }
$PythonDll = Join-Path $PythonBase "python312.dll"
foreach ($RequiredFile in @($Pywin32Host, $Pywin32Dll, $PythonDll)) {
    if (-not (Test-Path -LiteralPath $RequiredFile -PathType Leaf)) {
        throw "Arquivo necessário para o serviço Windows não encontrado: $RequiredFile"
    }
}
Copy-Item -LiteralPath $Pywin32Host -Destination (Join-Path $ServiceHostDir "pythonservice.exe") -Force
Copy-Item -LiteralPath $Pywin32Dll -Destination (Join-Path $ServiceHostDir "pywintypes312.dll") -Force
Copy-Item -LiteralPath $PythonDll -Destination (Join-Path $ServiceHostDir "python312.dll") -Force

$InstallStage = "Realizando enrollment no Manager"
if (-not (Test-Path -LiteralPath $ConfigPath -PathType Leaf)) {
    $TicketPointer = [IntPtr]::Zero
    if ([string]::IsNullOrWhiteSpace($EnrollmentTicket)) {
        $SecureTicket = Read-Host "Cole o token AGENT_LINK desta instalação" -AsSecureString
        $TicketPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($SecureTicket)
        $Ticket = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($TicketPointer)
    } else {
        $Ticket = $EnrollmentTicket.Trim()
    }
    try {
        if ($Ticket -notmatch '^[A-Za-z0-9_-]{40,200}$') {
            throw "Token AGENT_LINK inválido. Confira o pacote de instalação recebido."
        }
        $Ticket | & $VenvPython $AgentScript --config $ConfigPath enroll --manager $ManagerUrl --ticket-stdin
        if ($LASTEXITCODE -ne 0) { throw "O enrollment falhou. Confira o token, a validade e os logs do Manager." }
    }
    finally {
        if ($TicketPointer -ne [IntPtr]::Zero) {
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($TicketPointer)
        }
        Remove-Variable Ticket -ErrorAction SilentlyContinue
        Remove-Variable SecureTicket -ErrorAction SilentlyContinue
        Remove-Variable EnrollmentTicket -ErrorAction SilentlyContinue
    }
} else {
    Write-Host "Identidade existente encontrada; mantendo o vínculo atual e ignorando o ticket informado."
}

$InstallStage = "Protegendo arquivos da identidade para o serviço LocalSystem"
Set-IdentityDataPermissions -Path $DataDir

$InstallStage = "Registrando e iniciando o serviço Windows"
# Remove the previous lab version, which used Task Scheduler instead of SCM.
Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
$ServiceScript = Join-Path $InstallDir "windows_service.py"
Stop-Service -Name $TaskName -Force -ErrorAction SilentlyContinue
for ($Attempt = 0; $Attempt -lt 30; $Attempt++) {
    $CurrentService = Get-Service -Name $TaskName -ErrorAction SilentlyContinue
    if (-not $CurrentService -or $CurrentService.Status -eq "Stopped") { break }
    Start-Sleep -Seconds 1
}
& $VenvPython $ServiceScript stop 2>$null
& $VenvPython $ServiceScript remove 2>$null
& $VenvPython $ServiceScript --startup auto install
if ($LASTEXITCODE -ne 0) { throw "Não foi possível registrar o serviço Windows O3CloudCentralAgent." }
$ServiceStartOutput = & $VenvPython $ServiceScript start 2>&1
$ServiceStartExitCode = $LASTEXITCODE
$ServiceStartOutput | ForEach-Object { Write-Host $_ }
if ($ServiceStartExitCode -ne 0) { throw "O serviço foi registrado, mas o comando de inicialização retornou erro. Consulte o log da instalação." }
$ServiceState = $null
for ($Attempt = 0; $Attempt -lt 20; $Attempt++) {
    Start-Sleep -Seconds 1
    $ServiceState = Get-Service -Name $TaskName -ErrorAction SilentlyContinue
    if ($ServiceState -and $ServiceState.Status -eq "Running") { break }
}
if (-not $ServiceState -or $ServiceState.Status -ne "Running") {
    $CurrentStatus = if ($ServiceState) { $ServiceState.Status } else { "serviço não registrado" }
    throw "O serviço O3CloudCentralAgent não iniciou (estado: $CurrentStatus). Consulte o log da instalação e o Visualizador de Eventos."
}

$InstallStage = "Configurando o ícone da bandeja do sistema"
$TrayCommand = '"' + (Join-Path $InstallDir "venv\Scripts\pythonw.exe") + '" "' + (Join-Path $InstallDir "tray.pyw") + '"'
New-Item -Path "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Run" -Force | Out-Null
Set-ItemProperty -Path "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Run" -Name "O3CloudCentralTray" -Value $TrayCommand
Start-Process -FilePath (Join-Path $InstallDir "venv\Scripts\pythonw.exe") -ArgumentList ('"' + (Join-Path $InstallDir "tray.pyw") + '"') -WindowStyle Hidden
Write-Host "Agente instalado como serviço Windows e iniciado. O controle do systray foi aberto e iniciará nos próximos logons. Log: $(Join-Path $DataDir 'agent.log')"
Write-Host "Log da instalação: $InstallLogPath"
Stop-Transcript | Out-Null
