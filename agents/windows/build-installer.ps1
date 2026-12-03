param(
    [string]$Version = "0.2.0",
    [string]$InnoCompiler = "",
    [string]$ManagerUrl = "",
    [string]$EnrollmentTicket = "",
    [string]$OutputSuffix = ""
)

$ErrorActionPreference = "Stop"
if ($Version -notmatch '^\d+\.\d+\.\d+$') {
    throw "Use versão semântica no formato X.Y.Z."
}
if ([bool]$ManagerUrl -ne [bool]$EnrollmentTicket) {
    throw "Informe ManagerUrl e EnrollmentTicket juntos para gerar um instalador personalizado."
}
if ($ManagerUrl -and $ManagerUrl -notmatch '^https://(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\])(?::[0-9]{1,5})?/?$') {
    throw "ManagerUrl deve ser uma URL HTTPS de origem, sem caminho de aplicação."
}
if ($EnrollmentTicket -and $EnrollmentTicket -notmatch '^[A-Za-z0-9_-]{40,200}$') {
    throw "EnrollmentTicket não tem o formato de um token AGENT_LINK válido."
}
if ($EnrollmentTicket -and -not $OutputSuffix) {
    $Sha256 = [System.Security.Cryptography.SHA256]::Create()
    try {
        $TicketDigest = $Sha256.ComputeHash([Text.Encoding]::UTF8.GetBytes($EnrollmentTicket))
    } finally {
        $Sha256.Dispose()
    }
    $TicketSuffix = [BitConverter]::ToString($TicketDigest).Replace("-", "").Substring(0, 12).ToLowerInvariant()
    $OutputSuffix = "-custom-$TicketSuffix"
}
if ($OutputSuffix -and $OutputSuffix -notmatch '^[-A-Za-z0-9_]+$') {
    throw "OutputSuffix só pode conter letras, números, hífen e sublinhado."
}
if (-not $InnoCompiler) {
    $InnoCompiler = Join-Path ([Environment]::GetFolderPath("ProgramFilesX86")) "Inno Setup 6\ISCC.exe"
}
if (-not (Test-Path -LiteralPath $InnoCompiler -PathType Leaf)) {
    throw "Inno Setup 6 não encontrado em $InnoCompiler."
}

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Output = Join-Path $Root "dist"
New-Item -ItemType Directory -Force -Path $Output | Out-Null
Push-Location $Root
try {
    $CompilerArgs = @("/DAppVersion=$Version")
    if ($OutputSuffix) { $CompilerArgs += "/DOutputSuffix=$OutputSuffix" }
    if ($ManagerUrl) {
        $CompilerArgs += "/DManagerUrl=$ManagerUrl"
        $CompilerArgs += "/DEnrollmentTicket=$EnrollmentTicket"
    }
    $CompilerArgs += (Join-Path $Root "installer.iss")
    & $InnoCompiler @CompilerArgs
    if ($LASTEXITCODE -ne 0) { throw "O Inno Setup não conseguiu gerar o instalador." }
}
finally {
    Pop-Location
}

$Name = "o3central-agent-windows-setup-$Version$OutputSuffix-x86_64.exe"
$Installer = Join-Path $Output $Name
if (-not (Test-Path -LiteralPath $Installer -PathType Leaf)) {
    throw "O executável esperado não foi criado: $Installer"
}
$Hash = (Get-FileHash -LiteralPath $Installer -Algorithm SHA256).Hash.ToLowerInvariant()
$Commit = "unknown"
$GitCommand = Get-Command git -ErrorAction SilentlyContinue
if ($GitCommand) {
    $GitRoot = (& $GitCommand.Source -C $Root rev-parse --show-toplevel 2>$null)
    if ($LASTEXITCODE -eq 0 -and $GitRoot) {
        $GitCommit = (& $GitCommand.Source -C $GitRoot rev-parse HEAD 2>$null)
        if ($LASTEXITCODE -eq 0 -and $GitCommit) { $Commit = $GitCommit }
    }
}
$Manifest = [ordered]@{
    name = "o3central-agent-windows-setup"
    version = $Version
    platform = "windows"
    architecture = "x86_64"
    format = "exe"
    protocol_min = 1
    protocol_max = 1
    status = "CANDIDATO"
    source_commit = (($Commit | Out-String).Trim())
    original_name = $Name
    sha256 = $Hash
    size_bytes = (Get-Item -LiteralPath $Installer).Length
    built_at = [DateTime]::UtcNow.ToString("o")
}
$ManifestPath = "$Installer.manifest.json"
$Manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $ManifestPath -Encoding UTF8
Write-Host "Installer: $Installer"
Write-Host "SHA-256: $Hash"
