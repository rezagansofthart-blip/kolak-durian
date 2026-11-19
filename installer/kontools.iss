; Installer Kontools (Inno Setup 6)
; Dibangun otomatis oleh GitHub Actions:  ISCC.exe /DAppVersion=1.4.0 installer\kontools.iss

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{6A1F3C2E-9B47-4D85-A2C1-7E5B0D4F8C93}
AppName=Kontools
AppVersion={#AppVersion}
AppVerName=Kontools {#AppVersion}
AppPublisher=Kontools
DefaultDirName={localappdata}\Programs\Kontools
DefaultGroupName=Kontools
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=Output
OutputBaseFilename=Kontools-Setup-{#AppVersion}
SetupIconFile=..\static\icon.ico
UninstallDisplayIcon={app}\Kontools.exe
UninstallDisplayName=Kontools
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Buat ikon Kontools di Desktop"; GroupDescription: "Ikon:"

[Files]
Source: "..\dist\Kontools\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Kontools"; Filename: "{app}\Kontools.exe"
Name: "{autodesktop}\Kontools"; Filename: "{app}\Kontools.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Kontools.exe"; Description: "Buka Kontools sekarang"; Flags: nowait postinstall skipifsilent
; Update otomatis dari aplikasi berjalan dengan /SILENT: entri di atas dilewati (skipifsilent),
; jadi buka versi baru di sini supaya Kontools langsung terbuka lagi setelah update.
Filename: "{app}\Kontools.exe"; Flags: nowait; Check: WizardSilent

[UninstallRun]
Filename: "{cmd}"; Parameters: "/C taskkill /IM Kontools.exe /F"; Flags: runhidden; RunOnceId: "StopKontools"

[Code]
function ChromeInstalled(): Boolean;
begin
  Result :=
    FileExists(ExpandConstant('{commonpf64}\Google\Chrome\Application\chrome.exe')) or
    FileExists(ExpandConstant('{commonpf32}\Google\Chrome\Application\chrome.exe')) or
    FileExists(ExpandConstant('{localappdata}\Google\Chrome\Application\chrome.exe'));
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
begin
  // Saat update diam-diam, Chrome sudah pasti terpasang (aplikasi lama memakainya): jangan tanya.
  if (CurStep = ssPostInstall) and (not WizardSilent()) and (not ChromeInstalled()) then
  begin
    if MsgBox('Kontools membutuhkan Google Chrome, dan Chrome belum terpasang di komputer ini.' + #13#10 +
              'Pasang Google Chrome sekarang? (butuh internet)', mbConfirmation, MB_YESNO) = IDYES then
    begin
      if not Exec('winget', 'install -e --id Google.Chrome --accept-package-agreements --accept-source-agreements',
                  '', SW_SHOW, ewWaitUntilTerminated, ResultCode) or (ResultCode <> 0) then
        MsgBox('Chrome gagal dipasang otomatis. Silakan pasang dari https://www.google.com/chrome/ lalu buka Kontools.',
               mbInformation, MB_OK);
    end;
  end;
end;
