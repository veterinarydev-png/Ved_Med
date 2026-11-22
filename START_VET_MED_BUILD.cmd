@echo off
setlocal
cd /d "%~dp0"
echo ==============================================
echo Vet med - Windows desktop installer builder
echo ==============================================
echo.
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0BUILD_VET_MED_ONE_CLICK.ps1" %*
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" (
  echo.
  echo [FAILED] Vet med build exited with code %RESULT%.
  echo Review the messages above. Do not use an old installer as a new release.
  pause
  exit /b %RESULT%
)
echo.
echo [SUCCESS] The Vet med installer is in:
echo apps\desktop\src-tauri\target\release\bundle\nsis
pause
exit /b 0
