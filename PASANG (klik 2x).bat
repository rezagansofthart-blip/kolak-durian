@echo off
setlocal EnableDelayedExpansion
title Kontools - Pemasangan
cd /d "%~dp0"
echo.
echo  =====================================================
echo    Kontools - Pemasangan (sekali saja)
echo  =====================================================
echo.

rem ---------- 1. Cari Python ----------
set "PY="
where py >nul 2>nul && (py -3 -c "import sys" >nul 2>nul && set "PY=py -3")
if not defined PY (
  where python >nul 2>nul && (python -c "import sys; assert sys.version_info>=(3,9)" >nul 2>nul && set "PY=python")
)
if not defined PY (
  for %%V in (313 312 311 310) do (
    if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" if not defined PY set "PY="%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe""
  )
)
if not defined PY (
  echo  [1/4] Python belum ada. Memasang Python otomatis...
  where winget >nul 2>nul
  if errorlevel 1 (
    echo.
    echo  Tidak bisa memasang Python otomatis di komputer ini.
    echo  Silakan pasang Python dari https://www.python.org/downloads/
    echo  PENTING: centang "Add python.exe to PATH" saat memasang.
    echo  Setelah itu klik 2x file ini lagi.
    start "" https://www.python.org/downloads/
    pause
    exit /b 1
  )
  winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
  if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe""
)
if not defined PY (
  echo  Python gagal dipasang. Tutup jendela ini, lalu klik 2x file ini sekali lagi.
  pause
  exit /b 1
)
echo  [1/4] Python siap.

rem ---------- 2. Cek Google Chrome ----------
set "CHROME_OK="
if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" set CHROME_OK=1
if exist "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" set CHROME_OK=1
if exist "%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe" set CHROME_OK=1
if not defined CHROME_OK (
  echo  [2/4] Google Chrome tidak ditemukan. Memasang Chrome...
  winget install -e --id Google.Chrome --accept-package-agreements --accept-source-agreements
) else (
  echo  [2/4] Google Chrome ditemukan.
)

rem ---------- 3. Lingkungan Python + paket ----------
echo  [3/4] Menyiapkan aplikasi (butuh internet, 1-3 menit)...
if not exist ".venv\Scripts\python.exe" (
  %PY% -m venv .venv
  if errorlevel 1 ( echo  Gagal membuat lingkungan Python. & pause & exit /b 1 )
)
".venv\Scripts\python.exe" -m pip install --upgrade pip -q
".venv\Scripts\python.exe" -m pip install -r requirements.txt -q
if errorlevel 1 ( echo  Gagal memasang paket. Cek koneksi internet lalu coba lagi. & pause & exit /b 1 )

rem ---------- 4. Ikon di Desktop & Start Menu ----------
if exist "Buka NEXABOT.vbs" del /q "Buka NEXABOT.vbs"
echo  [4/4] Membuat ikon "Kontools" di Desktop...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ws = New-Object -ComObject WScript.Shell;" ^
  "$dir = (Resolve-Path '.').Path;" ^
  "foreach ($p in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {" ^
  "  Remove-Item -ErrorAction SilentlyContinue (Join-Path $p 'NEXABOT Flow Studio.lnk');" ^
  "  $s = $ws.CreateShortcut((Join-Path $p 'Kontools.lnk'));" ^
  "  $s.TargetPath = (Join-Path $dir '.venv\Scripts\pythonw.exe');" ^
  "  $s.Arguments = '-m app';" ^
  "  $s.WorkingDirectory = $dir;" ^
  "  $s.IconLocation = (Join-Path $dir 'static\icon.ico');" ^
  "  $s.Description = 'Kontools';" ^
  "  $s.Save() }"

echo.
echo  =====================================================
echo    SELESAI! Mulai sekarang cukup klik 2x ikon
echo    "Kontools" di Desktop.
echo  =====================================================
echo.
echo  Membuka aplikasi...
start "" ".venv\Scripts\pythonw.exe" -m app
timeout /t 4 >nul
exit /b 0
