@echo off
rem Builds CorksUOAMBridge.exe (the bridge's window, with Python built in) into this folder.
rem Needs Python 3.8+; PyInstaller is installed into a build folder of its own, not your Python.
rem The folder is kept out of %TEMP%, where Windows' cleanup can delete parts of it.
setlocal
set "HERE=%~dp0"
set "WORK=%LOCALAPPDATA%\CorksUOAMBridgeBuild"
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")

rem Set up (again) unless PyInstaller is there and works
"%WORK%\venv\Scripts\python.exe" -c "import PyInstaller" >nul 2>nul && goto build
echo Setting up PyInstaller in %WORK% ...
if exist "%WORK%\venv" rmdir /s /q "%WORK%\venv"
%PY% -m venv "%WORK%\venv" || goto failed
"%WORK%\venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q pyinstaller || goto failed

:build

rem The bridge's window (uoam_bridge_gui.py); the console version stays a script
"%WORK%\venv\Scripts\python.exe" -m PyInstaller --onefile --windowed --name CorksUOAMBridge ^
    --distpath "%HERE%." --workpath "%WORK%\work" --specpath "%WORK%" --paths "%HERE%." ^
    --noconfirm --log-level WARN "%HERE%uoam_bridge_gui.py" || goto failed
if exist "%HERE%__pycache__" rmdir /s /q "%HERE%__pycache__"
echo.
echo Built %HERE%CorksUOAMBridge.exe
pause
exit /b 0

:failed
echo.
echo The build failed.
pause
exit /b 1
