@echo off
setlocal
cd /d "%~dp0"
title MINI-SOC // WINDOWS SECURITY CONSOLE
color 0B
mode con: cols=92 lines=38 >nul 2>nul

echo.
echo  ================================================================
echo   __  __ ___ _   _ ___       ____   ___   ____
echo  ^|  \/  ^|_ _^| \ ^| ^|_ _^|     / ___^| / _ \ / ___^|
echo  ^| ^|\/^| ^| ^| ^|  \^| ^| ^|_____^| ^|    ^| ^| ^| ^| ^|    
echo  ^| ^|  ^| ^| ^| ^| ^|\  ^| ^|_____^| ^|___ ^| ^|_^| ^| ^|___
echo  ^|_^|  ^|_^|___^|_^| \_^|___^|      \____^|\___/ \____^|
echo.
echo   WINDOWS SECURITY OPERATIONS CENTER
echo   AUTOMATIC INSTALLER  //  PYTHON + MINI-SOC
echo  ================================================================
echo.
echo   [INFO] Preparing your Mini-SOC environment...
echo   [INFO] Keep this window open until the setup reports DONE.
echo.

where powershell.exe >nul 2>nul
if errorlevel 1 (
    color 0C
    echo   [FAIL] Windows PowerShell was not found.
    echo   This installer requires Windows 10 or later.
    pause
    exit /b 2
)

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\bootstrap_windows.ps1"
set "RESULT=%ERRORLEVEL%"

echo.
if not "%RESULT%"=="0" (
    color 0C
    echo  ================================================================
    echo   [FAIL] Setup or automated checks failed. Exit code: %RESULT%
    echo   Review the error details above. No success is reported.
    echo  ================================================================
    pause
    exit /b %RESULT%
)

color 0A
echo  ================================================================
echo   [DONE] MINI-SOC INSTALLED SUCCESSFULLY
echo   Dashboard: http://127.0.0.1:8501
echo   Autostart: enabled for your Windows user
echo  ================================================================
echo.
pause
exit /b 0
