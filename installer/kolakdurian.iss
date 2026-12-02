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
; Tampilan: gaya modern yang mengikuti mode terang/gelap Windows, gambar merek Kolak Durian
; (installer\images, beberapa ukuran untuk tiap skala DPI), halaman sambutan, dan bahasa Indonesia.
WizardStyle=modern dynamic
DisableWelcomePage=no
WizardImageFile=images\wizard-164x314.png,images\wizard-192x386.png,images\wizard-246x459.png,images\wizard-273x556.png,images\wizard-328x604.png,images\wizard-355x700.png,images\wizard-410x797.png
WizardSmallImageFile=images\small-58.png,images\small-77.png,images\small-97.png,images\small-116.png,images\small-124.png,images\small-143.png,images\small-159.png
; force: jangan tampilkan dialog "unable to close applications"; aplikasi lama ditutup sendiri di PrepareToInstall
CloseApplications=force
RestartApplications=no

[Languages]
Name: "id"; MessagesFile: "Indonesian.isl"

[Messages]
SetupWindowTitle=Pasang %1
WelcomeLabel1=Selamat datang di Kolak Durian
WelcomeLabel2=Installer ini akan memasang [name/ver] di komputer Anda.%n%nKolak Durian membuat video di Google Flow secara otomatis: dari ZIP proyek atau prompt, sampai video siap diunduh.%n%nKalau Kolak Durian sudah terpasang, akun dan data Anda tetap aman.%n%nKlik Lanjut untuk mulai.
LicenseLabel=Baca perjanjian ini sebelum melanjutkan.
LicenseLabel3=Untuk melanjutkan, Anda perlu menerima perjanjian di bawah ini.
SelectTasksLabel2=Pilih tambahan yang Anda inginkan, lalu klik Lanjut.
ReadyLabel1=Semua sudah siap. Kolak Durian akan dipasang di komputer Anda.
ReadyLabel2a=Klik Pasang untuk mulai, atau klik Kembali kalau ingin mengubah pilihan.
ReadyLabel2b=Klik Pasang untuk mulai.
InstallingLabel=Tunggu sebentar, Kolak Durian sedang dipasang di komputer Anda.
FinishedHeadingLabel=Kolak Durian siap dipakai
FinishedLabelNoIcons=Kolak Durian sudah terpasang di komputer Anda.
FinishedLabel=Kolak Durian sudah terpasang di komputer Anda. Buka dari ikon di Desktop atau menu Start.
ClickFinish=Klik Selesai untuk menutup jendela ini.

[Tasks]
Name: "desktopicon"; Description: "Buat ikon Kolak Durian di Desktop"; GroupDescription: "Ikon:"

[Files]
Source: "..\dist\KolakDurian\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Kolak Durian"; Filename: "{app}\KolakDurian.exe"
Name: "{autodesktop}\Kolak Durian"; Filename: "{app}\KolakDurian.exe"; Tasks: desktopicon

[InstallDelete]
; Sisa versi lama yang masih bernama Kontools (folder data lama dipindah otomatis ke %LOCALAPPDATA%\KolakDurian oleh aplikasi)
Type: files; Name: "{app}\Kontools.exe"
Type: files; Name: "{autoprograms}\Kontools.lnk"
Type: files; Name: "{autodesktop}\Kontools.lnk"
Type: files; Name: "{userdesktop}\Kontools.lnk"

[Run]
Filename: "{app}\KolakDurian.exe"; Description: "Buka Kolak Durian sekarang"; Flags: nowait postinstall skipifsilent
; Update otomatis dari aplikasi berjalan dengan /SILENT: entri di atas dilewati (skipifsilent),
; jadi buka versi baru di sini supaya Kolak Durian langsung terbuka lagi setelah update.
Filename: "{app}\KolakDurian.exe"; Flags: nowait; Check: WizardSilent

[Code]
var
  RemoveLocalData: Boolean;
  RemoveExportedVideos: Boolean;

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
  if Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
          '-NoProfile -NonInteractive -Command "' + Script + '"',
          '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
    Result := ResultCode
  else
    Result := -1;
end;

function AppRunning(): Boolean;
begin
  Result := RunPS('if (Get-Process -Name KolakDurian,Kontools -ErrorAction SilentlyContinue) { exit 1 } else { exit 0 }') = 1;
end;

function StopForData(DataDir: String; IncludeAiProfiles: Boolean): Boolean;
var
  InstallDir, AiProfiles: String;
begin
  InstallDir := ExpandConstant('{app}');
  { Kutip apostrof dalam path PowerShell. WMI juga dapat membaca path proses x64 dari Setup x86. }
  StringChangeEx(InstallDir, '''', '''''', True);
  StringChangeEx(DataDir, '''', '''''', True);
  AiProfiles := '';
  if IncludeAiProfiles then
    AiProfiles := ' -or $profile.StartsWith($ai,[StringComparison]::OrdinalIgnoreCase)';
  Result := RunPS(
    '$ErrorActionPreference=''Stop''; ' +
    '$dir=[IO.Path]::GetFullPath(''' + InstallDir + ''').TrimEnd(''\''); ' +
    '$data=[IO.Path]::GetFullPath(''' + DataDir + '''); ' +
    '$profiles=(Join-Path $data ''profiles'')+''\''; $ai=(Join-Path $data ''ai_chrome'')+''\''; $window=Join-Path $data ''app_window''; ' +
    '$items=Get-CimInstance Win32_Process; ' +
    '$running=@($items | Where-Object { $_.Name -in @(''KolakDurian.exe'',''Kontools.exe'') -and ' +
    '$_.ExecutablePath -and ([IO.Path]::GetDirectoryName($_.ExecutablePath).TrimEnd(''\'') -eq $dir) }); ' +
    { FFmpeg bawaan (gabung/ekspor video) di folder program _internal yang masih berjalan mengunci file program }
    '$running+=@($items | Where-Object { $_.Name -like ''ffmpeg*.exe'' -and $_.ExecutablePath -and ' +
    '$_.ExecutablePath.StartsWith($dir+''\'',[StringComparison]::OrdinalIgnoreCase) }); ' +
    '$running+=@($items | Where-Object { ' +
    'if ($_.Name -ne ''chrome.exe'' -or -not $_.CommandLine) { return $false }; ' +
    '$prefix=''--user-data-dir=''; ' +
    '$arg=[regex]::Matches($_.CommandLine,''(?:[^\s\x22]+|\x22[^\x22]*\x22)+'') | ' +
    'ForEach-Object { $_.Value.Replace([string][char]34,[string]::Empty) } | ' +
    'Where-Object { $_.StartsWith($prefix,[StringComparison]::OrdinalIgnoreCase) } | Select-Object -Last 1; ' +
    'if (-not $arg) { return $false }; $arg=$arg.Substring($prefix.Length); ' +
    'if (-not [IO.Path]::IsPathRooted($arg)) { return $false }; ' +
    'try { $profile=[IO.Path]::GetFullPath($arg).TrimEnd(''\'') } catch { return $false }; ' +
    '($profile -eq $window) -or $profile.StartsWith($profiles,[StringComparison]::OrdinalIgnoreCase)' + AiProfiles + ' }); ' +
    'foreach ($entry in $running) { ' +
    '$p=Get-Process -Id $entry.ProcessId -ErrorAction SilentlyContinue; ' +
    'if ($null -eq $p -or $p.HasExited -or ($p.ProcessName+''.exe'') -ne $entry.Name) { continue }; ' +
    'try { $p.Kill() } catch { if (-not $p.HasExited) { exit 1 } }; ' +
    'if (-not $p.WaitForExit(5000)) { exit 1 } }; ' +
    'if ($running.Count -gt 0) { Start-Sleep -Milliseconds 600 }; exit 0') = 0;
end;

{ Folder data sekarang KolakDurian; versi lama memakai Kontools (dipindah otomatis oleh aplikasi). }
function StopInstalledApp(IncludeAiProfiles: Boolean): Boolean;
begin
  Result := StopForData(ExpandConstant('{localappdata}\KolakDurian\data'), IncludeAiProfiles);
  Result := StopForData(ExpandConstant('{localappdata}\Kontools\data'), IncludeAiProfiles) and Result;
end;

{ Pilihan dari tombol Uninstall di aplikasi: /KDDATA=keep | remove | remove_videos (dipakai dengan /SILENT). }
function DataParam(): String;
var
  I: Integer;
  S: String;
begin
  Result := '';
  for I := 1 to ParamCount do
  begin
    S := Lowercase(ParamStr(I));
    if Pos('/kddata=', S) = 1 then
      Result := Copy(S, 9, Length(S));
  end;
end;

{ Jendela pilihan dengan tampilan Kolak Durian. Kode: 10 simpan, 11 hapus data, 12 hapus data + video,
  2 batal; selain itu (mis. Chrome tidak ada) pakai dialog Windows biasa di bawah. }
function AppDialogChoice(): Integer;
var
  ExitCode: Integer;
begin
  Result := -1;
  if FileExists(ExpandConstant('{app}\KolakDurian.exe')) and
     Exec(ExpandConstant('{app}\KolakDurian.exe'), '--uninstall-dialog', ExpandConstant('{app}'),
          SW_SHOW, ewWaitUntilTerminated, ExitCode) then
    Result := ExitCode;
end;

function InitializeUninstall(): Boolean;
var
  Choice: Integer;
  Param: String;
begin
  RemoveLocalData := False;
  RemoveExportedVideos := False;
  Param := DataParam();
  if (Param = 'remove') or (Param = 'remove_videos') then
  begin
    RemoveLocalData := True;
    RemoveExportedVideos := Param = 'remove_videos';
  end;
  Result := True;
  if UninstallSilent() or ((not DirExists(ExpandConstant('{localappdata}\KolakDurian'))) and
                            (not DirExists(ExpandConstant('{localappdata}\Kontools')))) then
    exit;

  Choice := AppDialogChoice();
  if Choice = 10 then
    exit;
  if (Choice = 11) or (Choice = 12) then
  begin
    RemoveLocalData := True;
    RemoveExportedVideos := Choice = 12;
    exit;
  end;
  if Choice = 2 then
  begin
    Result := False;
    exit;
  end;

  { Cadangan kalau jendela aplikasi tidak bisa dibuka: dialog Windows biasa. }
  Choice := TaskDialogMsgBox('Data Kolak Durian saat uninstall',
    'Hapus data lokal untuk menghapus pengaturan, data lisensi lokal, riwayat, video internal, ' +
    'serta profil Chrome Kolak Durian beserta sesi login dan cache-nya.' + #13#10#13#10 +
    'Pilih Simpan data jika ingin memakainya lagi setelah instal ulang.',
    mbConfirmation, MB_YESNOCANCEL, ['Simpan data', 'Hapus data lokal', 'Batalkan uninstall'], 0);
  if Choice = IDYES then
    exit;
  Result := False;
  if Choice <> IDNO then
    exit;

  Choice := TaskDialogMsgBox('Hapus juga video yang sudah diunduh?',
    'Pilihan ini hanya menghapus file video yang masih bisa dicocokkan dengan catatan Kolak Durian ' +
    'di Downloads atau folder unduhan pilihanmu.',
    mbConfirmation, MB_YESNOCANCEL, ['Simpan salinan video', 'Hapus salinan video', 'Batalkan uninstall'], 0);
  Result := (Choice = IDYES) or (Choice = IDNO);
  RemoveLocalData := Result;
  RemoveExportedVideos := Choice = IDNO;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  ProgramClosed: Boolean;
  Params: String;
  ExitCode: Integer;
begin
  if CurUninstallStep <> usUninstall then
    exit;

  ProgramClosed := StopInstalledApp(RemoveLocalData);
  if not RemoveLocalData then
    exit;

  Params := '--uninstall-local-data';
  if RemoveExportedVideos then
    Params := Params + ' --include-exported-videos';

  if ProgramClosed then
  begin
    if Exec(ExpandConstant('{app}\KolakDurian.exe'), Params, ExpandConstant('{app}'),
            SW_HIDE, ewWaitUntilTerminated, ExitCode) then
    begin
      if ExitCode = 0 then
      begin
        Log('Pembersihan data lokal Kolak Durian selesai.');
        exit;
      end;
      Log(Format('Pembersihan data lokal Kolak Durian gagal (kode %d).', [ExitCode]));
    end
    else
      Log('Program pembersih data lokal Kolak Durian tidak dapat dijalankan.');
  end
  else
    Log('Kolak Durian tidak dapat ditutup sebelum pembersihan data.');

  SuppressibleMsgBox(
    'Penghapusan data belum selesai. Sebagian data mungkin masih ada di folder data Kolak Durian' +
    ' atau di folder unduhan pilihanmu. Tutup Kolak Durian dan jendela Chrome yang dibukanya sebelum memeriksa file yang tersisa.',
    mbError, MB_OK, IDOK);
end;

{ Tutup aplikasi lama sebelum file disalin.
  KolakDurian.exe berjalan tanpa jendela, jadi Restart Manager Windows tidak bisa menutupnya
  (muncul dialog "Setup was unable to automatically close all applications").
  Saat update otomatis, aplikasi lama berhenti sendiri beberapa detik setelah menjalankan installer:
  tunggu dulu s/d 20 detik, baru paksa. Chrome akun & jendela aplikasi (profil di ...\KolakDurian\data\ atau ...\Kontools\data\ lama)
  ikut ditutup supaya tidak memegang profil; Chrome pribadi pengguna tidak tersentuh. }
function AppDirForPS(): String;
begin
  Result := ExpandConstant('{app}');
  StringChangeEx(Result, '''', '''''', True);
end;

procedure CloseOldApp();
begin
  RunPS('$n=''KolakDurian'',''Kontools''; $end=(Get-Date).AddSeconds(20); ' +
        'while ((Get-Process -Name $n -ErrorAction SilentlyContinue) -and ((Get-Date) -lt $end)) { Start-Sleep -Milliseconds 500 }; ' +
        'Get-Process -Name $n -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue; ' +
        'Get-CimInstance Win32_Process | ' +
        'Where-Object { ($_.Name -eq ''chrome.exe'') -and $_.CommandLine -and ' +
        '($_.CommandLine.ToLower().Contains(''\kolakdurian\data\'') -or $_.CommandLine.ToLower().Contains(''\kontools\data\'')) ' +
        '-and -not $_.CommandLine.ToLower().Contains(''\data\ai_chrome\'') } | ' +
        'ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; ' +
        { FFmpeg bawaan versi lama yang masih berjalan (gabung/ekspor) mengunci file di folder program _internal }
        '$app=[IO.Path]::GetFullPath(''' + AppDirForPS() + ''').TrimEnd(''\'')+''\''; ' +
        'Get-CimInstance Win32_Process | Where-Object { ($_.Name -like ''ffmpeg*.exe'') -and $_.ExecutablePath -and ' +
        '$_.ExecutablePath.StartsWith($app,[StringComparison]::OrdinalIgnoreCase) } | ' +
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
