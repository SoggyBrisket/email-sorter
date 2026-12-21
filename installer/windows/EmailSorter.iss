; Inno Setup script for Email Sorter. Build it with installer\windows\build.ps1 (see docs\DEVELOPING.md).
; Defines passed on the command line by build.ps1:  /DAppVersion=2026.12.20.1  /DSourceDir=<staged app folder>  /DOutputDir=<where Setup.exe goes>

#ifndef AppVersion
  #define AppVersion "0.0.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\..\build\stage"
#endif
#ifndef OutputDir
  #define OutputDir "..\..\dist"
#endif
; Edition: "standard" (what everyone installs) or "test" (adds the test lab: fake Betterbird and demo data). The test one has its own
; install folder, name and id, so both can be installed side by side and the test one never touches your real data.
#ifndef Edition
  #define Edition "standard"
#endif
#if Edition == "test"
  #define AppTitle "Email Sorter (Test)"
  #define AppGuid "{{6E3F1B2A-5C7D-4B8E-9A41-2D0C8F7E1A94}"
  #define DirName "EmailSorterTest"
  #define FileTag "-Test"
  #define AppUserId "SoggyBrisket.EmailSorter.Test"
#else
  #define AppTitle "Email Sorter"
  #define AppGuid "{{6E3F1B2A-5C7D-4B8E-9A41-2D0C8F7E1A93}"
  #define DirName "EmailSorter"
  #define FileTag ""
  #define AppUserId "SoggyBrisket.EmailSorter"
#endif

[Setup]
AppId={#AppGuid}
AppName={#AppTitle}
AppVersion={#AppVersion}
AppVerName={#AppTitle} {#AppVersion}
AppPublisher=SoggyBrisket
AppCopyright=Copyright (c) 2026 SoggyBrisket. GNU AGPL-3.0
AppPublisherURL=https://github.com/SoggyBrisket/email-sorter
AppSupportURL=https://github.com/SoggyBrisket/email-sorter/issues
VersionInfoVersion={#AppVersion}
DefaultDirName={localappdata}\{#DirName}
DefaultGroupName={#AppTitle}
DisableProgramGroupPage=yes
; Per-user install: no administrator rights, and the app can write its own database and update itself in this folder.
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern
WizardImageFile=wizard-large.bmp
WizardSmallImageFile=wizard-small.bmp
SetupIconFile={#SourceDir}\web\icon.ico
UninstallDisplayIcon={app}\web\icon.ico
LicenseFile={#SourceDir}\LICENSE
InfoBeforeFile=before-install.txt
OutputDir={#OutputDir}
OutputBaseFilename=EmailSorter-Setup-{#AppVersion}{#FileTag}
Compression=lzma2/ultra
SolidCompression=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "showaddon"; Description: "Show the Betterbird add-on file when setup finishes (to install it in Betterbird)"; GroupDescription: "Betterbird:"; Flags: unchecked

[InstallDelete]
; Old program files go; data, output, backups and your settings are never listed here.
Type: filesandordirs; Name: "{app}\web"
Type: filesandordirs; Name: "{app}\betterbird_addon"
Type: files; Name: "{app}\*.py"
Type: files; Name: "{app}\*.pyw"
; A private environment made by the Python-based installer is no longer needed: this setup brings its own Python.
Type: filesandordirs; Name: "{app}\.venv"
Type: files; Name: "{app}\config\.shipped.json"

[Files]
; The app. Config files you edited are copied to backups\ first (see BackupConfig below).
Source: "{#SourceDir}\*"; DestDir: "{app}"; Excludes: "config\settings.json,config\rules_user.json,config\replies_user.json*,config\vault.json,config\*.enc,config\*.bak,config\*.new,data\*,output\*,backups\*"; Flags: ignoreversion recursesubdirs createallsubdirs; BeforeInstall: BackupConfig
; Your own rules start empty and are never replaced.
Source: "{#SourceDir}\config\rules_user.json"; DestDir: "{app}\config"; Flags: onlyifdoesntexist uninsneveruninstall

[Icons]
Name: "{autoprograms}\{#AppTitle}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\web\icon.ico"; AppUserModelID: "{#AppUserId}"
Name: "{autodesktop}\{#AppTitle}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\web\icon.ico"; AppUserModelID: "{#AppUserId}"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app.pyw"""; WorkingDir: "{app}"; Description: "Open {#AppTitle}"; Flags: nowait postinstall skipifsilent
; Started by the app's own "Download and install" (Settings > Update): open the app again when done.
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app.pyw"""; WorkingDir: "{app}"; Flags: nowait; Check: IsAppUpdate
Filename: "{win}\explorer.exe"; Parameters: "/select,""{app}\betterbird_addon\email-sorter-betterbird.xpi"""; Flags: nowait skipifsilent; Tasks: showaddon

[Code]
var
  BackedUp: Boolean;

// Copy the built-in config files that are already installed to backups\ once, so a file you edited by hand is never lost.
procedure BackupConfig();
var
  Src, Dst, Name: String;
  Names: TArrayOfString;
  I: Integer;
begin
  if BackedUp then Exit;
  BackedUp := True;
  Src := ExpandConstant('{app}\config');
  if not DirExists(Src) then Exit;
  Dst := ExpandConstant('{app}\backups\config-before-setup-' + GetDateTimeString('yyyymmdd-hhnnss', '-', ':'));
  ForceDirectories(Dst);
  SetArrayLength(Names, 6);
  Names[0] := 'rules_common.json';
  Names[1] := 'rules_proton.json';
  Names[2] := 'rules_gmail.json';
  Names[3] := 'risk.json';
  Names[4] := 'themes.json';
  Names[5] := 'replies.json';
  for I := 0 to GetArrayLength(Names) - 1 do
  begin
    Name := Names[I];
    if FileExists(Src + '\' + Name) then
      FileCopy(Src + '\' + Name, Dst + '\' + Name, False);
  end;
end;

// Started by the app itself to update (Settings > Update passes /UPDATE=1).
function IsAppUpdate(): Boolean;
begin
  Result := ExpandConstant('{param:UPDATE|0}') = '1';
end;

// A running program cannot be renamed on Windows. If python.exe or pythonw.exe in the install folder cannot be, the app is open.
function InUse(P: String): Boolean;
var
  T: String;
begin
  Result := False;
  T := P + '.chk';
  if FileExists(P) then
  begin
    if RenameFile(P, T) then
      RenameFile(T, P)
    else
      Result := True;
  end;
end;

function AppIsRunning(): Boolean;
begin
  Result := InUse(ExpandConstant('{app}\python\python.exe')) or InUse(ExpandConstant('{app}\python\pythonw.exe'));
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  I: Integer;
begin
  Result := '';
  // Started by the app: it is closing itself right now, so give it up to a minute before asking.
  if IsAppUpdate() then
    for I := 1 to 120 do
    begin
      if not AppIsRunning() then Break;
      Sleep(500);
    end;
  while AppIsRunning() do
  begin
    if MsgBox('Email Sorter is still running. Close it first (Quit, top right of the app), then press Retry.', mbConfirmation, MB_RETRYCANCEL) = IDCANCEL then
    begin
      Result := 'Setup stopped because Email Sorter is still running. Quit it and run Setup again.';
      Exit;
    end;
  end;
end;

function InitializeUninstall(): Boolean;
begin
  Result := True;
  while AppIsRunning() do
  begin
    if MsgBox('Email Sorter is still running. Close it first (Quit, top right of the app), then press Retry.', mbConfirmation, MB_RETRYCANCEL) = IDCANCEL then
    begin
      Result := False;
      Exit;
    end;
  end;
end;

// Copies your data (database, settings, rules, reports, backups) into a new dated folder inside a folder you choose.
// The fake demo mail is left out. Returns True only when every copy worked, so nothing is deleted after a half-finished export.
function ExportData(Target: String): Boolean;
var
  Dest, App, Cmd: String;
  Code: Integer;
  I: Integer;
  Names: array[0..3] of String;
begin
  Result := False;
  App := ExpandConstant('{app}');
  Dest := AddBackslash(Target) + 'EmailSorter data ' + GetDateTimeString('yyyy-mm-dd hh-nn', '-', ':');
  if not ForceDirectories(Dest) then Exit;
  Names[0] := 'data'; Names[1] := 'config'; Names[2] := 'output'; Names[3] := 'backups';
  for I := 0 to 3 do
  begin
    if DirExists(App + '\' + Names[I]) then
    begin
      Cmd := '"' + App + '\' + Names[I] + '" "' + Dest + '\' + Names[I] + '" /E /R:1 /W:1 /NFL /NDL /NJH /NJS /NP';
      if Names[I] = 'data' then Cmd := Cmd + ' /XD "' + App + '\data\demo"';
      if not Exec(ExpandConstant('{sys}\robocopy.exe'), Cmd, '', SW_HIDE, ewWaitUntilTerminated, Code) then Exit;
      if Code >= 8 then Exit;   // robocopy: 0 to 7 mean success
    end;
  end;
  SaveStringToFile(Dest + '\READ ME.txt',
    'Email Sorter data export' + #13#10 + #13#10 +
    'To use it again: install Email Sorter, quit it, then copy the folders data, config, output and backups from here into the Email Sorter folder ' +
    '(Start Menu > Email Sorter > right-click > Open file location shows where it is; normally %LOCALAPPDATA%\EmailSorter), replacing what is there.' + #13#10 +
    'If you had a PIN, your data is still encrypted and you need the same PIN.' + #13#10 +
    'Your mail export folders (Proton, Gmail) are not part of this; they were never changed.' + #13#10, False);
  Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Folder: String;
  Exported: Boolean;
begin
  if (CurUninstallStep = usUninstall) and not UninstallSilent then
  begin
    // Optional export, before anything is removed.
    if MsgBox('Save a copy of your Email Sorter data before uninstalling?' + #13#10 + #13#10 +
              'This copies your database, settings, rules, reports and backups into a folder you choose.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
    begin
      Folder := GetEnv('USERPROFILE') + '\Documents';
      Exported := False;
      while not Exported do
      begin
        if not BrowseForFolder('Choose where to save your data copy:', Folder, False) then
        begin
          if MsgBox('No folder chosen. Continue without saving a copy?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then Break;
        end
        else if ExportData(Folder) then
        begin
          Exported := True;
          MsgBox('Your data was copied into a new folder inside:' + #13#10 + Folder, mbInformation, MB_OK);
        end
        else if MsgBox('The copy did not finish (is there enough space, and can you write to that folder?). Try another folder?', mbError, MB_YESNO) = IDNO then
          Break;
      end;
    end;
  end;
  if CurUninstallStep = usPostUninstall then
  begin
    // Your database, settings, reports and backups stay unless you say so twice. Mail export folders are never inside this folder.
    if MsgBox('Also delete your Email Sorter data (database, settings, rules, reports, backups) from ' + ExpandConstant('{app}') + '?' + #13#10 + #13#10 +
              'Your mail export folders are not touched either way.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      if MsgBox('Are you sure? This cannot be undone.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(ExpandConstant('{app}'), True, True, True);
  end;
end;
