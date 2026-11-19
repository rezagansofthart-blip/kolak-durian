; Installer Kolak Durian (Inno Setup 6) — dulu bernama Kontools
; Dibangun otomatis oleh GitHub Actions:  ISCC.exe /DAppVersion=1.6.0 installer\kolakdurian.iss
; AppId SENGAJA sama dengan Kontools supaya versi baru memasang di atas versi lama (bukan aplikasi kedua).

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{6A1F3C2E-9B47-4D85-A2C1-7E5B0D4F8C93}
AppName=Kolak Durian
AppVersion={#AppVersion}
AppVerName=Kolak Durian {#AppVersion}
AppPublisher=Kolak Durian
DefaultDirName={localappdata}\Programs\Kolak Durian
DefaultGroupName=Kolak Durian
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=Output
OutputBaseFilename=KolakDurian-Setup-{#AppVersion}
LicenseFile=eula.txt
SetupIconFile=..\static\icon.ico
UninstallDisplayIcon={app}\KolakDurian.exe
UninstallDisplayName=Kolak Durian
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; force: jangan tampilkan dialog "unable to close applications"; aplikasi lama ditutup sendiri di PrepareToInstall
CloseApplications=force
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Buat ikon Kolak Durian di Desktop"; GroupDescription: "Ikon:"

[Files]
Source: "..\dist\KolakDurian\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Kolak Durian"; Filename: "{app}\KolakDurian.exe"
Name: "{autodesktop}\Kolak Durian"; Filename: "{app}\KolakDurian.exe"; Tasks: desktopicon

[InstallDelete]
; Sisa versi lama yang masih bernama Kontools (data pengguna di %LOCALAPPDATA%\Kontools TIDAK disentuh)
Type: files; Name: "{app}\Kontools.exe"
Type: files; Name: "{autoprograms}\Kontools.lnk"
Type: files; Name: "{autodesktop}\Kontools.lnk"
Type: files; Name: "{userdesktop}\Kontools.lnk"

[Run]
Filename: "{app}\KolakDurian.exe"; Description: "Buka Kolak Durian sekarang"; Flags: nowait postinstall skipifsilent
; Update otomatis dari aplikasi berjalan dengan /SILENT: entri di atas dilewati (skipifsilent),
; jadi buka versi baru di sini supaya Kolak Durian langsung terbuka lagi setelah update.
Filename: "{app}\KolakDurian.exe"; Flags: nowait; Check: WizardSilent

[UninstallRun]
Filename: "{cmd}"; Parameters: "/C taskkill /IM KolakDurian.exe /F & taskkill /IM Kontools.exe /F"; Flags: runhidden; RunOnceId: "StopKolakDurian"

[Code]
function ChromeInstalled(): Boolean;
begin
  Result :=
    FileExists(ExpandConstant('{commonpf64}\Google\Chrome\Application\chrome.exe')) or
    FileExists(ExpandConstant('{commonpf32}\Google\Chrome\Application\chrome.exe')) or
    FileExists(ExpandConstant('{localappdata}\Google\Chrome\Application\chrome.exe'));
end;

{ Jalankan PowerShell tersembunyi; hasilnya kode keluar. }
function RunPS(const Script: String): Integer;
var
  ResultCode: Integer;
begin
  if Exec('powershell.exe', '-NoProfile -NonInteractive -ExecutionPolicy Bypass -Command "' + Script + '"',
          '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
    Result := ResultCode
  else
    Result := -1;
end;

function AppRunning(): Boolean;
begin
  Result := RunPS('if (Get-Process -Name KolakDurian,Kontools -ErrorAction SilentlyContinue) { exit 1 } else { exit 0 }') = 1;
end;

{ Tutup aplikasi lama sebelum file disalin.
  KolakDurian.exe berjalan tanpa jendela, jadi Restart Manager Windows tidak bisa menutupnya
  (muncul dialog "Setup was unable to automatically close all applications").
  Saat update otomatis, aplikasi lama berhenti sendiri beberapa detik setelah menjalankan installer:
  tunggu dulu s/d 20 detik, baru paksa. Chrome akun & jendela aplikasi (profil di ...\Kontools\data\)
  ikut ditutup supaya tidak memegang profil; Chrome pribadi pengguna tidak tersentuh. }
procedure CloseOldApp();
begin
  RunPS('$n=''KolakDurian'',''Kontools''; $end=(Get-Date).AddSeconds(20); ' +
        'while ((Get-Process -Name $n -ErrorAction SilentlyContinue) -and ((Get-Date) -lt $end)) { Start-Sleep -Milliseconds 500 }; ' +
        'Get-Process -Name $n -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue; ' +
        'Get-CimInstance Win32_Process | ' +
        'Where-Object { ($_.Name -eq ''chrome.exe'') -and $_.CommandLine -and $_.CommandLine.ToLower().Contains(''\kontools\data\'') } | ' +
        'ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; Start-Sleep -Milliseconds 800');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if (not WizardSilent()) and AppRunning() then
  begin
    if MsgBox('Kolak Durian sedang berjalan dan akan ditutup supaya pemasangan bisa dilanjutkan.' + #13#10 +
              'Video yang sedang diproses akan berhenti. Lanjutkan?', mbConfirmation, MB_OKCANCEL) <> IDOK then
    begin
      Result := 'Pemasangan dibatalkan. Tutup Kolak Durian dulu, lalu jalankan installer lagi.';
      exit;
    end;
  end;
  CloseOldApp();
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
begin
  // Saat update diam-diam, Chrome sudah pasti terpasang (aplikasi lama memakainya): jangan tanya.
  if (CurStep = ssPostInstall) and (not WizardSilent()) and (not ChromeInstalled()) then
  begin
    if MsgBox('Kolak Durian membutuhkan Google Chrome, dan Chrome belum terpasang di komputer ini.' + #13#10 +
              'Pasang Google Chrome sekarang? (butuh internet)', mbConfirmation, MB_YESNO) = IDYES then
    begin
      if not Exec('winget', 'install -e --id Google.Chrome --accept-package-agreements --accept-source-agreements',
                  '', SW_SHOW, ewWaitUntilTerminated, ResultCode) or (ResultCode <> 0) then
        MsgBox('Chrome gagal dipasang otomatis. Silakan pasang dari https://www.google.com/chrome/ lalu buka Kolak Durian.',
               mbInformation, MB_OK);
    end;
  end;
end;
