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
; Setup waits until the app has closed itself (PrepareToInstall). Windows' own way of closing it would break it off in the middle of saving.
CloseApplications=no
RestartApplications=no
; Opening Setup.exe twice shows a note instead of a second setup.
SetupMutex=SoggyBrisket.EmailSorter.Setup{#FileTag}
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
Filename: "{win}\explorer.exe"; Parameters: "/select,""{app}\betterbird_addon\email-sorter-betterbird.xpi"""; Flags: nowait skipifsilent; Tasks: showaddon

[UninstallRun]
; Calendar reminders are handed to Windows ahead of time: take them back, or they would still appear after the app is gone.
Filename: "{app}\python\python.exe"; Parameters: """{app}\toasts.py"" --clear"; WorkingDir: "{app}"; Flags: runhidden; RunOnceId: "ClearReminders"

[Registry]
; Written by the app itself (toasts.py): the name and icon Windows shows on the reminders.
Root: HKCU; Subkey: "Software\Classes\AppUserModelId\{#AppUserId}"; Flags: dontcreatekey uninsdeletekey

[Code]
var
  BackedUp: Boolean;
  Moved: Boolean;      // the version that was installed before is in {app}\previous
  Finished: Boolean;   // the new version was checked (or the old one is back)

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

// A running program cannot be opened for writing on Windows (it can be renamed, so that says nothing). If python.exe or pythonw.exe in the install folder cannot be, the app is open.
function InUse(P: String): Boolean;
var
  S: TFileStream;
begin
  Result := False;
  if FileExists(P) then
  try
    S := TFileStream.Create(P, fmOpenReadWrite or fmShareExclusive);
    S.Free;
  except
    Result := True;
  end;
end;

function AppIsRunning(): Boolean;
begin
  Result := InUse(ExpandConstant('{app}\python\python.exe')) or InUse(ExpandConstant('{app}\python\pythonw.exe'));
end;

// ---- Update without a half-updated state: the old program is moved aside in one go, the new one is copied into a clean folder and
// checked, and if anything goes wrong the old one is moved back. Your data, output, backups, export and config folders stay where they are.

// An antivirus or the search index can hold a file for a moment, so a move is tried for a few seconds.
function MoveOne(Src, Dst: String): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to 20 do
  begin
    Result := RenameFile(Src, Dst);
    if Result then Exit;
    Sleep(250);
  end;
end;

// Moves the program (its folders and the files next to them, not the uninstaller) from one folder to another.
function MoveProgram(Src, Dst: String): Boolean;
var
  Dirs: array[0..4] of String;
  Files: TStringList;
  F: TFindRec;
  I: Integer;
begin
  Result := False;
  Dirs[0] := 'python'; Dirs[1] := 'web'; Dirs[2] := 'betterbird_addon'; Dirs[3] := 'tests'; Dirs[4] := '__pycache__';
  for I := 0 to 4 do
    if DirExists(Src + '\' + Dirs[I]) then
      if not MoveOne(Src + '\' + Dirs[I], Dst + '\' + Dirs[I]) then Exit;
  Files := TStringList.Create;
  try
    if FindFirst(Src + '\*', F) then
    try
      repeat
        if (F.Attributes and FILE_ATTRIBUTE_DIRECTORY = 0) and (Pos('unins', Lowercase(F.Name)) <> 1) then Files.Add(F.Name);
      until not FindNext(F);
    finally
      FindClose(F);
    end;
    for I := 0 to Files.Count - 1 do
      if not MoveOne(Src + '\' + Files[I], Dst + '\' + Files[I]) then Exit;
    Result := True;
  finally
    Files.Free;
  end;
end;

procedure CopyConfig(Src, Dst: String);
var
  F: TFindRec;
begin
  ForceDirectories(Dst);
  if FindFirst(Src + '\*.json', F) then
  try
    repeat
      if (CompareText(F.Name, 'settings.json') <> 0) and (CompareText(F.Name, 'vault.json') <> 0) and (Pos('_user.json', Lowercase(F.Name)) = 0) then
        FileCopy(Src + '\' + F.Name, Dst + '\' + F.Name, False);
    until not FindNext(F);
  finally
    FindClose(F);
  end;
end;

function InstalledVersion(): String;
var
  S: AnsiString;
begin
  Result := '';
  if LoadStringFromFile(ExpandConstant('{app}\VERSION'), S) then Result := Trim(String(S));
end;

// Puts the old version back over whatever the new one left behind.
function PutBack(): Boolean;
var
  App, Prev, Bad: String;
begin
  App := ExpandConstant('{app}');
  Prev := App + '\previous';
  Result := True;
  if FileExists(Prev + '\complete') then
  begin
    DeleteFile(Prev + '\complete');
    Bad := App + '\failed-update';
    DelTree(Bad, True, True, True);
    ForceDirectories(Bad);
    MoveProgram(App, Bad);
    CopyConfig(Prev + '\config', App + '\config');
    Result := MoveProgram(Prev, App);
    DelTree(Bad, True, True, True);
  end
  else
    Result := MoveProgram(Prev, App);   // stopped while moving aside: nothing new had been copied yet
  if Result then
  begin
    DelTree(Prev, True, True, True);
    if RegKeyExists(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\' + ExpandConstant('{#SetupSetting("AppId")}') + '_is1') then
      RegWriteStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\' + ExpandConstant('{#SetupSetting("AppId")}') + '_is1', 'DisplayVersion', InstalledVersion());
  end;
  Moved := False;
end;

function MoveAside(): Boolean;
var
  App, Prev: String;
begin
  Result := True;
  App := ExpandConstant('{app}');
  Prev := App + '\previous';
  if not FileExists(App + '\server.py') then Exit;
  ForceDirectories(Prev);
  CopyConfig(App + '\config', Prev + '\config');
  Result := MoveProgram(App, Prev) and SaveStringToFile(Prev + '\complete', InstalledVersion(), False);
  if Result then
    Moved := True
  else
    PutBack();
end;

// 1 if version A is newer than B, -1 if older, 0 if the same. Both look like 2026.12.21.8.
function CompareVersions(A, B: String): Integer;
var
  X, Y, P: Integer;
begin
  Result := 0;
  while (Result = 0) and ((A <> '') or (B <> '')) do
  begin
    P := Pos('.', A); if P = 0 then P := Length(A) + 1;
    X := StrToIntDef(Copy(A, 1, P - 1), 0); Delete(A, 1, P);
    P := Pos('.', B); if P = 0 then P := Length(B) + 1;
    Y := StrToIntDef(Copy(B, 1, P - 1), 0); Delete(B, 1, P);
    if X > Y then Result := 1 else if X < Y then Result := -1;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  App, Old: String;
  Code: Integer;
  Good: Boolean;
begin
  if CurStep <> ssPostInstall then Exit;
  App := ExpandConstant('{app}');
  Good := Exec(App + '\python\python.exe', '"' + App + '\healthcheck.py" {#AppVersion}', App, SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
  if Good then
  begin
    Finished := True;
    Moved := False;
    DelTree(App + '\previous', True, True, True);
    Log('Health check passed.');
  end
  else
  begin
    Log('Health check failed with code ' + IntToStr(Code));
    if Moved and PutBack() then
    begin
      Finished := True;
      Old := InstalledVersion();
      SuppressibleMsgBox('Version {#AppVersion} does not start on this computer, so version ' + Old + ' was put back. Your data was not touched.', mbError, MB_OK, IDOK);
    end
    else
      SuppressibleMsgBox('Email Sorter was copied, but it does not start on this computer (code ' + IntToStr(Code) + ').', mbError, MB_OK, IDOK);
  end;
  // Started by the app's own "Download and install" (Settings > Update): open the app again, whichever version it is now.
  if IsAppUpdate() then
    Exec(App + '\python\pythonw.exe', '"' + App + '\app.pyw"', App, SW_SHOWNORMAL, ewNoWait, Code);
end;

// Cancelled or failed halfway: the old version comes back.
procedure DeinitializeSetup();
begin
  if Moved and not Finished then PutBack();
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  I: Integer;
  Old: String;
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
    if SuppressibleMsgBox('Email Sorter is still running. Close it first (Quit, top right of the app), then press Retry.', mbConfirmation, MB_RETRYCANCEL, IDCANCEL) = IDCANCEL then
    begin
      Result := 'Setup stopped because Email Sorter is still running. Quit it and run Setup again.';
      Exit;
    end;
  end;
  // An earlier update that was cut off (power loss, for example) left the old version aside: put it back before starting over.
  if DirExists(ExpandConstant('{app}\previous')) then PutBack();
  Old := InstalledVersion();
  if (Old <> '') and (CompareVersions(Old, '{#AppVersion}') > 0) then
  begin
    if IsAppUpdate() then
      Result := 'Version ' + Old + ' is already installed, and it is newer than {#AppVersion}.'
    else if SuppressibleMsgBox('Version ' + Old + ' is installed. This setup holds the older version {#AppVersion}, which may lack security fixes.' + #13#10 + #13#10 + 'Go back to the older version?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) <> IDYES then
      Result := 'Setup stopped: the newer version ' + Old + ' stays installed.';
    if Result <> '' then Exit;
  end;
  if not MoveAside() then
    Result := 'Setup could not move the installed version aside (another program is using its files). Nothing was changed. Restart Windows and run Setup again.';
end;

function InitializeUninstall(): Boolean;
begin
  Result := True;
  while AppIsRunning() do
  begin
    if SuppressibleMsgBox('Email Sorter is still running. Close it first (Quit, top right of the app), then press Retry.', mbConfirmation, MB_RETRYCANCEL, IDCANCEL) = IDCANCEL then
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
