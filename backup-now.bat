@echo off
rem Copies the shop data to another drive (USB pen drive, or a folder that syncs to Google Drive / OneDrive).
rem Usage:  backup-now.bat "E:\Shop backup"
rem Run it at least once a week, and after a busy day.
if "%~1"=="" (
  echo Usage: backup-now.bat "E:\Shop backup"
  exit /b 1
)
set OUT=%~1\clarion-backup-%date:~-4%%date:~3,2%%date:~0,2%
mkdir "%OUT%" 2>nul
if not exist "%OUT%" (
  echo Cannot create the backup folder. Is the drive plugged in?
  exit /b 1
)
for /f "delims=" %%f in ('dir /b /o-d "%~dp0data\snapshots\*.db" 2^>nul') do (
  copy "%~dp0data\snapshots\%%f" "%OUT%\" >nul
  goto copied
)
echo WARNING: no database snapshot found yet
:copied
robocopy "%~dp0data\bill_copies" "%OUT%\bill_copies" /E >nul
robocopy "%~dp0data\deleted_copies" "%OUT%\deleted_copies" /E >nul
copy "%~dp0config.json" "%OUT%\" >nul 2>nul
echo Backup saved to: %OUT%
