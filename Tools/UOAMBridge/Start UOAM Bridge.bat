@echo off
title Corks' UOAM Bridge
rem Runs the bridge from this folder. With no arguments it opens the bridge's
rem window; with arguments (e.g. --direct, --verbose) it runs in this console.
where py >nul 2>nul
set "HAVE_PY=%errorlevel%"
if "%~1"=="" (
    if %HAVE_PY%==0 (
        start "" pyw "%~dp0uoam_bridge_gui.py"
    ) else (
        start "" pythonw "%~dp0uoam_bridge_gui.py"
    )
    exit /b 0
)
if %HAVE_PY%==0 (
    py "%~dp0uoam_bridge.py" %*
) else (
    python "%~dp0uoam_bridge.py" %*
)
echo.
echo The bridge has stopped.
pause
