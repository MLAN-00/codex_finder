; Builds the installer. tools/build_release.py runs this with /DAppVersion=x.y.z
#ifndef AppVersion
  #error Run tools/build_release.py instead of opening this directly
#endif

[Setup]
AppId={{6C0B7E0B-3B0E-4C8E-9D0C-7B1B6E3B52F4}
AppName=Codex Finder
AppVersion={#AppVersion}
AppPublisher={#Developer}
AppPublisherURL={#ProjectUrl}
AppSupportURL={#ProjectUrl}/issues
DefaultDirName={autopf}\Codex Finder
DefaultGroupName=Codex Finder
DisableProgramGroupPage=yes
LicenseFile=..\LICENSE
; Installed just for this user, so no administrator password is needed
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
AppMutex=CodexFinder-Running
SetupIconFile=..\assets\logo.ico
UninstallDisplayIcon={app}\CodexFinder.exe
OutputDir=..\dist
OutputBaseFilename=CodexFinder-{#AppVersion}-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
; Uses Windows' language if it's one of these, and asks otherwise
ShowLanguageDialog=auto

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"
Name: "de"; MessagesFile: "compiler:Languages\German.isl"
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "ptbr"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[CustomMessages]
DeleteData=Also delete your Codex Finder settings, marked items and downloads?
fr.DeleteData=Supprimer aussi vos paramètres, éléments marqués et téléchargements de Codex Finder ?
de.DeleteData=Auch deine Einstellungen, markierten Einträge und Downloads von Codex Finder löschen?
es.DeleteData=¿Eliminar también los ajustes, los elementos marcados y las descargas de Codex Finder?
ru.DeleteData=Удалить также настройки, отмеченные объекты и загрузки Codex Finder?
ptbr.DeleteData=Excluir também as configurações, os itens marcados e os downloads do Codex Finder?

[Tasks]
Name: desktopicon; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[InstallDelete]
; Clears out the previous version's files first
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\CodexFinder\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Codex Finder"; Filename: "{app}\CodexFinder.exe"
Name: "{autodesktop}\Codex Finder"; Filename: "{app}\CodexFinder.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\CodexFinder.exe"; Description: "{cm:LaunchProgram,Codex Finder}"; Flags: nowait postinstall skipifsilent

[Code]
const
  WebView2Key = 'Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  WebView2Url = 'https://go.microsoft.com/fwlink/p/?LinkId=2124703';

function HasVersion(Root: Integer; Key: String): Boolean;
var
  Version: String;
begin
  Result := RegQueryStringValue(Root, Key, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0');
end;

function HasWebView2: Boolean;
begin
  Result := HasVersion(HKLM32, 'SOFTWARE\' + WebView2Key) or HasVersion(HKLM64, 'SOFTWARE\' + WebView2Key)
    or HasVersion(HKCU, 'Software\' + WebView2Key);
end;

{ If this fails, setup carries on: Codex Finder explains what's missing when it starts }
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Result := '';
  if not HasWebView2 then
  try
    DownloadTemporaryFile(WebView2Url, 'webview2.exe', '', nil);
    Exec(ExpandConstant('{tmp}\webview2.exe'), '/silent /install', '', SW_SHOW, ewWaitUntilTerminated, Code);
  except
    Log('WebView2 could not be installed: ' + GetExceptionMessage);
  end;
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Data: String;
begin
  Data := ExpandConstant('{localappdata}\{#Developer}\CodexFinder');
  if (Step = usPostUninstall) and DirExists(Data) and not UninstallSilent then
    if MsgBox(CustomMessage('DeleteData'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(Data, True, True, True);
end;
