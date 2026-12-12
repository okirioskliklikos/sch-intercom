; Εγκεκριμένα mockups: docs/mockups/manager-installer/ (PR #120).
#ifndef AppVersion
 #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
 #error "Απαιτείται SourceDir"
#endif
#if !FileExists(SourcePath + "Greek.isl")
 #error "Λείπει το installer/Greek.isl"
#endif
#ifdef TestBuild
 #define ManagerLinkName "School Intercom Manager Test"
#else
 #define ManagerLinkName "School Intercom Manager"
#endif
#if !FileExists("generated\network-commands.isi")
 #error "Missing generated/network-commands.isi: run build-release"
#endif
#include "generated\network-commands.isi"

[Setup]
#ifndef ManagerAppId
 #define ManagerAppId "A7318339-CB37-40AF-B710-D87D40B3500A"
#endif
AppId={{{#ManagerAppId}}
AppName=School Intercom Manager
AppVersion={#AppVersion}
AppVerName=School Intercom Manager {#AppVersion}
AppPublisher=School Intercom
DefaultDirName={localappdata}\sch-intercom-manager
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern
DisableWelcomePage=yes
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
CloseApplications=no
RestartApplications=no
SetupLogging=yes
#ifdef TestBuild
Compression=none
SolidCompression=no
#else
Compression=lzma2
SolidCompression=yes
#endif
OutputBaseFilename=sch-intercom-manager-{#AppVersion}
SetupIconFile={#SourceDir}\app.ico
UninstallDisplayIcon={app}\app.ico
#if FileExists(AddBackslash(SourceDir) + "manager-wizard.bmp")
WizardImageFile={#SourceDir}\manager-wizard.bmp
WizardSmallImageFile={#SourceDir}\manager-box.bmp
#endif
[Languages]
Name: "el"; MessagesFile: "Greek.isl"
[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{userprograms}\{#ManagerLinkName}"; Filename: "{app}\python\pythonw.exe"; Parameters: "{code:LaunchArgs}"; WorkingDir: "{app}\app"; IconFilename: "{app}\app.ico"; AppUserModelID: "SchoolIntercom.Manager"
Name: "{userdesktop}\{#ManagerLinkName}"; Filename: "{app}\python\pythonw.exe"; Parameters: "{code:LaunchArgs}"; WorkingDir: "{app}\app"; IconFilename: "{app}\app.ico"; Check: DesktopSelected; AppUserModelID: "SchoolIntercom.Manager"
[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "{code:RunName}"; ValueData: """{app}\python\pythonw.exe"" {code:TrayArgs}"; Flags: uninsdeletevalue; Check: AutoSelected
[Code]
const
 AppKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{{#ManagerAppId}}_is1';
 EM_SETSEL = $00B1;
var
 ActionPage, OptionsPage, RemovePage: TWizardPage;
 UpdateRadio, RemoveRadio: TNewRadioButton;
 DesktopBox, AutoBox, PrivateBox, PurgeBox: TNewCheckBox;
 Description, PrivateHint, OptionsStatus, RemoveStatus, FinishStatus, CodeTitle, CodeHint: TNewStaticText;
 CodePanel, CodeInner: TPanel;
 CodeEdit: TNewEdit;
 RemoveDetail, FinishDetail, UninstallDetail: TNewStaticText;
 RemoveMark: TBitmapImage;
 FinishLines: array[0..2] of TNewStaticText;
 FinishMarks: array[0..2] of TBitmapImage;
 Existing, Removing, NetworkOK, PrivateOK, CodeOK: Boolean;
 InstalledVersion, InstallCodeText: String;
 NetworkExitCode: Integer;
 UninstallChoice: Boolean;
 UninstallDialog: TSetupForm;
 UninstallDelete: TNewCheckBox;
 UninstallNotice: TNewStaticText;
 UninstallAccept: TNewButton;

function CreateRoundRectRgn(X1,Y1,X2,Y2,X3,Y3: Integer): Integer;
 external 'CreateRoundRectRgn@gdi32.dll stdcall';
function SetWindowRgn(Wnd: HWND; Rgn: Integer; Redraw: Boolean): Integer;
 external 'SetWindowRgn@user32.dll stdcall';
function GetWindowLong(Wnd: HWND; Index: Integer): Longint;
 external 'GetWindowLongW@user32.dll stdcall';
function SetWindowLong(Wnd: HWND; Index: Integer; Value: Longint): Longint;
 external 'SetWindowLongW@user32.dll stdcall';

#include "wizard-style.isi"
#include "version-check.isi"
#include "generated\network-source.isi"

function HasSwitch(const Name: String): Boolean;
var I: Integer;
begin
 Result := False;
 for I := 1 to ParamCount do
  if CompareText(ParamStr(I), '/' + Name) = 0 then Result := True;
end;
function DataDir: String;
begin
 Result := ExpandConstant('{param:DATADIR|}');
 if Result = '' then RegQueryStringValue(HKCU,AppKey,'ManagerDataDir',Result);
 if Result = '' then Result := ExpandConstant('{userprofile}\.school-intercom');
end;
function RunName(Param: String): String;
begin Result := ExpandConstant('{param:RUNNAME|SchoolIntercomManager}'); end;
function LaunchArgs(Param: String): String;
begin Result := '-m director.launcher --data-dir "' + DataDir + '"'; end;
function TrayArgs(Param: String): String;
begin Result := LaunchArgs('') + ' --tray'; end;
function DesktopSelected: Boolean;
begin Result := DesktopBox.Checked; end;
function AutoSelected: Boolean;
begin Result := AutoBox.Checked; end;
function Cli(const Action: String; var ExitCode: Integer): Boolean;
begin
 Result := Exec(ExpandConstant('{app}\python\python.exe'),
  '-m director.installed --data-dir "' + DataDir + '" ' + Action,
  ExpandConstant('{app}\app'), SW_HIDE, ewWaitUntilTerminated, ExitCode);
end;
function Note(Parent: TWinControl; Y: Integer; Text: String; Bold: Boolean): TNewStaticText;
begin
 Result := TNewStaticText.Create(WizardForm); Result.Parent := Parent;
 Result.Left := ScaleX(0); Result.Top := ScaleY(Y); Result.Width := Parent.ClientWidth;
 Result.Height := ScaleY(40); Result.AutoSize := False; Result.WordWrap := True;
 Result.Caption := Text;
 if Bold then Result.Font.Style := [fsBold];
end;
function StatusImage(Parent: TWinControl; X,Y: Integer; const Kind: String): TBitmapImage;
var Name: String;
begin
 Name := 'manager-status-' + Kind + '.bmp'; ExtractTemporaryFile(Name);
 Result := TBitmapImage.Create(WizardForm); Result.Parent := Parent;
 Result.SetBounds(ScaleX(X),ScaleY(Y),ScaleX(16),ScaleY(16)); Result.Stretch := True;
 Result.Bitmap.LoadFromFile(ExpandConstant('{tmp}\') + Name);
end;
procedure SelectCode(Sender: TObject);
begin CodeEdit.SelectAll; end;
procedure LayoutButtons(Width: Integer);
begin
 WizardForm.NextButton.Width := ScaleX(Width);
 WizardForm.NextButton.Left := WizardForm.CancelButton.Left - ScaleX(16) - WizardForm.NextButton.Width;
 WizardForm.BackButton.Left := WizardForm.NextButton.Left - ScaleX(10) - WizardForm.BackButton.Width;
end;
procedure RemovalChanged(Sender: TObject);
begin
 if PurgeBox.Checked then begin
  RemoveStatus.Font.Color := $1C2BC4;
  RemoveStatus.Caption := 'Τα δεδομένα θα διαγραφούν οριστικά.';
  RemoveDetail.Caption := 'Χωρίς backup δεν επανέρχονται και οι Clients δεν θα συνδέονται σε νέο Manager. Για backup: Ακύρωση, και στον Manager Ρυθμίσεις → Συντήρηση → Δημιουργία backup.';
  WizardForm.NextButton.Caption := 'Απεγκατάσταση και διαγραφή';
  LayoutButtons(185);
  ExtractTemporaryFile('manager-status-bad.bmp');
  RemoveMark.Bitmap.LoadFromFile(ExpandConstant('{tmp}\manager-status-bad.bmp'));
 end else begin
  RemoveStatus.Font.Color := $107C10;
  RemoveStatus.Caption := 'Τα δεδομένα του Manager διατηρούνται.';
  RemoveDetail.Caption := 'Μια νέα εγκατάσταση θα συνεχίσει με αυτά.';
  WizardForm.NextButton.Caption := 'Απεγκατάσταση';
  LayoutButtons(108);
  ExtractTemporaryFile('manager-status-ok.bmp');
  RemoveMark.Bitmap.LoadFromFile(ExpandConstant('{tmp}\manager-status-ok.bmp'));
 end;
end;
{ Το περιεχόμενο προέρχεται αποκλειστικά από το include του build.
  Μόνο η διαδρομή εφαρμογής προστίθεται ως quoted δεδομένο για τον έλεγχο Block. }
function EncodeNetworkCommand(Value: String): String;
var I, J, N, Acc, Bits: Integer; Alphabet: String;
begin
 Alphabet := 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';
 Result := ''; Acc := 0; Bits := 0;
 for I := 1 to Length(Value) do begin
  for J := 0 to 1 do begin
   if J = 0 then N := Ord(Value[I]) and 255 else N := Ord(Value[I]) shr 8;
   Acc := (Acc shl 8) or N; Bits := Bits + 8;
   while Bits >= 6 do begin
    Bits := Bits - 6;
    Result := Result + Alphabet[((Acc shr Bits) and 63) + 1];
   end;
   Acc := Acc and ((1 shl Bits) - 1);
  end;
 end;
 if Bits > 0 then Result := Result + Alphabet[(Acc shl (6 - Bits)) + 1];
 while Length(Result) mod 4 <> 0 do Result := Result + '=';
end;
function ManagerNetworkArgsForPath(SkipPrivate: Boolean; AppPath: String): String;
var Script: String;
begin
 StringChangeEx(AppPath, '''', '''''', True);
 Script := ManagerInstallCommandText(SkipPrivate) + ' -ProgramRoot ''' + AppPath + '''';
 Result := '-NoProfile -NonInteractive -EncodedCommand ' + EncodeNetworkCommand(Script);
 if Length(Result) + Length(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe')) + 4 >= 32767 then
  RaiseException('Η εντολή δικτύου υπερβαίνει το όριο Windows.');
end;

function ManagerNetworkArgs(SkipPrivate: Boolean): String;
begin
 Result := ManagerNetworkArgsForPath(SkipPrivate,ExpandConstant('{app}'));
end;
#ifdef TestBuild
function InitializeSetup: Boolean;
var Path, Args: String;
begin
 Result := True;
 Path := ExpandConstant('{param:NETWORKENCODINGTEST|}');
 if Path <> '' then begin
  Args := ManagerNetworkArgsForPath(True,ExpandConstant('{param:ENCODINGROOT|C:\synthetic}'));
  if not SaveStringToFile(Path,AnsiString(Args),False) then RaiseException('Δεν γράφτηκε το αποτέλεσμα ελέγχου κωδικοποίησης.');
  if not SaveStringToFile(Path + '.versions',AnsiString(IntToStr(CompareVersion('1.10.0','1.9.9')) + ',' + IntToStr(CompareVersion('2.0.0','1.99.99')) + ',' + IntToStr(CompareVersion('1.0.9','1.0.10')) + ',' + IntToStr(CompareVersion('1.0.0','1.0.0'))),False) then RaiseException('Version test output failed');
  Result := False;
 end;
end;
#endif

procedure InitializeWizard;
var N, Value: TNewStaticText; Saved: Cardinal; InstalledHome: String; I: Integer; Mark: TBitmapImage;
begin
 InitializeInstallerStyle;
 InstalledHome := '';
 RegQueryStringValue(HKCU,AppKey,'Inno Setup: App Path',InstalledHome);
 Existing := (InstalledHome <> '') and FileExists(InstalledHome + '\unins000.exe');
 InstalledVersion := '';
 RegQueryStringValue(HKCU, AppKey, 'DisplayVersion', InstalledVersion);
 Existing := Existing or (InstalledVersion <> '');
 ActionPage := CreateCustomPage(wpWelcome, 'Βήμα 1: Εγκατάσταση',
   'Ο School Intercom Manager θα εγκατασταθεί σε αυτόν τον υπολογιστή.');
 if Existing then begin
  ActionPage.Description := 'Βρέθηκε εγκατεστημένος Manager σε αυτόν τον υπολογιστή.';
  N := WizardText(ActionPage.Surface,0,0,ActionPage.SurfaceWidth,'Εγκατεστημένη έκδοση: ',False);
  N.WordWrap := False; N.AutoSize := True;
  Value := WizardText(ActionPage.Surface,N.Width,0,ScaleX(100),InstalledVersion,False);
  Value.Font.Style := [fsBold]; Value.AdjustHeight;
  UpdateRadio := TNewRadioButton.Create(WizardForm); UpdateRadio.Parent := ActionPage.Surface;
  UpdateRadio.SetBounds(0,WizardAfter(N,12),ActionPage.SurfaceWidth,ScaleY(17));
  if CompareVersion(InstalledVersion,'{#AppVersion}') = 0 then UpdateRadio.Caption := 'Επανεγκατάσταση {#AppVersion}'
  else UpdateRadio.Caption := 'Ενημέρωση σε {#AppVersion}';
  UpdateRadio.Checked := True; UpdateRadio.Font.Style := [fsBold];
  N := WizardExplanation(UpdateRadio,'Η ταυτότητα, οι αίθουσες, οι υπολογιστές, τα σενάρια και οι ρυθμίσεις διατηρούνται.');
  RemoveRadio := TNewRadioButton.Create(WizardForm); RemoveRadio.Parent := ActionPage.Surface;
  RemoveRadio.SetBounds(0,WizardAfter(N,12),ActionPage.SurfaceWidth,ScaleY(17));
  RemoveRadio.Caption := 'Απεγκατάσταση'; RemoveRadio.Font.Style := [fsBold];
  N := WizardExplanation(RemoveRadio,'Αφαιρείται το πρόγραμμα. Τα δεδομένα του Manager διατηρούνται.');
 end else begin
  N := WizardText(ActionPage.Surface,0,0,ActionPage.SurfaceWidth,'Θα εγκατασταθεί ο School Intercom Manager {#AppVersion} για τον λογαριασμό ' + GetUserNameString + '.',False);
  N := WizardText(ActionPage.Surface,0,WizardAfter(N,8),ActionPage.SurfaceWidth,'Στο τέλος δημιουργούνται η ταυτότητα του σχολείου και ο κωδικός εγκατάστασης για τους Clients.',False);
 end;
 OptionsPage := CreateCustomPage(ActionPage.ID,'Βήμα 2: Επιλογές','Τι θα γίνει επιπλέον κατά την εγκατάσταση;');
 DesktopBox := TNewCheckBox.Create(WizardForm); DesktopBox.Parent := OptionsPage.Surface;
 DesktopBox.SetBounds(0,ScaleY(8),OptionsPage.SurfaceWidth,ScaleY(17));
 DesktopBox.Caption := 'Συντόμευση στην επιφάνεια εργασίας'; DesktopBox.Checked := not HasSwitch('NODESKTOP'); DesktopBox.Font.Style := [fsBold];
 AutoBox := TNewCheckBox.Create(WizardForm); AutoBox.Parent := OptionsPage.Surface;
 AutoBox.SetBounds(0,WizardAfter(DesktopBox,12),OptionsPage.SurfaceWidth,ScaleY(17));
 AutoBox.Caption := 'Αυτόματη εκκίνηση με τα Windows'; AutoBox.Checked := not HasSwitch('NOAUTOSTART'); AutoBox.Font.Style := [fsBold];
 N := WizardExplanation(AutoBox,'Ο Manager ξεκινά στην περιοχή ειδοποιήσεων (systray), χωρίς παράθυρο.');
 PrivateBox := TNewCheckBox.Create(WizardForm); PrivateBox.Parent := OptionsPage.Surface;
 PrivateBox.SetBounds(0,WizardAfter(N,12),OptionsPage.SurfaceWidth,ScaleY(17));
 PrivateBox.Caption := 'Ορισμός του δικτύου του σχολείου ως ιδιωτικού';
 PrivateBox.Checked := not HasSwitch('NOPRIVATENET'); PrivateBox.Font.Style := [fsBold];
 PrivateHint := WizardExplanation(PrivateBox,'Σε δημόσιο δίκτυο οι αίθουσες δεν συνδέονται.');
 if Existing then begin
  if RegQueryDWordValue(HKCU,AppKey,'Desktop',Saved) then DesktopBox.Checked := Saved <> 0;
  if RegQueryDWordValue(HKCU,AppKey,'AutoStart',Saved) then AutoBox.Checked := Saved <> 0;
  if RegQueryDWordValue(HKCU,AppKey,'PrivateNet',Saved) then PrivateBox.Checked := Saved <> 0;
 end;
 if HasSwitch('NODESKTOP') then DesktopBox.Checked := False;
 if HasSwitch('NOAUTOSTART') then AutoBox.Checked := False;
 if HasSwitch('NOPRIVATENET') then PrivateBox.Checked := False;
 OptionsStatus := Note(OptionsPage.Surface,0,'Θα ζητηθεί κωδικός διαχειριστή μία φορά,' + #13#10 + 'για το Windows Firewall και τη ρύθμιση δικτύου.',False);
 OptionsStatus.Font.Color := $444444;
 OptionsStatus.Left := ScaleX(24); OptionsStatus.Width := OptionsPage.SurfaceWidth - ScaleX(24);
 OptionsStatus.Top := WizardAfter(PrivateHint,12); OptionsStatus.AdjustHeight;
 Mark := StatusImage(OptionsPage.Surface,0,0,'info'); Mark.Top := OptionsStatus.Top + ScaleY(2);
 RemovePage := CreateCustomPage(OptionsPage.ID,'Βήμα 2: Απεγκατάσταση','Αφαίρεση του School Intercom Manager από αυτόν τον υπολογιστή.');
 N := WizardText(RemovePage.Surface,0,0,RemovePage.SurfaceWidth,'Θα αφαιρεθούν το πρόγραμμα, οι συντομεύσεις, η αυτόματη εκκίνηση και οι κανόνες του Windows Firewall.',False);
 PurgeBox := TNewCheckBox.Create(WizardForm); PurgeBox.Parent := RemovePage.Surface;
 PurgeBox.SetBounds(0,WizardAfter(N,12),RemovePage.SurfaceWidth,ScaleY(17));
 PurgeBox.Caption := 'Διαγραφή και όλων των δεδομένων του Manager'; PurgeBox.Checked := False; PurgeBox.Font.Style := [fsBold];
 PurgeBox.OnClick := @RemovalChanged;
 N := WizardExplanation(PurgeBox,'Ταυτότητα, αίθουσες, υπολογιστές, σενάρια, ήχοι, καταγραφές και ρυθμίσεις.');
 RemoveStatus := Note(RemovePage.Surface,160,'',False); RemoveStatus.Height := ScaleY(20);
 RemoveStatus.Left := ScaleX(24); RemoveStatus.Width := RemovePage.SurfaceWidth - ScaleX(24);
 RemoveDetail := Note(RemovePage.Surface,184,'',False); RemoveDetail.Height := ScaleY(76);
 RemoveDetail.Left := ScaleX(24); RemoveDetail.Width := RemoveStatus.Width; RemoveDetail.Font.Color := $555555;
 RemoveMark := StatusImage(RemovePage.Surface,0,162,'ok');
 WizardForm.FinishedHeadingLabel.Caption := 'Η εγκατάσταση του School Intercom Manager ολοκληρώθηκε';
 WizardForm.FinishedLabel.Visible := False;
 FinishStatus := Note(WizardForm.FinishedPage,74,'',False); FinishStatus.Left := WizardForm.FinishedHeadingLabel.Left;
 FinishStatus.Height := ScaleY(64);
 FinishStatus.Width := WizardForm.FinishedHeadingLabel.Width;
 FinishStatus.Visible := False;
 for I := 0 to 2 do begin
  FinishLines[I] := Note(WizardForm.FinishedPage,74 + I*28,'',False);
  FinishLines[I].Left := FinishStatus.Left + ScaleX(24); FinishLines[I].Width := FinishStatus.Width - ScaleX(24);
  FinishLines[I].Height := ScaleY(48); FinishLines[I].Font.Color := $107C10;
  FinishMarks[I] := StatusImage(WizardForm.FinishedPage,0,76 + I*28,'ok');
  FinishMarks[I].Left := FinishStatus.Left;
 end;
 FinishDetail := Note(WizardForm.FinishedPage,124,'',False);
 FinishDetail.Left := FinishStatus.Left + ScaleX(24); FinishDetail.Width := FinishStatus.Width - ScaleX(24);
 FinishDetail.Height := ScaleY(48); FinishDetail.Font.Color := $555555; FinishDetail.Visible := False;
 CodeTitle := Note(WizardForm.FinishedPage,176,'Κωδικός εγκατάστασης για τους Clients',True);
 CodeTitle.Left := FinishStatus.Left; CodeTitle.Width := FinishStatus.Width; CodeTitle.Alignment := taCenter;
 CodePanel := TPanel.Create(WizardForm); CodePanel.Parent := WizardForm.FinishedPage;
 CodePanel.SetBounds(CodeTitle.Left + (CodeTitle.Width-ScaleX(270)) div 2,ScaleY(204),ScaleX(270),ScaleY(44));
 CodePanel.BevelOuter := bvNone; CodePanel.ParentBackground := False; CodePanel.Color := $ECD8C9;
 SetWindowRgn(CodePanel.Handle, CreateRoundRectRgn(0,0,CodePanel.Width,CodePanel.Height,ScaleX(20),ScaleY(20)),True);
 CodeInner := TPanel.Create(WizardForm); CodeInner.Parent := CodePanel;
 CodeInner.SetBounds(ScaleX(2),ScaleY(2),CodePanel.Width-ScaleX(4),CodePanel.Height-ScaleY(4));
 CodeInner.BevelOuter := bvNone; CodeInner.ParentBackground := False; CodeInner.Color := $FCF7F3;
 SetWindowRgn(CodeInner.Handle,CreateRoundRectRgn(0,0,CodeInner.Width,CodeInner.Height,ScaleX(16),ScaleY(16)),True);
 CodeEdit := TNewEdit.Create(WizardForm); CodeEdit.Parent := CodeInner;
 CodeEdit.SetBounds(ScaleX(4),ScaleY(8),CodeInner.Width-ScaleX(8),ScaleY(27));
 SetWindowLong(CodeEdit.Handle,-16,GetWindowLong(CodeEdit.Handle,-16) or 1);
 CodeEdit.BorderStyle := bsNone; CodeEdit.ReadOnly := True; CodeEdit.Color := $FCF7F3;
 CodeEdit.Font.Name := 'Consolas'; CodeEdit.Font.Size := 16; CodeEdit.Font.Style := [fsBold];
 CodeEdit.Font.Color := $804A16; CodeEdit.OnClick := @SelectCode;
 CodeHint := Note(WizardForm.FinishedPage,256,'Τον βρίσκετε πάντα στον Manager: Ασφάλεια → Πιστοποιητικά.',False);
 CodeHint.Font.Color := $555555;
 CodeHint.Left := CodeTitle.Left; CodeHint.Width := CodeTitle.Width; CodeHint.Alignment := taCenter;
end;
function ShouldSkipPage(PageID: Integer): Boolean;
begin
 Result := ((PageID = OptionsPage.ID) and Removing) or ((PageID = RemovePage.ID) and not Removing);
end;
procedure LayoutManagerFinish;
var I,Y: Integer;
begin
 WizardForm.FinishedHeadingLabel.Font.Style := [];
 WizardForm.FinishedHeadingLabel.AdjustHeight;
 Y := WizardAfter(WizardForm.FinishedHeadingLabel,14);
 for I := 0 to 2 do if FinishLines[I].Visible then begin
  FinishLines[I].Top := Y; FinishLines[I].AdjustHeight;
  FinishMarks[I].Top := Y + ScaleY(2);
  Y := WizardAfter(FinishLines[I],8);
  if (I = 1) and FinishDetail.Visible then begin
   FinishDetail.Top := WizardAfter(FinishLines[I],2); FinishDetail.AdjustHeight;
   Y := WizardAfter(FinishDetail,8);
  end;
 end;
 CodeTitle.Top := Y + ScaleY(10); CodeTitle.AdjustHeight;
 CodePanel.Top := WizardAfter(CodeTitle,6);
 CodeHint.Top := WizardAfter(CodePanel,6); CodeHint.AdjustHeight;
end;
procedure CurPageChanged(CurPageID: Integer);
begin
 UpdateInstallerNavigation;
 if CurPageID = OptionsPage.ID then begin
  WizardForm.NextButton.Caption := 'Εγκατάσταση';
  LayoutButtons(108);
  ExtractTemporaryFile('manager-list.bmp');
  WizardForm.WizardSmallBitmapImage.Bitmap.LoadFromFile(ExpandConstant('{tmp}\manager-list.bmp'));
 end;
 if CurPageID = ActionPage.ID then begin
  LayoutButtons(75);
  ExtractTemporaryFile('manager-box.bmp');
  WizardForm.WizardSmallBitmapImage.Bitmap.LoadFromFile(ExpandConstant('{tmp}\manager-box.bmp'));
 end;
 if CurPageID = wpInstalling then begin
  ExtractTemporaryFile('manager-progress.bmp');
  WizardForm.WizardSmallBitmapImage.Bitmap.LoadFromFile(ExpandConstant('{tmp}\manager-progress.bmp'));
 end;
 if CurPageID = RemovePage.ID then begin
  ExtractTemporaryFile('manager-trash.bmp');
  WizardForm.WizardSmallBitmapImage.Bitmap.LoadFromFile(ExpandConstant('{tmp}\manager-trash.bmp'));
 end;
 if CurPageID = RemovePage.ID then RemovalChanged(nil);
 if CurPageID = wpFinished then begin
  FinishLines[0].Caption := 'Το πρόγραμμα εγκαταστάθηκε.';
  if NetworkOK then begin
   FinishLines[1].Caption := 'Το Windows Firewall ρυθμίστηκε.';
   if PrivateBox.Checked and PrivateOK then FinishLines[1].Caption := FinishLines[1].Caption + ' Το δίκτυο είναι ιδιωτικό.';
  end else begin
   FinishLines[1].Font.Color := $1C2BC4;
   FinishLines[1].Caption := 'Δεν ρυθμίστηκε το Windows Firewall.';
   FinishLines[1].Height := ScaleY(20); FinishDetail.Visible := True;
   if NetworkExitCode = 1223 then
    FinishDetail.Caption := 'Δεν δόθηκε κωδικός διαχειριστή. Οι αίθουσες δεν θα συνδέονται μέχρι να τρέξετε ξανά τον εγκαταστάτη.'
   else if NetworkExitCode = 3 then
    FinishDetail.Caption := 'Υπάρχει ενεργός κανόνας αποκλεισμού. Ελέγξτε τους κανόνες του Windows Firewall.'
   else FinishDetail.Caption := 'Η ρύθμιση δεν ολοκληρώθηκε. Εκτελέστε ξανά τον εγκαταστάτη και επιτρέψτε τη ρύθμιση δικτύου.';
   ExtractTemporaryFile('manager-status-bad.bmp');
   FinishMarks[1].Bitmap.LoadFromFile(ExpandConstant('{tmp}\manager-status-bad.bmp'));
  end;
  if AutoBox.Checked then FinishLines[2].Caption := 'Αυτόματη εκκίνηση στο systray.'
  else FinishLines[2].Caption := 'Η αυτόματη εκκίνηση είναι απενεργοποιημένη.';
  FinishLines[2].Visible := NetworkOK; FinishMarks[2].Visible := NetworkOK;
  if not PrivateOK then begin
   FinishLines[2].Caption := 'Το δίκτυο δεν ορίστηκε ως ιδιωτικό.';
   FinishLines[2].Font.Color := $1C2BC4;
   ExtractTemporaryFile('manager-status-bad.bmp');
   FinishMarks[2].Bitmap.LoadFromFile(ExpandConstant('{tmp}\manager-status-bad.bmp'));
  end;
  WizardForm.RunList.Left := FinishStatus.Left;
  WizardForm.RunList.Width := FinishStatus.Width;
  WizardForm.RunList.Font.Style := [fsBold];
  WizardForm.RunList.Top := WizardForm.FinishedPage.Height - ScaleY(35);
  CodeEdit.Text := InstallCodeText;
  SetWindowLong(CodeEdit.Handle,-16,GetWindowLong(CodeEdit.Handle,-16) or 1);
  CodePanel.Visible := CodeOK; CodeTitle.Visible := CodeOK; CodeHint.Visible := CodeOK;
  if not CodeOK then FinishStatus.Caption := FinishStatus.Caption + #13#10 + 'Δεν διαβάστηκε ο κωδικός εγκατάστασης. Δείτε το αρχείο καταγραφής.';
  LayoutManagerFinish;
 end;
#ifdef TestBuild
 { Native τελική σελίδα με αποκλειστικά συνθετικά στοιχεία. Δεν εκτελεί setup. }
 if (CurPageID = ActionPage.ID) and (ExpandConstant('{param:UIPREVIEW|}') = 'progress') then begin
  CurPageChanged(wpInstalling);
  WizardForm.InnerNotebook.ActivePage := WizardForm.InstallingPage;
  WizardForm.PageNameLabel.Caption := 'Εγκατάσταση';
  WizardForm.PageDescriptionLabel.Caption := 'Παρακαλώ περιμένετε όσο εγκαθίσταται ο School Intercom Manager.';
  UpdateInstallerNavigation;
  WizardForm.StatusLabel.Caption := 'Ρύθμιση Windows Firewall…';
  WizardForm.ProgressGauge.Max := 100; WizardForm.ProgressGauge.Position := 78;
  WizardForm.NextButton.Visible := False; WizardForm.BackButton.Visible := False;
 end;
 if (CurPageID = ActionPage.ID) and (Pos('finish',ExpandConstant('{param:UIPREVIEW|}')) = 1) then begin
  NetworkOK := ExpandConstant('{param:UIPREVIEW|}') = 'finish';
  PrivateOK := True; CodeOK := True; NetworkExitCode := 1223;
  InstallCodeText := 'AAAA-BBBB-CCCC';
  CurPageChanged(wpFinished);
  WizardForm.OuterNotebook.ActivePage := WizardForm.FinishedPage;
  WizardForm.BackButton.Visible := False; WizardForm.CancelButton.Visible := False;
  WizardForm.NextButton.Caption := 'Τέλος'; WizardForm.NextButton.Enabled := True;
  WizardForm.RunList.AddCheckBox('Άνοιγμα του School Intercom Manager','',0,True,True,False,False,nil);
  WizardForm.RunList.Visible := True;
 end;
#endif
end;
function NextButtonClick(CurPageID: Integer): Boolean;
var Code: Integer; Args, Why: String;
begin
 Result := True;
 if CurPageID = ActionPage.ID then begin
  LayoutButtons(75);
  Removing := False; if Existing then Removing := RemoveRadio.Checked;
  if Existing and not Removing and not WizardSilent then begin
   RegQueryStringValue(HKCU,AppKey,'DisplayVersion',InstalledVersion);
   Why := SetupVersionError(InstalledVersion,'{#AppVersion}');
   if Why <> '' then begin MsgBox(Why,mbError,MB_OK); Result := False; end;
  end;
 end;
 if CurPageID = RemovePage.ID then begin
  Args := '/SILENT /FROMSETUP'; if PurgeBox.Checked then Args := Args + ' /PURGE /CONFIRMED';
  if Exec(ExpandConstant('{app}\unins000.exe'),Args,'',SW_SHOW,ewWaitUntilTerminated,Code) and (Code = 0) then
    WizardForm.Close
  else MsgBox('Η απεγκατάσταση δεν ολοκληρώθηκε.',mbError,MB_OK);
  Result := False;
 end;
end;
function PrepareToInstall(var NeedsRestart: Boolean): String;
var Code: Integer; Stamp: String;
begin
 Result := '';
 if Existing and not Removing then begin
  RegQueryStringValue(HKCU,AppKey,'DisplayVersion',InstalledVersion);
  Result := SetupVersionError(InstalledVersion,'{#AppVersion}');
  if Result <> '' then exit;
  if not Cli('stop',Code) or (Code <> 0) then begin
   Result := 'Ο Manager χρησιμοποιείται σε ανακοίνωση ή σενάριο. Περιμένετε να τελειώσει και δοκιμάστε ξανά.'; exit;
  end;
  Stamp := GetDateTimeString('yyyymmdd-hhnnss-zzz','-', ':');
  if not Cli('snapshot --out "' + ExpandConstant('{app}\pre-update\') + Stamp + '"',Code) or (Code <> 0) then
   Result := 'Δεν δημιουργήθηκε το τοπικό αντίγραφο πριν από την ενημέρωση.';
 end;
end;
procedure CurStepChanged(CurStep: TSetupStep);
var Code: Integer; Args, Path: String; S: AnsiString;
begin
 if CurStep <> ssPostInstall then exit;
 Args := ManagerNetworkArgs(not PrivateBox.Checked);
 Code := -1;
 NetworkOK := ShellExec('runas','powershell.exe',Args,'',SW_HIDE,ewWaitUntilTerminated,Code);
 Log('Manager network: ShellExec=' + IntToStr(Ord(NetworkOK)) + ', exit=' + IntToStr(Code));
 NetworkExitCode := Code;
 if NetworkOK then NetworkOK := (Code = 0) or (Code = 2);
 PrivateOK := not PrivateBox.Checked or (NetworkOK and (Code = 0));
 Path := ExpandConstant('{tmp}\manager-code.txt'); DeleteFile(Path);
 CodeOK := Cli('initialize --out "' + Path + '"',Code) and (Code = 0);
 if CodeOK then CodeOK := LoadStringFromFile(Path,S);
 DeleteFile(Path); if CodeOK then InstallCodeText := Trim(String(S));
 if not CodeOK then RaiseException('Η δημιουργία ή ανάκτηση ταυτότητας και κωδικού απέτυχε. Τα υπάρχοντα δεδομένα διατηρήθηκαν.');
 Args := 'configure'; if AutoBox.Checked then Args := Args + ' --autostart';
 if not Cli(Args,Code) or (Code <> 0) then RaiseException('Η αποθήκευση ρυθμίσεων Manager απέτυχε.');
 if not AutoBox.Checked then RegDeleteValue(HKCU,'Software\Microsoft\Windows\CurrentVersion\Run',RunName(''));
 if not DesktopBox.Checked then DeleteFile(ExpandConstant('{userdesktop}\{#ManagerLinkName}.lnk'));
 RegWriteStringValue(HKCU,AppKey,'ManagerDataDir',DataDir);
 RegWriteStringValue(HKCU,AppKey,'UninstallString','"' + ExpandConstant('{uninstallexe}') + '" /SILENT /INTERACTIVE');
 RegWriteDWordValue(HKCU,AppKey,'Desktop',Ord(DesktopBox.Checked));
 RegWriteDWordValue(HKCU,AppKey,'AutoStart',Ord(AutoBox.Checked));
 RegWriteDWordValue(HKCU,AppKey,'PrivateNet',Ord(PrivateBox.Checked));
end;
[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: "{code:LaunchArgs}"; WorkingDir: "{app}\app"; Description: "Άνοιγμα του School Intercom Manager"; Flags: nowait postinstall skipifsilent runasoriginaluser
[UninstallDelete]
Type: filesandordirs; Name: "{app}\pre-update"
Type: filesandordirs; Name: "{app}\logs"

[Code]
procedure UninstallChoiceChanged(Sender: TObject);
begin
 if UninstallDelete.Checked then begin
  UninstallNotice.Font.Color := $1C2BC4;
  UninstallNotice.Caption := 'Τα δεδομένα θα διαγραφούν οριστικά.';
  UninstallDetail.Caption := 'Χωρίς backup δεν επανέρχονται και οι Clients δεν θα συνδέονται σε νέο Manager. Για backup: Ακύρωση, και στον Manager Ρυθμίσεις → Συντήρηση → Δημιουργία backup.';
  UninstallAccept.Caption := 'Απεγκατάσταση και διαγραφή';
  UninstallAccept.Width := ScaleX(185);
 end else begin
  UninstallNotice.Font.Color := $107C10;
  UninstallNotice.Caption := 'Τα δεδομένα του Manager διατηρούνται.';
  UninstallDetail.Caption := 'Μια νέα εγκατάσταση θα συνεχίσει με αυτά.';
  UninstallAccept.Caption := 'Απεγκατάσταση'; UninstallAccept.Width := ScaleX(108);
 end;
 UninstallNotice.AdjustHeight; UninstallDetail.Top := WizardAfter(UninstallNotice,2); UninstallDetail.AdjustHeight;
 UninstallAccept.Left := UninstallDialog.ClientWidth - ScaleX(115) - UninstallAccept.Width;
end;
function InitializeUninstall: Boolean;
var Code: Integer; Heading, Detail: TNewStaticText; CancelButton: TNewButton; Footer, Header: TPanel; Symbol: TBitmapImage;
begin
 Result := False;
 UninstallChoice := HasSwitch('PURGE');
 if not HasSwitch('FROMSETUP') and (HasSwitch('INTERACTIVE') or not UninstallSilent) then begin
  UninstallDialog := CreateCustomForm(ScaleX(593), ScaleY(434), False, False);
  try
   UninstallDialog.Caption := 'Απεγκατάσταση - School Intercom Manager';
   UninstallDialog.ClientWidth := ScaleX(593); UninstallDialog.ClientHeight := ScaleY(434);
   UninstallDialog.Color := clWhite;
   Header := TPanel.Create(UninstallDialog); Header.Parent := UninstallDialog; Header.BevelOuter := bvNone;
   Header.SetBounds(0,0,UninstallDialog.ClientWidth,ScaleY(90));
   Heading := TNewStaticText.Create(UninstallDialog); Heading.Parent := Header;
   Heading.SetBounds(ScaleX(16),ScaleY(14),ScaleX(550),ScaleY(24));
   Heading.Caption := 'Βήμα 2: Απεγκατάσταση'; Heading.Font.Style := [fsBold];
   Detail := TNewStaticText.Create(UninstallDialog); Detail.Parent := UninstallDialog;
   Detail.Parent := Header;
   Detail.SetBounds(ScaleX(16),ScaleY(38),ScaleX(510),ScaleY(22));
   Detail.Caption := 'Αφαίρεση του School Intercom Manager από αυτόν τον υπολογιστή.';
   AlignInstallerSubtitle(Heading,Detail);
   Symbol := TBitmapImage.Create(UninstallDialog); Symbol.Parent := Header;
   Symbol.SetBounds(ScaleX(534),ScaleY(10),ScaleX(48),ScaleY(48)); Symbol.Stretch := True;
   Symbol.Bitmap.LoadFromFile(ExpandConstant('{app}\manager-trash.bmp'));
   StyleInstallerHeader(Header,Symbol);
   Detail := TNewStaticText.Create(UninstallDialog); Detail.Parent := UninstallDialog;
   Detail.SetBounds(ScaleX(40),ScaleY(112),ScaleX(514),ScaleY(46)); Detail.AutoSize := False; Detail.WordWrap := True;
   Detail.Caption := 'Θα αφαιρεθούν το πρόγραμμα, οι συντομεύσεις, η αυτόματη εκκίνηση και οι κανόνες του Windows Firewall.'; Detail.AdjustHeight;
   UninstallDelete := TNewCheckBox.Create(UninstallDialog); UninstallDelete.Parent := UninstallDialog;
   UninstallDelete.SetBounds(ScaleX(40),WizardAfter(Detail,12),ScaleX(514),ScaleY(17));
   UninstallDelete.Caption := 'Διαγραφή και όλων των δεδομένων του Manager';
   UninstallDelete.Font.Style := [fsBold]; UninstallDelete.Checked := False;
   UninstallDelete.OnClick := @UninstallChoiceChanged;
   Detail := TNewStaticText.Create(UninstallDialog); Detail.Parent := UninstallDialog;
   Detail.SetBounds(ScaleX(57),WizardAfter(UninstallDelete,2),ScaleX(497),ScaleY(42)); Detail.AutoSize := False; Detail.WordWrap := True;
   Detail.Caption := 'Ταυτότητα, αίθουσες, υπολογιστές, σενάρια, ήχοι, καταγραφές και ρυθμίσεις.'; Detail.Font.Color := $555555; Detail.AdjustHeight;
   UninstallNotice := TNewStaticText.Create(UninstallDialog); UninstallNotice.Parent := UninstallDialog;
   UninstallNotice.SetBounds(ScaleX(40),ScaleY(270),ScaleX(514),ScaleY(96));
   UninstallNotice.AutoSize := False; UninstallNotice.WordWrap := True; UninstallNotice.Height := ScaleY(20);
   UninstallDetail := TNewStaticText.Create(UninstallDialog); UninstallDetail.Parent := UninstallDialog;
   UninstallDetail.SetBounds(ScaleX(40),ScaleY(294),ScaleX(514),ScaleY(74));
   UninstallDetail.AutoSize := False; UninstallDetail.WordWrap := True; UninstallDetail.Font.Color := $555555;
   Footer := TPanel.Create(UninstallDialog); Footer.Parent := UninstallDialog;
   Footer.SetBounds(0,ScaleY(386),UninstallDialog.ClientWidth,ScaleY(48)); Footer.BevelOuter := bvNone; Footer.Color := $F0F0F0;
   CancelButton := TNewButton.Create(UninstallDialog); CancelButton.Parent := Footer;
   CancelButton.SetBounds(ScaleX(494),ScaleY(14),ScaleX(75),ScaleY(23));
   CancelButton.Caption := 'Ακύρωση'; CancelButton.ModalResult := mrCancel; CancelButton.Cancel := True;
   UninstallAccept := TNewButton.Create(UninstallDialog); UninstallAccept.Parent := Footer;
   UninstallAccept.SetBounds(ScaleX(370),ScaleY(14),ScaleX(108),ScaleY(23));
   UninstallAccept.ModalResult := mrOk; UninstallAccept.Default := True;
   UninstallChoiceChanged(nil);
   if UninstallDialog.ShowModal <> mrOk then exit;
   UninstallChoice := UninstallDelete.Checked;
  finally
   UninstallDialog.Free;
  end;
 end;
 Result := Cli('stop',Code) and (Code = 0);
 if not Result then MsgBox('Ο Manager χρησιμοποιείται σε ανακοίνωση ή σενάριο. Περιμένετε να τελειώσει.',mbError,MB_OK);
end;
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var Code: Integer; Purge: Boolean;
begin
 if CurUninstallStep <> usUninstall then exit;
 Purge := UninstallChoice;
 if Purge and (not Cli('purge --yes',Code) or (Code <> 0)) then
  RaiseException('Τα δεδομένα δεν διαγράφηκαν. Η απεγκατάσταση σταματά.');
 if not ShellExec('runas','powershell.exe','-NoProfile -NonInteractive -EncodedCommand ' + '{#NetManagerRemove}'
 ,'',SW_HIDE,ewWaitUntilTerminated,Code) or (Code <> 0) then
  SuppressibleMsgBox('Οι κανόνες Firewall δεν αφαιρέθηκαν. Δεν δόθηκαν τα απαραίτητα δικαιώματα.',mbInformation,MB_OK,IDOK);
end;
