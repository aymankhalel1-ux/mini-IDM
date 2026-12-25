@echo off
REM ============================================================
REM  Build MiniIDM.exe — ملف exe واحد فيه كل شيء (زي IDM)
REM  شغّل الملف ده على جهاز ويندوز، في نفس المجلد اللي فيه
REM  downloader.py و downloader.spec
REM
REM  اللي بيعمله:
REM    1) يثبّت PyInstaller والمكتبات (مرة واحدة)
REM    2) يلاقي ffmpeg على الجهاز ويحطه جنب البرنامج
REM       عشان يتضمّن جوه الـ exe
REM    3) يبني dist\MiniIDM.exe — ملف واحد يشتغل على أي
REM       جهاز ويندوز من غير Python ولا pip ولا ffmpeg
REM
REM  ملحوظة: بناء الـ exe لازم يتم على ويندوز، مينفعش
REM  يتبني من لينكس أو من الموبايل.
REM ============================================================
cd /d %~dp0

echo ============================================
echo  Step 1: Checking Python...
echo ============================================
py --version
if errorlevel 1 (
  echo.
  echo Python is NOT installed, or NOT added to PATH.
  echo Install Python from python.org, tick "Add python.exe to PATH",
  echo then run this file again.
  pause
  exit /b 1
)

echo.
echo ============================================
echo  Step 2: Installing PyInstaller + libraries...
echo ============================================
py -m pip install --upgrade pyinstaller
py -m pip install --upgrade -r "%~dp0requirements.txt"
if errorlevel 1 (
  echo.
  echo pip could not install the packages.
  echo Tell Noni and she will send you the installer files.
  pause
  exit /b 1
)

echo.
echo ============================================
echo  Step 3: Finding ffmpeg to bundle inside the exe...
echo ============================================
set "FFMPEG_EXE="
for /f "delims=" %%F in ('where ffmpeg 2^>nul') do set "FFMPEG_EXE=%%F"
if not defined FFMPEG_EXE (
  for /d %%D in ("%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg_*") do (
    for /f "delims=" %%F in ('dir /b /s "%%D\ffmpeg.exe" 2^>nul') do set "FFMPEG_EXE=%%F"
  )
)
if defined FFMPEG_EXE (
  echo Found ffmpeg: %FFMPEG_EXE%
  echo Copying it next to the program so it gets packed INSIDE the exe...
  copy /y "%FFMPEG_EXE%" "%~dp0ffmpeg.exe" >nul
) else (
  echo WARNING: ffmpeg not found on this computer.
  echo The exe will still be built, but YouTube downloads will
  echo need ffmpeg installed on the computer that runs it.
  echo To make it fully standalone, install ffmpeg first with:
  echo   winget install Gyan.FFmpeg
  echo then run this file again.
  echo.
  pause
)

echo.
echo ============================================
echo  Step 4: Building MiniIDM.exe (takes a few minutes)...
echo ============================================
py -m PyInstaller --noconfirm --clean downloader.spec
if errorlevel 1 (
  echo.
  echo Build failed - copy the last error lines and send them to Noni.
  pause
  exit /b 1
)

echo.
echo ============================================
echo  Done! Your file is here:
echo  dist\MiniIDM.exe
echo.
echo  Copy it anywhere and double-click it - no Python,
echo  no pip, no ffmpeg install needed on that computer.
echo  If Windows warns about an unknown publisher, click
echo  "More info" then "Run anyway" - normal for a homemade exe.
echo.
echo  To make a real installer (Setup.exe like IDM):
echo  install Inno Setup (free), open installer.iss and
echo  press Compile - the installer appears in "installer".
echo ============================================
pause

