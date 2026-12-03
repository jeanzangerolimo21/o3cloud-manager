#define AppName "O3Cloud Central Agent"
#ifndef AppVersion
  #define AppVersion "0.2.0"
#endif
#ifndef ManagerUrl
  #define ManagerUrl ""
#endif
#ifndef EnrollmentTicket
  #define EnrollmentTicket ""
#endif
#ifndef OutputSuffix
  #define OutputSuffix ""
#endif

[Setup]
AppId={{C993A56B-6625-46AC-AFD0-A1BD7D7B50A2}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=O3Cloud
DefaultDirName={autopf}\O3Cloud Central Agent
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=dist
OutputBaseFilename=o3central-agent-windows-setup-{#AppVersion}{#OutputSuffix}-x86_64
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=o3cloud-icon.ico
UninstallDisplayIcon={app}\o3cloud-icon.ico
Uninstallable=yes
CloseApplications=yes
RestartApplications=no

[Files]
Source: "o3central_agent.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "windows_service.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "tray.pyw"; DestDir: "{app}"; Flags: ignoreversion
Source: "o3cloud-icon.png"; DestDir: "{app}"; Flags: ignoreversion
Source: "o3cloud-icon.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "install.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "uninstall.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "requirements.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion

[UninstallRun]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\uninstall.ps1"""; Flags: runhidden waituntilterminated; RunOnceId: "O3CloudCentralAgentUninstall"

[Code]
const
  EmbeddedManagerUrl = '{#ManagerUrl}';
  EmbeddedEnrollmentTicket = '{#EnrollmentTicket}';
var
  ManagerPage: TInputQueryWizardPage;

function HasEmbeddedConfiguration: Boolean;
begin
  Result := (EmbeddedManagerUrl <> '') and (EmbeddedEnrollmentTicket <> '');
end;

procedure InitializeWizard;
begin
  if not HasEmbeddedConfiguration then begin
    ManagerPage := CreateInputQueryPage(wpWelcome,
      'Conexão com o O3Cloud Manager',
      'Informe o endereço HTTPS do Manager',
      'Use a URL exibida na página do ticket de instalação.');
    ManagerPage.Add('URL do Manager:', False);
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  ManagerUrl: String;
begin
  Result := True;
  if not HasEmbeddedConfiguration then begin
    if ManagerPage <> nil then begin
      if CurPageID = ManagerPage.ID then begin
        ManagerUrl := Trim(ManagerPage.Values[0]);
        if (Pos('https://', Lowercase(ManagerUrl)) <> 1) or
           (Length(ManagerUrl) <= 8) or
           (Pos(' ', ManagerUrl) > 0) or
           (Pos('"', ManagerUrl) > 0) or
           (Pos('$', ManagerUrl) > 0) or
           (Pos(#13, ManagerUrl) > 0) or
           (Pos(#10, ManagerUrl) > 0) then begin
          MsgBox('Informe uma URL HTTPS válida do Manager, sem espaços.', mbError, MB_OK);
          Result := False;
        end else if ManagerUrl[9] = '/' then begin
          MsgBox('Informe o nome do host HTTPS do Manager.', mbError, MB_OK);
          Result := False;
        end;
      end;
    end;
  end;
end;

function GetManagerUrl(Param: String): String;
begin
  if HasEmbeddedConfiguration then
    Result := EmbeddedManagerUrl
  else if ManagerPage <> nil then
    Result := Trim(ManagerPage.Values[0])
  else
    Result := '';
end;

function GetEnrollmentTicket: String;
begin
  Result := EmbeddedEnrollmentTicket;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
  Params: String;
  EnrollmentTicketFile: String;
begin
  if CurStep = ssPostInstall then begin
    EnrollmentTicketFile := '';
    Params := '-NoProfile -ExecutionPolicy Bypass -File "' +
      ExpandConstant('{app}\install.ps1') + '" -ManagerUrl "' +
      GetManagerUrl('') + '"';
    if HasEmbeddedConfiguration then begin
      EnrollmentTicketFile := ExpandConstant('{tmp}\o3central-enrollment-ticket.txt');
      if not SaveStringToFile(EnrollmentTicketFile, EmbeddedEnrollmentTicket, False) then begin
        MsgBox('Não foi possível preparar os dados protegidos de enrollment.', mbError, MB_OK);
        Abort;
      end;
      Params := Params + ' -EnrollmentTicketFile "' + EnrollmentTicketFile + '"';
    end;
    if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
      Params, ExpandConstant('{app}'), SW_SHOW, ewWaitUntilTerminated, ResultCode) then begin
      if EnrollmentTicketFile <> '' then DeleteFile(EnrollmentTicketFile);
      MsgBox('Não foi possível iniciar o instalador do agente.', mbError, MB_OK);
      Abort;
    end;
    if EnrollmentTicketFile <> '' then DeleteFile(EnrollmentTicketFile);
    if ResultCode <> 0 then begin
      MsgBox('A instalação do O3Cloud Central Agent falhou. Nenhum serviço foi ativado.' + #13#10 + #13#10 +
        'Consulte o log mais recente em %TEMP% com o nome O3CloudCentralAgent-install-*.log e envie o conteúdo para o suporte.', mbError, MB_OK);
      Abort;
    end;
  end;
end;
