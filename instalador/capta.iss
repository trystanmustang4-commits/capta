; Instalador do Capta (Inno Setup 6). Gerado por empacotar.ps1.
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#ifndef Stage
  #define Stage "..\build\stage"
#endif
#ifndef StageAI
  #define StageAI "..\build\stage-legendas"
#endif

[Setup]
AppId={{6F1C2B7A-4E3D-4C1B-9B8E-CA97A0000001}
AppName=Capta
AppVersion={#AppVersion}
AppVerName=Capta {#AppVersion}
AppPublisher=Capta contributors
DefaultDirName={localappdata}\Programs\Capta
DefaultGroupName=Capta
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputBaseFilename=CaptaSetup-{#AppVersion}
SetupIconFile={#Stage}\web\capta.ico
UninstallDisplayIcon={app}\web\capta.ico
LicenseFile={#Stage}\LICENSE
Compression=lzma2/ultra64
SolidCompression=yes
LZMAUseSeparateProcess=yes
WizardStyle=modern
CloseApplications=yes
MinVersion=10.0

[Languages]
Name: "ptbr"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Types]
Name: "full"; Description: "Completa (com legendas por IA)"
Name: "basic"; Description: "Básica (sem legendas por IA)"
Name: "custom"; Description: "Personalizada"; Flags: iscustom

[Components]
Name: "main"; Description: "Capta (downloads, biblioteca, player)"; Types: full basic custom; Flags: fixed
Name: "legendas"; Description: "Legendas por IA em pt-BR (opcional)"; Types: full

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; atualização limpa: remove versões antigas do Python/app antes de copiar
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\capta"
Type: filesandordirs; Name: "{app}\web"
Type: filesandordirs; Name: "{app}\bin"

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Components: main; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#StageAI}\*"; DestDir: "{app}\python\Lib\site-packages"; Components: legendas; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Capta"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m capta"; WorkingDir: "{app}"; IconFilename: "{app}\web\capta.ico"
Name: "{group}\{cm:UninstallProgram,Capta}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Capta"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m capta"; WorkingDir: "{app}"; IconFilename: "{app}\web\capta.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: "-m capta"; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,Capta}"; Flags: nowait postinstall skipifsilent
; atualização feita pelo próprio app (/UPDATE=1): reabre sozinho
Filename: "{app}\python\pythonw.exe"; Parameters: "-m capta"; WorkingDir: "{app}"; Flags: nowait; Check: IsAppUpdate

[UninstallRun]
Filename: "powershell.exe"; Parameters: "-NoProfile -Command ""Get-Process pythonw,python -ErrorAction SilentlyContinue | Where-Object {{ $_.Path -like '{app}\*' } | Stop-Process -Force"""; Flags: runhidden; RunOnceId: "StopCapta"

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Code]
function IsAppUpdate: Boolean;
begin
  Result := ExpandConstant('{param:UPDATE|0}') = '1';
end;

procedure InitializeWizard;
begin
  WizardForm.SelectComponentsLabel.Caption :=
    'Legendas por IA (opcional): cria legenda em português para vídeos que não têm, ' +
    'transcrevendo o áudio no seu PC e traduzindo quando a fala é em outro idioma.' + #13#10 +
    'Requisitos: +300 MB no disco agora; o modelo de IA (150 MB a 1,5 GB) é baixado no primeiro uso; ' +
    '8 GB de RAM recomendados; processador de 64 bits com AVX2. Placa de vídeo não é necessária. ' +
    'A tradução usa internet (ou um tradutor offline). Dá para adicionar depois em Ajustes → Dependências.';
  WizardForm.SelectComponentsLabel.Height := ScaleY(70);
  WizardForm.TypesCombo.Top := WizardForm.SelectComponentsLabel.Top + WizardForm.SelectComponentsLabel.Height + ScaleY(6);
  WizardForm.ComponentsList.Top := WizardForm.TypesCombo.Top + WizardForm.TypesCombo.Height + ScaleY(6);
  WizardForm.ComponentsList.Height := WizardForm.ComponentsList.Height - ScaleY(40);
end;

// fecha o Capta desta pasta antes de copiar (reinstalação/atualização)
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Exec('powershell.exe', '-NoProfile -Command "Get-Process pythonw,python -ErrorAction SilentlyContinue | Where-Object { $_.Path -like ''' +
       ExpandConstant('{app}') + '\*'' } | Stop-Process -Force"', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;
