; School Intercom — Classroom Client: εγκαταστάτης ανά χρήστη (Φάση 5A, docs/phase5.md §4).
; Φτιάχνεται από το tools\build_release.py (ISCC /DAppVersion=... /DSourceDir=...).
;
; Αρχική επιλογή ενέργειας, έπειτα μόνο τα αναγκαία βήματα.
; Νέος Client: εντοπισμός Manager, κωδικός, στοιχεία, επιπλέον ενέργειες.
; Ενημέρωση/αποθηκευμένες ρυθμίσεις: διατήρηση ταυτότητας και επιπλέον ενέργειες.
; Οι έλεγχοι γίνονται πριν από την αντιγραφή αρχείων με το install-check.ps1 (PowerShell)·
; μετά την αντιγραφή ο Client εγγράφεται με τον κωδικό και εγκρίνεται αμέσως.
;
; Παράμετροι (και για αθόρυβη εγκατάσταση /VERYSILENT /SUPPRESSMSGBOXES):
;   /CODE=<XXXX-XXXX-XXXX> /ROOM=<αίθουσα> /PC=<όνομα> [/MANAGERHOST=<IP>]
;   /DEFENDER (εξαίρεση Defender, ζητά διαχειριστή) /NOENROLL /NOSTART
;   /DIR=, /DATADIR=, /RUNNAME=, /MANAGERCERT= μόνο για τις αυτόματες δοκιμές.
; Το build-release κολλά στο τέλος του setup.exe το υπογεγραμμένο πακέτο ενημέρωσης (.sicu)·
; ο εγκαταστάτης το αγνοεί, ο Manager το διαβάζει στην «Εισαγωγή…».
; Απεγκατάσταση: ρωτά για «Πλήρη αφαίρεση» (προεπιλογή Όχι)· αθόρυβα μόνο με /PURGE.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
  #error "Δώστε /DSourceDir=<dist\release\έκδοση> (tools\build_release.py)"
#endif

#if !FileExists("generated\network-commands.isi")
 #error "Missing generated/network-commands.isi: run build-release"
#endif
#include "generated\network-commands.isi"

[Setup]
#ifndef ClientAppId
 #define ClientAppId "6B0E7C55-2F3D-4C41-9E0B-5C1D2A7E9F10"
#endif
AppId={{{#ClientAppId}}
AppName=School Intercom Client
AppVersion={#AppVersion}
AppVerName=School Intercom Client {#AppVersion}
AppPublisher=School Intercom
DefaultDirName={localappdata}\sch-intercom
DisableWelcomePage=yes
DisableReadyPage=yes
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputBaseFilename=sch-intercom-client-{#AppVersion}-setup
#ifdef TestBuild
Compression=none
SolidCompression=no
#else
Compression=lzma2
SolidCompression=yes
#endif
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
CloseApplications=no
SetupLogging=yes
UninstallDisplayName=School Intercom Client
#if FileExists(AddBackslash(SourceDir) + "app.ico")
; Εικονίδιο του setup.exe και στις «Εφαρμογές» των Windows (απόφαση χρήστη 4/12/2026).
; Το {app}\app.ico μένει σταθερό και μετά από αυτόματες ενημερώσεις (versions\<έκδοση>).
SetupIconFile={#SourceDir}\app.ico
UninstallDisplayIcon={app}\app.ico
#endif

[Languages]
#if !FileExists(SourcePath + "Greek.isl")
 #error "Λείπει το installer/Greek.isl"
#endif
Name: "el"; MessagesFile: "Greek.isl"

[Tasks]
Name: "privatenet"; Description: "Ορισμός του δικτύου του σχολείου ως ιδιωτικού"
Name: "defender"; Description: "Εξαίρεση του φακέλου στο Windows Defender (ζητά κωδικό διαχειριστή, μία φορά)"; Flags: unchecked

[Files]
Source: "install-check.ps1"; Flags: dontcopy
#if FileExists(AddBackslash(SourceDir) + "app.ico")
Source: "{#SourceDir}\app.ico"; DestDir: "{app}"; Flags: ignoreversion
#endif
Source: "{#SourceDir}\*"; DestDir: "{app}\versions\{#AppVersion}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "{code:RunName}"; ValueData: """{app}\versions\{#AppVersion}\python\pythonw.exe"" -m client.supervisor --home ""{app}"""; Flags: uninsdeletevalue

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Code]
const
  ClientAppKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{{#ClientAppId}}_is1';
  EM_SETCUEBANNER = $1501;
  EM_SETMARGINS = $00D3;
  EC_LEFTMARGIN = 1;
  { Αποτελέσματα του install-check.ps1 }
  CHECK_OK = 0;
  CHECK_NOT_FOUND = 1;
  CHECK_WRONG = 2;
  CHECK_BUSY = 3;
  CHECK_MANY = 4;
  { Χρώματα (BGR): error #c42b1c, ok #107c10, κείμενο text_muted, error_light #fff6f5 }
  COLOR_ERROR = $1C2BC4;
  COLOR_OK = $107C10;
  COLOR_MUTED = $555555;
  COLOR_ERROR_LIGHT = $F5F6FF;

var
  ActionPage, RemovePage: TWizardPage;
  InstallRadio, UpdateRadio, RemoveRadio: TNewRadioButton;
  PurgeBox, PrivateTask, DefenderTask: TNewCheckBox;
  TasksNotice: TNewStaticText; TasksNoticeIcon: TBitmapImage;
  Existing, Removing: Boolean;
  InstalledHome, InstalledVersion: String;
  ManagerPage: TInputQueryWizardPage;
  CodePage: TWizardPage;
  InfoPage: TInputQueryWizardPage;
  CodeBoxes: array[0..2] of TNewEdit;
  StatusIcon: array[0..2] of TNewStaticText;
  StatusTitle: array[0..2] of TNewStaticText;
  StatusText: array[0..2] of TNewStaticText;
  NewIdentity: Boolean;
  FoundHost: String;
  CheckReason: String;
  Filling: Boolean;

#include "wizard-style.isi"
#include "version-check.isi"

function HasSwitch(const Name: String): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), '/' + Name) = 0 then
      Result := True;
end;

function Clean(const Value: String): String;
begin
  Result := Trim(Value);
  StringChangeEx(Result, '"', '', True);
end;

function DataDir: String;
begin
  Result := ExpandConstant('{param:DATADIR|}');
  if Result = '' then
    Result := ExpandConstant('{%USERPROFILE}') + '\.school-intercom';
end;

function RunName(Param: String): String;
begin
  Result := ExpandConstant('{param:RUNNAME|SchoolIntercomClient}');
end;

function SendMessageText(Wnd: HWND; Msg: Cardinal; WParam: Longint; LParam: String): Longint;
  external 'SendMessageW@user32.dll stdcall';
function SendMessageInt(Wnd: HWND; Msg: Cardinal; WParam: Longint; LParam: Longint): Longint;
  external 'SendMessageW@user32.dll stdcall';

{ Γκρι ένδειξη μέσα στο κενό πεδίο (μένει και με τον κέρσορα μέσα, σβήνει όταν γράψετε). }
procedure SetHint(Edit: TWinControl; const Text: String);
begin
  SendMessageText(Edit.Handle, EM_SETCUEBANNER, 1, Text);
end;

{ Υποχρεωτικό πεδίο: bold ετικέτα και ένα κόκκινο * δίπλα της. }
procedure MarkLabel(Page: TWizardPage; Lbl: TNewStaticText);
var
  Star: TNewStaticText;
begin
  Lbl.Font.Style := [fsBold];
  { Οι ετικέτες της σελίδας έχουν όλο το πλάτος· στενεύει στο κείμενο για να μπει το * δίπλα. }
  Lbl.WordWrap := False;
  Lbl.AutoSize := True;
  Star := TNewStaticText.Create(Page);
  Star.Parent := Lbl.Parent;
  Star.Caption := '*';
  Star.Font.Style := [fsBold];
  Star.Font.Color := clRed;
  Star.Top := Lbl.Top;
  Star.Left := Lbl.Left + Lbl.Width + ScaleX(3);
end;

procedure MarkRequired(Index: Integer);
begin
  MarkLabel(InfoPage, InfoPage.PromptLabels[Index]);
end;

function Python(Windowed: Boolean): String;
begin
  Result := ExpandConstant('{app}\versions\{#AppVersion}\python\');
  if Windowed then
    Result := Result + 'pythonw.exe'
  else
    Result := Result + 'python.exe';
end;

function HomeArgs: String;
begin
  Result := '-m client.ctl --home "' + ExpandConstant('{app}') + '" --data-dir "' + DataDir + '"';
end;

function ManagerHost: String;
begin
  Result := Clean(ManagerPage.Values[0]);
end;

function InstallCode: String;
begin
  Result := Uppercase(Clean(CodeBoxes[0].Text + CodeBoxes[1].Text + CodeBoxes[2].Text));
  if Length(Result) = 12 then
    Result := Copy(Result, 1, 4) + '-' + Copy(Result, 5, 4) + '-' + Copy(Result, 9, 4);
end;

function Room: String;
begin
  Result := Clean(InfoPage.Values[0]);
end;

function ComputerName: String;
begin
  Result := Clean(InfoPage.Values[1]);
end;

{ ------------------------------------------------------------ μηνύματα κάτω αριστερά }
procedure AddStatus(Index: Integer; Page: TWizardPage);
begin
  StatusIcon[Index] := TNewStaticText.Create(Page);
  StatusIcon[Index].Parent := Page.Surface;
  StatusIcon[Index].Font.Name := 'Segoe UI Symbol';
  StatusIcon[Index].Font.Size := 14;
  StatusIcon[Index].Left := 0;
  StatusIcon[Index].Top := Page.SurfaceHeight - ScaleY(42);
  StatusTitle[Index] := TNewStaticText.Create(Page);
  StatusTitle[Index].Parent := Page.Surface;
  StatusTitle[Index].Left := ScaleX(30);
  StatusTitle[Index].Top := Page.SurfaceHeight - ScaleY(40);
  StatusText[Index] := TNewStaticText.Create(Page);
  StatusText[Index].Parent := Page.Surface;
  StatusText[Index].Left := ScaleX(30);
  StatusText[Index].Top := Page.SurfaceHeight - ScaleY(20);
  StatusText[Index].Font.Color := COLOR_MUTED;
end;

{ Kind: '' καθαρό, 'busy' γκρι χωρίς εικονίδιο, 'error' κόκκινο ✖, 'ok' πράσινο ✔ }
procedure ShowStatus(Index: Integer; const Kind, Title, Text: String);
begin
  StatusIcon[Index].Caption := '';
  StatusTitle[Index].Caption := Title;
  StatusText[Index].Caption := Text;
  StatusTitle[Index].Font.Color := COLOR_MUTED;
  StatusTitle[Index].Left := ScaleX(30);
  if Kind = 'error' then
  begin
    StatusIcon[Index].Caption := #$2716;
    StatusIcon[Index].Font.Color := COLOR_ERROR;
    StatusTitle[Index].Font.Color := COLOR_ERROR;
  end
  else if Kind = 'ok' then
  begin
    StatusIcon[Index].Caption := #$2714;
    StatusIcon[Index].Font.Color := COLOR_OK;
    StatusTitle[Index].Font.Color := COLOR_OK;
  end
  else if Kind = 'busy' then
  begin
    StatusTitle[Index].Left := 0;
    StatusTitle[Index].Top := StatusText[Index].Top;
    StatusTitle[Index].Caption := '';
    StatusText[Index].Left := 0;
  end;
  if Kind <> 'busy' then
  begin
    StatusTitle[Index].Top := StatusIcon[Index].Top + ScaleY(2);
    StatusText[Index].Left := ScaleX(30);
  end;
  WizardForm.Update;
end;

{ ------------------------------------------------------------ κωδικός σε 3 κουτιά }
procedure SetCodeError(Error: Boolean);
var
  I: Integer;
begin
  for I := 0 to 2 do
    if Error then
      CodeBoxes[I].Color := COLOR_ERROR_LIGHT
    else
      CodeBoxes[I].Color := clWindow;
end;

{ Βήμα 2: ο Manager που βρέθηκε στο Βήμα 1 (mockup setup-2). }
procedure ShowFound;
begin
  if FoundHost <> '' then
    ShowStatus(1, 'ok', 'Βρέθηκε Manager.',
      FoundHost + '. Γράψτε τον κωδικό εγκατάστασής του.')
  else
    ShowStatus(1, '', '', '');
end;

procedure FocusBox(Index: Integer);
begin
  if WizardForm.CurPageID = CodePage.ID then
    WizardForm.ActiveControl := CodeBoxes[Index];
end;

{ Επικόλληση (Ctrl+V) ή πληκτρολόγηση πέρα από τα 4: μοιράζεται σε όλα τα κουτιά. }
procedure CodeChange(Sender: TObject);
var
  All, Letters: String;
  I: Integer;
begin
  if Filling then
    exit;
  SetCodeError(False);
  ShowFound;
  All := Uppercase(CodeBoxes[0].Text + CodeBoxes[1].Text + CodeBoxes[2].Text);
  Letters := '';
  for I := 1 to Length(All) do
    if ((All[I] >= 'A') and (All[I] <= 'Z')) or ((All[I] >= '0') and (All[I] <= '9')) then
      Letters := Letters + All[I];
  if (Length(CodeBoxes[0].Text) <= 4) and (Length(CodeBoxes[1].Text) <= 4) and
     (Length(CodeBoxes[2].Text) <= 4) and (Letters = All) then
  begin
    { Συνηθισμένη πληκτρολόγηση: κεφαλαία και μετάβαση στο επόμενο κουτί στα 4. }
    for I := 0 to 1 do
      if (Sender = CodeBoxes[I]) and (Length(CodeBoxes[I].Text) = 4) then
        FocusBox(I + 1);
    exit;
  end;
  Filling := True;
  try
    for I := 0 to 2 do
    begin
      CodeBoxes[I].Text := Copy(Letters, I * 4 + 1, 4);
      CodeBoxes[I].SelStart := Length(CodeBoxes[I].Text);
    end;
    if Length(Letters) >= 12 then
      FocusBox(2)
    else
      FocusBox(Length(Letters) div 4);
  finally
    Filling := False;
  end;
end;

procedure CodeKeyPress(Sender: TObject; var Key: Char);
begin
  if (Key >= 'a') and (Key <= 'z') then
    Key := Chr(Ord(Key) - 32);
end;

procedure CreateCodePage;
var
  Title, Hint, Dash, Measure: TNewStaticText;
  I, BoxWidth, Gap, Left, Margin: Integer;
begin
  CodePage := CreateCustomPage(ManagerPage.ID, 'Βήμα 3: Κωδικός εγκατάστασης',
    'Με τον σωστό κωδικό ο υπολογιστής εγκρίνεται αυτόματα.');
  Title := TNewStaticText.Create(CodePage);
  Title.Parent := CodePage.Surface;
  Title.Caption := 'Κωδικός εγκατάστασης';
  Title.Top := ScaleY(16);
  Title.AutoSize := True;
  Title.Left := (CodePage.SurfaceWidth - Title.Width) div 2;
  MarkLabel(CodePage, Title);
  Title.Left := (CodePage.SurfaceWidth - Title.Width - ScaleX(10)) div 2;
  BoxWidth := ScaleX(92);
  Gap := ScaleX(28);
  Left := (CodePage.SurfaceWidth - 3 * BoxWidth - 2 * Gap) div 2;
  for I := 0 to 2 do
  begin
    CodeBoxes[I] := TNewEdit.Create(CodePage);
    CodeBoxes[I].Parent := CodePage.Surface;
    CodeBoxes[I].Font.Name := 'Consolas';
    CodeBoxes[I].Font.Size := 18;
    CodeBoxes[I].Width := BoxWidth;
    CodeBoxes[I].Left := Left + I * (BoxWidth + Gap);
    CodeBoxes[I].Top := Title.Top + Title.Height + ScaleY(14);
    CodeBoxes[I].OnChange := @CodeChange;
    CodeBoxes[I].OnKeyPress := @CodeKeyPress;
    { Στο κέντρο του κουτιού: το Consolas έχει σταθερό πλάτος, οπότε 4 χαρακτήρες πιάνουν
      πάντα το ίδιο· το αριστερό περιθώριο είναι το μισό του χώρου που περισσεύει. }
    Measure := TNewStaticText.Create(CodePage);
    Measure.Parent := CodePage.Surface;
    Measure.AutoSize := True;
    Measure.Font.Name := 'Consolas';
    Measure.Font.Size := 18;
    Measure.Caption := 'MMMM';
    Margin := (CodeBoxes[I].ClientWidth - Measure.Width) div 2 - 1;
    Measure.Free;
    if Margin > 0 then
      SendMessageInt(CodeBoxes[I].Handle, EM_SETMARGINS, EC_LEFTMARGIN, Margin);
    if I > 0 then
    begin
      Dash := TNewStaticText.Create(CodePage);
      Dash.Parent := CodePage.Surface;
      Dash.Caption := #$2013;
      Dash.Font.Size := 16;
      Dash.Font.Color := COLOR_MUTED;
      Dash.Left := CodeBoxes[I].Left - Gap div 2 - ScaleX(5);
      Dash.Top := CodeBoxes[I].Top + ScaleY(6);
    end;
  end;
  Title.Left := (CodePage.SurfaceWidth - Title.Width - ScaleX(10)) div 2;
  Hint := TNewStaticText.Create(CodePage);
  Hint.Parent := CodePage.Surface;
  Hint.Caption := 'Από τον Manager: Ασφάλεια ' + #$2192 + ' Πιστοποιητικά';
  Hint.Font.Color := COLOR_MUTED;
  Hint.AutoSize := True;
  Hint.Top := CodeBoxes[0].Top + CodeBoxes[0].Height + ScaleY(8);
  Hint.Left := (CodePage.SurfaceWidth - Hint.Width) div 2;
  AddStatus(1, CodePage);
end;

{ ------------------------------------------------------------ install-check.ps1 }
function ReadValue(const FileName, Key: String): String;
var
  Lines: TArrayOfString;
  I: Integer;
begin
  Result := '';
  if LoadStringsFromFile(FileName, Lines) then
    for I := 0 to GetArrayLength(Lines) - 1 do
      if Pos(Key + '=', Lines[I]) = 1 then
        Result := Copy(Lines[I], Length(Key) + 2, Length(Lines[I]));
end;

{ Τρέχει τον έλεγχο· επιστρέφει τον κωδικό εξόδου (CHECK_*) και γεμίζει FoundHost/CheckReason. }
function RunCheck(const Action, Host, Code: String): Integer;
var
  Script, Output, Args: String;
  ResultCode: Integer;
begin
  ExtractTemporaryFile('install-check.ps1');
  Script := ExpandConstant('{tmp}\install-check.ps1');
  Output := ExpandConstant('{tmp}\install-check.txt');
  DeleteFile(Output);
  Args := '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + Script + '" -Action ' +
    Action + ' -Out "' + Output + '"';
  if Host <> '' then
    Args := Args + ' -ManagerHost "' + Host + '"';
  if Code <> '' then
    Args := Args + ' -Code "' + Code + '"';
  if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), Args, '', SW_HIDE,
      ewWaitUntilTerminated, ResultCode) then
    ResultCode := 5;
  Result := ResultCode;
  CheckReason := ReadValue(Output, 'reason');
  if ReadValue(Output, 'host') <> '' then
    FoundHost := ReadValue(Output, 'host');
  Log('install-check ' + Action + ': ' + IntToStr(ResultCode) + ' ' + ReadValue(Output, 'status') +
    ' host=' + FoundHost + ' ' + CheckReason);
end;

{ Βήμα 1: True όταν βρέθηκε Manager (FoundHost), αλλιώς τίτλος και κείμενο του μηνύματος. }
function CheckManager(var Title, Text: String): Boolean;
var
  Code: Integer;
begin
  FoundHost := '';
  Code := RunCheck('find', ManagerHost, '');
  Result := Code = CHECK_OK;
  if Result then
    exit;
  if (Code = CHECK_NOT_FOUND) and (ManagerHost <> '') then
  begin
    Title := 'Δεν απαντά Manager στο ' + ManagerHost + '.';
    Text := 'Ελέγξτε τη διεύθυνση, ή αφήστε το κενό για αυτόματο εντοπισμό.';
  end
  else if Code = CHECK_NOT_FOUND then
  begin
    Title := 'Δεν βρέθηκε Manager.';
    Text := 'Βεβαιωθείτε ότι ο Manager είναι ανοιχτός και Κύριος, ή γράψτε τη διεύθυνσή του.';
  end
  else if Code = CHECK_MANY then
  begin
    Title := 'Βρέθηκαν περισσότεροι από έναν Manager.';
    Text := 'Γράψτε τη διεύθυνση του Κύριου Manager.';
  end
  else
  begin
    Title := 'Ο έλεγχος δεν ολοκληρώθηκε.';
    Text := CheckReason;
  end;
end;

{ Βήμα 2 }
function CheckCode(var Title, Text: String): Boolean;
var
  Code: Integer;
begin
  Code := RunCheck('check', FoundHost, InstallCode);
  Result := Code = CHECK_OK;
  if Result then
    exit;
  if Code = CHECK_WRONG then
  begin
    Title := 'Ο κωδικός δεν έγινε δεκτός.';
    Text := 'Manager ' + FoundHost + '. Ελέγξτε τον στο Ασφάλεια ' + #$2192 + ' Πιστοποιητικά.';
  end
  else if Code = CHECK_BUSY then
  begin
    Title := 'Πολλές λάθος προσπάθειες.';
    Text := 'Δοκιμάστε ξανά σε ένα λεπτό.';
  end
  else if Code = CHECK_NOT_FOUND then
  begin
    Title := 'Δεν απαντά Manager στο ' + FoundHost + '.';
    Text := 'Πατήστε «Προηγούμενο» για άλλη διεύθυνση.';
  end
  else
  begin
    Title := 'Ο έλεγχος δεν ολοκληρώθηκε.';
    Text := CheckReason;
  end;
end;

{ Το current.json γράφεται από τον Client. Διαβάζουμε μόνο το αυστηρό X.Y.Z του current. }
function ReadClientCurrentVersion(Home: String; var Version: String): Boolean;
var Raw: AnsiString; S: String; P: Integer;
begin
 Result := True; Version := '';
 if (Home = '') or not FileExists(Home + '\current.json') then exit;
 Result := False;
 if not LoadStringFromFile(Home + '\current.json',Raw) then exit;
 if Length(Raw) > 65536 then exit;
 S := String(Raw); P := Pos('"current"',S); if P = 0 then exit;
 S := Trim(Copy(S,P+9,Length(S)));
 if (Length(S) = 0) then exit;
 if S[1] <> ':' then exit;
 Delete(S,1,1); S := Trim(S);
 if Length(S) = 0 then exit;
 if S[1] <> '"' then exit;
 Delete(S,1,1); P := Pos('"',S); if P = 0 then exit;
 Version := Copy(S,1,P-1); Result := ValidSetupVersion(Version);
end;
function ClientSetupVersionError: String;
var Version, Active, Home: String;
begin
 Version := ''; Home := InstalledHome;
 RegQueryStringValue(HKCU,ClientAppKey,'DisplayVersion',Version);
 RegQueryStringValue(HKCU,ClientAppKey,'Inno Setup: App Path',Home);
 Result := SetupVersionError(Version,'{#AppVersion}'); if Result <> '' then exit;
 if not ReadClientCurrentVersion(Home,Active) then begin
  Result := 'Δεν διαβάζεται η τρέχουσα έκδοση του Client. Η εγκατάσταση δεν θα συνεχιστεί.'; exit;
 end;
 Result := SetupVersionError(Active,'{#AppVersion}'); if Result <> '' then exit;
 if CompareText(Home,WizardDirValue) <> 0 then begin
  if not ReadClientCurrentVersion(WizardDirValue,Active) then begin
   Result := 'Δεν διαβάζεται η τρέχουσα έκδοση του Client. Η εγκατάσταση δεν θα συνεχιστεί.'; exit;
  end;
  Result := SetupVersionError(Active,'{#AppVersion}');
 end;
end;

procedure ClientTasksChanged(Sender: TObject);
var Tasks: String;
begin
 if Filling then exit;
 if PrivateTask.Checked then Tasks := 'privatenet' else Tasks := '!privatenet';
 if DefenderTask.Checked then Tasks := Tasks + ',defender' else Tasks := Tasks + ',!defender';
 WizardSelectTasks(Tasks);
end;

procedure InitializeWizard;
var N, Value: TNewStaticText;
begin
  InitializeInstallerStyle;
  NewIdentity := not FileExists(DataDir + '\client.json');
  InstalledHome := '';
  RegQueryStringValue(HKCU,ClientAppKey,'Inno Setup: App Path',InstalledHome);
  InstalledVersion := '';
  RegQueryStringValue(HKCU,ClientAppKey,'DisplayVersion',InstalledVersion);
  Existing := (InstalledHome <> '') and FileExists(InstalledHome + '\unins000.exe');
  ActionPage := CreateCustomPage(wpWelcome,'Βήμα 1: Επιλογή ενέργειας','Τι θέλετε να κάνετε με τον School Intercom Client;');
  if Existing then begin
   N := WizardText(ActionPage.Surface,0,0,ActionPage.SurfaceWidth,'Εγκατεστημένη έκδοση: ',False);
   N.WordWrap := False; N.AutoSize := True;
   Value := WizardText(ActionPage.Surface,N.Width,0,ScaleX(100),InstalledVersion,False);
   Value.Font.Style := [fsBold]; Value.AdjustHeight;
   UpdateRadio := TNewRadioButton.Create(ActionPage); UpdateRadio.Parent := ActionPage.Surface;
   UpdateRadio.SetBounds(0,WizardAfter(N,12),ActionPage.SurfaceWidth,ScaleY(17));
   UpdateRadio.Caption := 'Ενημέρωση / επανεγκατάσταση'; UpdateRadio.Checked := True;
   UpdateRadio.Font.Style := [fsBold];
   if NewIdentity then
    N := WizardExplanation(UpdateRadio,'Δεν βρέθηκαν αποθηκευμένες ρυθμίσεις. Θα ζητηθούν τα στοιχεία σύνδεσης με τον Manager.')
   else
    N := WizardExplanation(UpdateRadio,'Η ταυτότητα, ο Manager, η αίθουσα και το όνομα του υπολογιστή διατηρούνται.');
   RemoveRadio := TNewRadioButton.Create(ActionPage); RemoveRadio.Parent := ActionPage.Surface;
   RemoveRadio.SetBounds(0,WizardAfter(N,12),ActionPage.SurfaceWidth,ScaleY(17));
   RemoveRadio.Caption := 'Απεγκατάσταση'; RemoveRadio.Font.Style := [fsBold];
   N := WizardExplanation(RemoveRadio,'Αφαιρείται το πρόγραμμα. Μπορείτε να διατηρήσετε τα δεδομένα για μελλοντική εγκατάσταση.');
  end else begin
   InstallRadio := TNewRadioButton.Create(ActionPage); InstallRadio.Parent := ActionPage.Surface;
   InstallRadio.SetBounds(0,ScaleY(8),ActionPage.SurfaceWidth,ScaleY(17));
   InstallRadio.Caption := 'Εγκατάσταση'; InstallRadio.Checked := True; InstallRadio.Font.Style := [fsBold];
   if NewIdentity then
    WizardInstallSummary(ActionPage.Surface,InstallRadio.Left + ScaleX(17),WizardAfter(InstallRadio,2),
     InstallRadio.Width - ScaleX(17),'School Intercom Client {#AppVersion}','',True)
   else
    N := WizardExplanation(InstallRadio,'Βρέθηκαν αποθηκευμένες ρυθμίσεις Client. Θα χρησιμοποιηθούν στην εγκατάσταση.');
  end;
  RemovePage := CreateCustomPage(ActionPage.ID,'Βήμα 2: Απεγκατάσταση','Αφαίρεση του School Intercom Client από αυτόν τον υπολογιστή.');
  N := WizardText(RemovePage.Surface,0,0,RemovePage.SurfaceWidth,'Θα αφαιρεθούν το πρόγραμμα και η αυτόματη εκκίνηση με τα Windows.',False);
  PurgeBox := TNewCheckBox.Create(RemovePage); PurgeBox.Parent := RemovePage.Surface;
  PurgeBox.SetBounds(0,WizardAfter(N,12),RemovePage.SurfaceWidth,ScaleY(17));
  PurgeBox.Caption := 'Διαγραφή και των δεδομένων του Client'; PurgeBox.Checked := False; PurgeBox.Font.Style := [fsBold];
  N := WizardExplanation(PurgeBox,'Χωρίς αυτή την επιλογή, η ταυτότητα και οι ρυθμίσεις διατηρούνται. Αν διαγραφούν, η νέα εγκατάσταση θα χρειαστεί ξανά σύνδεση με τον Manager.');
  ManagerPage := CreateInputQueryPage(RemovePage.ID, 'Βήμα 2: Εντοπισμός Manager',
    'Πού βρίσκεται ο Manager του σχολείου;', '');
  ManagerPage.Add('Διεύθυνση IP του Manager', False);
  SetHint(ManagerPage.Edits[0], 'Προαιρετικό: κενό για αυτόματο εντοπισμό στο εσωτερικό δίκτυο');
  ManagerPage.Values[0] := ExpandConstant('{param:MANAGERHOST|}');
  AddStatus(0, ManagerPage);

  CreateCodePage;
  Filling := True;
  CodeBoxes[0].Text := ExpandConstant('{param:CODE|}');
  Filling := False;
  CodeChange(CodeBoxes[0]);

  InfoPage := CreateInputQueryPage(CodePage.ID, 'Βήμα 4: Στοιχεία υπολογιστή',
    'Πού βρίσκεται αυτός ο υπολογιστής;',
    'Ο Manager μπορεί να τα αλλάξει αργότερα.');
  InfoPage.Add('Αίθουσα', False);
  InfoPage.Add('Όνομα υπολογιστή', False);
  MarkRequired(0);
  MarkRequired(1);
  SetHint(InfoPage.Edits[0], 'π.χ. C2627-Γ1');
  SetHint(InfoPage.Edits[1], 'π.χ. Board1');
  InfoPage.Values[0] := ExpandConstant('{param:ROOM|}');
  InfoPage.Values[1] := ExpandConstant('{param:PC|}');
  AddStatus(2, InfoPage);

  { Native Tasks κρατά την αποθήκευση/σιωπηλές επιλογές. Τα ορατά controls
    χρησιμοποιούν το ίδιο μοτίβο επιλογής + εσοχής με τον Manager. }
  WizardForm.TasksList.Visible := False;
  PrivateTask := TNewCheckBox.Create(WizardForm); PrivateTask.Parent := WizardForm.SelectTasksPage;
  PrivateTask.SetBounds(0,ScaleY(8),WizardForm.SelectTasksPage.ClientWidth,ScaleY(17));
  PrivateTask.Caption := 'Ορισμός του δικτύου του σχολείου ως ιδιωτικού'; PrivateTask.Font.Style := [fsBold];
  N := WizardExplanation(PrivateTask,'Σε δημόσιο δίκτυο οι αίθουσες δεν συνδέονται.');
  DefenderTask := TNewCheckBox.Create(WizardForm); DefenderTask.Parent := WizardForm.SelectTasksPage;
  DefenderTask.SetBounds(0,WizardAfter(N,12),PrivateTask.Width,ScaleY(17));
  DefenderTask.Caption := 'Εξαίρεση του φακέλου στο Windows Defender'; DefenderTask.Font.Style := [fsBold];
  N := WizardExplanation(DefenderTask,'Ζητά κωδικό διαχειριστή, μία φορά.');
  TasksNotice := WizardText(WizardForm.SelectTasksPage,ScaleX(24),WizardAfter(N,12),PrivateTask.Width-ScaleX(24),
   'Αν δεν δοθεί κωδικός διαχειριστή, η εγκατάσταση ολοκληρώνεται κανονικά.',True);
  ExtractTemporaryFile('manager-status-info.bmp');
  TasksNoticeIcon := TBitmapImage.Create(WizardForm); TasksNoticeIcon.Parent := WizardForm.SelectTasksPage;
  TasksNoticeIcon.SetBounds(0,TasksNotice.Top + ScaleY(2),ScaleX(16),ScaleY(16)); TasksNoticeIcon.Stretch := True;
  TasksNoticeIcon.Bitmap.LoadFromFile(ExpandConstant('{tmp}\manager-status-info.bmp'));
  PlaceWizardNotice(TasksNotice,TasksNoticeIcon);
  PrivateTask.OnClick := @ClientTasksChanged; DefenderTask.OnClick := @ClientTasksChanged;
end;

function NeedsDetails: Boolean;
begin
  Result := NewIdentity and not HasSwitch('NOENROLL');
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  { Επανεγκατάσταση (ή /NOENROLL): η ταυτότητα και τα στοιχεία μένουν· καμία ερώτηση. }
  Result := ((PageID = RemovePage.ID) and not Removing) or
    (((PageID = ManagerPage.ID) or (PageID = CodePage.ID) or (PageID = InfoPage.ID)) and (Removing or not NeedsDetails)) or
    ((PageID = wpSelectTasks) and Removing);
end;

procedure CurPageChanged(CurPageID: Integer);
begin
 UpdateInstallerNavigation;
  if CurPageID = ActionPage.ID then WizardForm.NextButton.Caption := 'Επόμενο >';
  if CurPageID = RemovePage.ID then WizardForm.NextButton.Caption := 'Απεγκατάσταση';
  if CurPageID = wpSelectTasks then
  begin
    if NeedsDetails then WizardForm.PageNameLabel.Caption := 'Βήμα 5: Επιπλέον ενέργειες'
    else WizardForm.PageNameLabel.Caption := 'Βήμα 2: Επιπλέον ενέργειες';
    WizardForm.PageDescriptionLabel.Caption := 'Τι θα γίνει επιπλέον κατά την εγκατάσταση;';
    WizardForm.NextButton.Caption := 'Εγκατάσταση';
    WizardForm.SelectTasksLabel.Caption := '';
    WizardForm.TasksList.Visible := False;
    PlaceWizardNotice(TasksNotice,TasksNoticeIcon);
    TasksNoticeIcon.BringToFront;
    if HasSwitch('NOPRIVATENET') then WizardSelectTasks('!privatenet');
    Filling := True;
    PrivateTask.Checked := WizardIsTaskSelected('privatenet');
    DefenderTask.Checked := WizardIsTaskSelected('defender');
    Filling := False;
  end;
  if CurPageID = CodePage.ID then
  begin
    ShowFound;
    WizardForm.ActiveControl := CodeBoxes[0];
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Title, Text, Args: String;
  Code: Integer;
begin
  Result := True;
#ifdef TestBuild
  { Μόνο το UI fixture: εμφανίζει τις πραγματικές σελίδες χωρίς αναζήτηση/εγγραφή. }
  if (ExpandConstant('{param:UIPREVIEW|}') = '1') and
    ((CurPageID = ManagerPage.ID) or (CurPageID = CodePage.ID)) then exit;
#endif
  if CurPageID = ActionPage.ID then begin
    Removing := False;
    if Existing then Removing := RemoveRadio.Checked;
    if not Removing and not WizardSilent then begin
      Text := ClientSetupVersionError;
      if Text <> '' then begin MsgBox(Text,mbError,MB_OK); Result := False; exit; end;
    end;
  end;
  if CurPageID = RemovePage.ID then begin
    Args := '/SILENT /SUPPRESSMSGBOXES /NORESTART /DATADIR="' + DataDir + '"';
    if PurgeBox.Checked then Args := Args + ' /PURGE';
    if Exec(InstalledHome + '\unins000.exe',Args,'',SW_SHOW,ewWaitUntilTerminated,Code) and (Code = 0) then
      WizardForm.Close
    else MsgBox('Η απεγκατάσταση δεν ολοκληρώθηκε.',mbError,MB_OK);
    Result := False; exit;
  end;
  { Στο αθόρυβο δεν ελέγχουμε εδώ: αλλιώς το Inno Setup ανοίγει τον οδηγό για να τα συμπληρώσει
    ο χρήστης. Ο έλεγχος γίνεται στο PrepareToInstall, που σταματά με σφάλμα (κωδικός 7). }
  if WizardSilent or not NeedsDetails then
    exit;
  if CurPageID = ManagerPage.ID then
  begin
    ShowStatus(0, 'busy', '', 'Αναζήτηση Manager' + #$2026);
    WizardForm.NextButton.Enabled := False;
    try
      Result := CheckManager(Title, Text);
    finally
      WizardForm.NextButton.Enabled := True;
    end;
    if Result then
      ShowStatus(0, '', '', '')
    else
      ShowStatus(0, 'error', Title, Text);
  end
  else if CurPageID = CodePage.ID then
  begin
    if Length(InstallCode) <> 14 then
    begin
      SetCodeError(True);
      ShowStatus(1, 'error', 'Συμπληρώστε τον κωδικό εγκατάστασης.',
        '12 χαρακτήρες, όπως φαίνεται στον Manager: Ασφάλεια ' + #$2192 + ' Πιστοποιητικά.');
      Result := False;
      exit;
    end;
    ShowStatus(1, 'busy', '', 'Έλεγχος κωδικού' + #$2026);
    WizardForm.NextButton.Enabled := False;
    try
      Result := CheckCode(Title, Text);
    finally
      WizardForm.NextButton.Enabled := True;
    end;
    SetCodeError(not Result);
    if Result then
    begin
      ShowStatus(1, '', '', '');
      ShowStatus(2, 'ok', 'Ο κωδικός έγινε δεκτός.',
        'Manager: ' + FoundHost + '. Ο υπολογιστής θα εγκριθεί αυτόματα.');
    end
    else
      ShowStatus(1, 'error', Title, Text);
  end
  else if (CurPageID = InfoPage.ID) and ((Room = '') or (ComputerName = '')) then
  begin
    ShowStatus(2, 'error', 'Συμπληρώστε αίθουσα και όνομα υπολογιστή.',
      'Ο Manager μπορεί να τα αλλάξει αργότερα.');
    Result := False;
  end;
end;

function RunCli(const Args: String; Show: Integer; var Code: Integer): Boolean;
var
  Cli: String;
begin
  Cli := ExpandConstant('{app}\sch-intercom-client.cmd');
  Result := FileExists(Cli) and
    Exec(ExpandConstant('{cmd}'), '/C ""' + Cli + '" --data-dir "' + DataDir + '" ' + Args + '"', '', Show, ewWaitUntilTerminated, Code);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
  Title, Text: String;
begin
  Result := ClientSetupVersionError;
  if Result <> '' then exit;
  if NeedsDetails and ((Room = '') or (ComputerName = '')) then
  begin
    Result := 'Συμπληρώστε αίθουσα και όνομα υπολογιστή (/ROOM= και /PC=).';
    exit;
  end;
  if NeedsDetails and WizardSilent then
  begin
    { Αθόρυβη εγκατάσταση: οι ίδιοι έλεγχοι με τα βήματα 1 και 2, πριν από την αντιγραφή. }
    if Length(InstallCode) <> 14 then
    begin
      Result := 'Δώστε τον κωδικό εγκατάστασης (/CODE=XXXX-XXXX-XXXX).';
      exit;
    end;
    if not CheckManager(Title, Text) or not CheckCode(Title, Text) then
    begin
      Result := Title + ' ' + Text;
      exit;
    end;
  end;
  { Παλιά εγκατάσταση σε λειτουργία: διακοπή πριν από την αντιγραφή αρχείων. }
  RunCli('--stop', SW_HIDE, Code);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Args: String;
  Code: Integer;
begin
  if CurStep <> ssPostInstall then
    exit;
  Args := HomeArgs + ' --install-finish {#AppVersion} --run-name "' + RunName('') + '"';
  { Μόνο για τις αυτόματες δοκιμές: έτοιμο πιστοποιητικό Manager (με /NOENROLL). }
  if ExpandConstant('{param:MANAGERCERT|}') <> '' then
    Args := Args + ' --manager-cert "' + ExpandConstant('{param:MANAGERCERT|}') + '"';
  if NewIdentity or (ExpandConstant('{param:MANAGERHOST|}') <> '') then
    Args := Args + ' --director-host "' + ManagerHost + '"';
  if not Exec(Python(False), Args, ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
    SuppressibleMsgBox('Η ρύθμιση του Client απέτυχε (κωδικός ' + IntToStr(Code) + '). Δείτε το log της εγκατάστασης.',
      mbError, MB_OK, IDOK);

  if not HasSwitch('NOPRIVATENET') and (WizardSilent or WizardIsTaskSelected('privatenet')) then
  begin
    if not Exec('powershell.exe',
        '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' +
        ExpandConstant('{app}\versions\{#AppVersion}\app\shared\windows-network.ps1') + '" -Action Query -PublicExitCode',
        '', SW_HIDE, ewWaitUntilTerminated, Code) then Code := 1;
    if Code = 2 then begin
      if not ShellExec('runas', 'powershell.exe',
        '-NoProfile -NonInteractive -EncodedCommand ' + '{#NetPrivate}',
        '', SW_HIDE, ewWaitUntilTerminated, Code) then Code := 1;
    end;
    if Code <> 0 then
    begin
      Log('Το δίκτυο δεν ορίστηκε ως ιδιωτικό.');
      WizardForm.FinishedLabel.Caption := WizardForm.FinishedLabel.Caption + #13#10 +
        'Το δίκτυο δεν ορίστηκε ως ιδιωτικό. Η εγκατάσταση του Client ολοκληρώθηκε.';
    end;
  end;

  if WizardIsTaskSelected('defender') or HasSwitch('DEFENDER') then
  begin
    if not ShellExec('runas', 'powershell.exe',
        '-NoProfile -ExecutionPolicy Bypass -Command "Add-MpPreference -ExclusionPath ''' + ExpandConstant('{app}') + '''"',
        '', SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
      SuppressibleMsgBox('Η εξαίρεση στο Windows Defender δεν ορίστηκε (χρειάζεται διαχειριστής). Η εγκατάσταση συνεχίζει.',
        mbInformation, MB_OK, IDOK)
    else
      Log('Defender: εξαίρεση για ' + ExpandConstant('{app}'));
  end;

  if NeedsDetails then
  begin
    { Δ: εγγραφή με τον κωδικό που ελέγχθηκε· ο Manager εγκρίνει αμέσως. }
    Exec(Python(False), HomeArgs + ' --install-code "' + InstallCode + '" --room "' + Room +
      '" --computer-name "' + ComputerName + '"', ExpandConstant('{app}'), SW_HIDE,
      ewWaitUntilTerminated, Code);
    Log('Εγγραφή με κωδικό εγκατάστασης: ' + IntToStr(Code));
    if Code <> 0 then
      SuppressibleMsgBox('Η εγγραφή στον Manager δεν ολοκληρώθηκε (κωδικός ' + IntToStr(Code) +
        '). Ο Client θα ζητήσει ξανά τον κωδικό στο παράθυρό του.', mbError, MB_OK, IDOK);
  end
  else if not NewIdentity and (Room <> '') and (ComputerName <> '') then
    { 5C2: επανεγκατάσταση με /ROOM= και /PC=· αίτημα αλλαγής στον Manager (χωρίς κωδικό). }
    Exec(Python(False), HomeArgs + ' --request-change --room "' + Room + '" --computer-name "' + ComputerName + '"',
      ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Code);

  if not HasSwitch('NOSTART') then
    Exec(Python(True), '-m client.supervisor --home "' + ExpandConstant('{app}') + '"',
      ExpandConstant('{app}'), SW_HIDE, ewNoWait, Code);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Code: Integer;
  Purge: Boolean;
begin
  if CurUninstallStep <> usUninstall then
    exit;
  Purge := HasSwitch('PURGE');
  if not Purge and not UninstallSilent then
    Purge := MsgBox('Πλήρης αφαίρεση;' + #13#10#13#10 +
      'Ναι: διαγράφονται και η ταυτότητα και τα κλειδιά αυτού του υπολογιστή. Μετά από νέα εγκατάσταση θα χρειαστεί νέα έγκριση στον Manager.' + #13#10 +
      'Όχι (συνιστάται): η ταυτότητα μένει για μελλοντική επανεγκατάσταση.',
      mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
  if Purge then
    RunCli('--purge --yes', SW_HIDE, Code)
  else
    RunCli('--stop', SW_HIDE, Code);
end;
