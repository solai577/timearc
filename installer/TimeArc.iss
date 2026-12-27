; TimeArc local installer (per-user, no administrator required).
;
; Compile from this folder with Inno Setup 6:
;   ISCC.exe TimeArc.iss
; The release build is written to ..\release\TimeArcSetup-1.4.0.exe.

#define MyAppName "TimeArc"
#define MyAppVersion "1.4.0"
#define MyAppPublisher "TimeArc"
#define MyAppExeName "TimeArc.exe"
#define MyAppId "{B7E1C0B4-2F5A-4A6B-9D6C-2E7F1A3C5D8E}"

[Setup]
AppId={{#MyAppId}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\release
OutputBaseFilename=TimeArcSetup-{#MyAppVersion}
SetupIconFile=..\TimeArc.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
UsePreviousAppDir=yes
UsePreviousTasks=yes
AppMutex=TimeArcLocal
CloseApplications=yes
RestartApplications=no
SetupLogging=yes
VersionInfoVersion=1.4.0.0
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription={#MyAppName} installer
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion={#MyAppVersion}

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional shortcuts:"
Name: "startup"; Description: "Start {#MyAppName} when I sign in (hidden in the tray)"; GroupDescription: "Startup:"

[InstallDelete]
; 1.1.0 and earlier left a shortcut pointing at the source-tree TimeArc.exe.
Type: files; Name: "{userprograms}\TimeArc.lnk"
; Replace the whole runtime folder so files removed from the bundle (for
; example pystray/Pillow in 1.3.0) do not linger after an upgrade.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\TimeArc\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "WebView2\MicrosoftEdgeWebview2Setup.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: NeedsWebView2

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
Name: "{userstartup}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--background"; WorkingDir: "{app}"; IconFilename: "{app}\{#MyAppExeName}"; Tasks: startup

[Run]
Filename: "{tmp}\MicrosoftEdgeWebview2Setup.exe"; Parameters: "/silent /install"; StatusMsg: "Installing Microsoft Edge WebView2 Runtime…"; Check: NeedsWebView2; Flags: waituntilterminated
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\{#MyAppExeName}"; Parameters: "--quit"; Flags: runhidden; RunOnceId: "QuitTimeArc"

[Code]
const
  WebView2Client = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

function WebView2Installed(): Boolean;
var
  Version: String;
begin
  Result := False;

  if RegQueryStringValue(HKCU,
      'Software\Microsoft\EdgeUpdate\Clients\' + WebView2Client, 'pv', Version) then
    if (Version <> '') and (Version <> '0.0.0.0') then
      Result := True;

  if (not Result) and RegQueryStringValue(HKLM,
      'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\' + WebView2Client, 'pv', Version) then
    if (Version <> '') and (Version <> '0.0.0.0') then
      Result := True;

  if (not Result) and RegQueryStringValue(HKLM,
      'SOFTWARE\Microsoft\EdgeUpdate\Clients\' + WebView2Client, 'pv', Version) then
    if (Version <> '') and (Version <> '0.0.0.0') then
      Result := True;
end;

function NeedsWebView2(): Boolean;
begin
  Result := not WebView2Installed();
end;

procedure InitializeWizard();
var
  Marker: String;
  KeepDesktop: Boolean;
begin
  { Start with Windows is the default because a tracker that only runs when
    its window is opened records nothing before that.  An explicit opt-out
    (the Settings toggle writes StartupTask=0) is preserved across upgrades
    even though UsePreviousTasks remembers old task selections. }
  KeepDesktop := WizardIsTaskSelected('desktopicon');
  if RegQueryStringValue(HKCU, 'Software\TimeArc', 'StartupTask', Marker) and (Marker = '0') then
  begin
    if KeepDesktop then
      WizardSelectTasks('desktopicon')
    else
      WizardSelectTasks('');
  end
  else
  begin
    if KeepDesktop then
      WizardSelectTasks('startup,desktopicon')
    else
      WizardSelectTasks('startup');
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    { The app creates the data folder on first launch.  Creating it here too
      makes the portable location obvious and survives uninstall. }
    ForceDirectories(ExpandConstant('{localappdata}\TimeArc'));
    if WizardIsTaskSelected('startup') then
      RegWriteStringValue(HKCU, 'Software\TimeArc', 'StartupTask', '1')
    else
    begin
      RegWriteStringValue(HKCU, 'Software\TimeArc', 'StartupTask', '0');
      DeleteFile(ExpandConstant('{userstartup}\TimeArc.lnk'));
    end;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
  begin
    { Intentionally keep %LOCALAPPDATA%\TimeArc: history belongs to the user,
      not to the installer. }
  end;
end;
