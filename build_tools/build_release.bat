@echo off
setlocal
pushd "%~dp0.." || exit /b 1

rem Explicit paths take priority over the active and local environments.
if not defined SWXML_PYTHON if defined VIRTUAL_ENV set "SWXML_PYTHON=%VIRTUAL_ENV%\Scripts\python.exe"
if not defined SWXML_PYTHON if exist ".venv\Scripts\python.exe" set "SWXML_PYTHON=.venv\Scripts\python.exe"
if not defined SWXML_PYTHON for /d %%D in (.qtcreator\*venv) do if exist "%%D\Scripts\python.exe" set "SWXML_PYTHON=%%D\Scripts\python.exe"
if not defined SWXML_PYTHON set "SWXML_PYTHON=python"

if not defined ISCC if exist "build\InnoSetup\ISCC.exe" set "ISCC=build\InnoSetup\ISCC.exe"
for %%D in ("%LOCALAPPDATA%\Programs" "%ProgramFiles%" "%ProgramFiles(x86)%") do (
    if not defined ISCC if exist "%%~D\Inno Setup 7\ISCC.exe" set "ISCC=%%~D\Inno Setup 7\ISCC.exe"
)
if not defined ISCC for %%I in (ISCC.exe) do set "ISCC=%%~$PATH:I"
if not exist "%ISCC%" (
    echo Inno Setup 7 is required. Set ISCC to the full path to ISCC.exe.
    goto failed
)

set "PYINSTALLER_CONFIG_DIR=%CD%\build\pyinstaller-cache"
echo [1/3] Building SW XML Editor...
"%SWXML_PYTHON%" -m PyInstaller --noconfirm --distpath dist --workpath build build_tools\application.spec || goto failed
echo [2/3] Rendering setup artwork and icons...
"%SWXML_PYTHON%" build_tools\branding.py || goto failed
echo [3/3] Creating the Windows installer...
"%ISCC%" build_tools\installer.iss || goto failed
popd
exit /b 0

:failed
echo Release build failed. See the error above.
popd
exit /b 1
