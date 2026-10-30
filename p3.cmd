@echo off
REM Wrapper so p3.ps1 runs without changing the PowerShell execution policy.
REM Usage: p3 up ^| mock ^| test ^| status ^| logs ^| open ^| down ^| reset ^| unittest ^| bundle
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0p3.ps1" %*
exit /b %ERRORLEVEL%
