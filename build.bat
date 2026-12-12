@echo off
setlocal
title Webcam-Cloner - Build
cd /d "%~dp0"
echo.
echo === Webcam-Cloner Build ===
echo Ordner: %CD%
echo.

REM --- Dateien pruefen ---
if not exist webcam_cloner.py goto missing_script
if not exist installer.iss goto missing_iss
if not exist THIRD_PARTY_LICENSES.txt goto missing_lic
if not exist LICENSE goto missing_lic
if not exist NOTICE goto missing_lic
if not exist webcam_cloner_plugin.py goto missing_plugin
if not exist plugin_lan_stream.py goto missing_plugin
if not exist unitycapture_sender.py goto missing_plugin
if not exist online_protocol.py goto missing_plugin
if not exist plugin_online_stream.py goto missing_plugin
if not exist assets\icon.ico goto missing_assets

REM --- Python finden ---
set PY=
where python >nul 2>&1 && set PY=python
if not defined PY where py >nul 2>&1 && set PY=py
if not defined PY goto nopython
echo Python: %PY%

REM --- Treiberdateien von Unity Capture holen, falls nicht vorhanden ---
if not exist driver mkdir driver
if not exist driver\UnityCaptureFilter64.dll powershell -NoProfile -Command "Invoke-WebRequest -UseBasicParsing 'https://raw.githubusercontent.com/schellingb/UnityCapture/3ed54c325e0ad71afcf4f246c07e5e17b3d7f2d2/Install/UnityCaptureFilter64.dll' -OutFile 'driver\UnityCaptureFilter64.dll'"
if not exist driver\UnityCaptureFilter32.dll powershell -NoProfile -Command "Invoke-WebRequest -UseBasicParsing 'https://raw.githubusercontent.com/schellingb/UnityCapture/3ed54c325e0ad71afcf4f246c07e5e17b3d7f2d2/Install/UnityCaptureFilter32.dll' -OutFile 'driver\UnityCaptureFilter32.dll'"
if not exist driver\UnityCaptureFilter64.dll goto nodriver
if not exist driver\UnityCaptureFilter32.dll goto nodriver
powershell -NoProfile -Command "if ((Get-FileHash 'driver\UnityCaptureFilter64.dll' -Algorithm SHA256).Hash.ToLower() -ne '72812f5363d8ecb45632253f8c8c888844b1b62e27616f3c8cc21064ccde25e5') { exit 1 }"
if errorlevel 1 goto badhash
powershell -NoProfile -Command "if ((Get-FileHash 'driver\UnityCaptureFilter32.dll' -Algorithm SHA256).Hash.ToLower() -ne 'aa3ebdf03dea7f3aab3dd7b724751f49ed71672256b57c6a19aa6809cabf30ba') { exit 1 }"
if errorlevel 1 goto badhash

REM --- Programm bauen ---
echo.
echo [1/2] Programm wird gebaut ...
%PY% -m pip install --upgrade pyinstaller opencv-python pygrabber pillow websockets spake2 pynacl
if errorlevel 1 goto fail
%PY% -m PyInstaller --noconfirm --clean --onedir --windowed --name WebcamCloner --icon assets\icon.ico --add-data "assets;assets" --collect-all pygrabber --collect-submodules websockets --collect-submodules spake2 --collect-all nacl --collect-submodules comtypes webcam_cloner.py
if errorlevel 1 goto fail
if not exist dist\WebcamCloner\WebcamCloner.exe goto fail

REM --- Installer bauen ---
echo.
echo [2/2] Installer wird gebaut ...
set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" goto noinno
"%ISCC%" installer.iss
if errorlevel 1 goto fail

echo.
echo FERTIG: %CD%\installer_output\WebcamCloner-Setup.exe
goto end

:missing_script
echo FEHLER: webcam_cloner.py liegt nicht in diesem Ordner.
goto end
:missing_iss
echo FEHLER: installer.iss liegt nicht in diesem Ordner.
goto end
:missing_plugin
echo FEHLER: Eine Programmdatei (webcam_cloner_plugin.py, plugin_lan_stream.py, plugin_online_stream.py, online_protocol.py oder unitycapture_sender.py) liegt nicht in diesem Ordner.
goto end
:missing_assets
echo FEHLER: Der Ordner assets mit icon.ico fehlt.
goto end
:missing_lic
echo FEHLER: LICENSE, NOTICE oder THIRD_PARTY_LICENSES.txt liegt nicht in diesem Ordner.
goto end
:nopython
echo FEHLER: Python wurde nicht gefunden. Von python.org installieren und "Add to PATH" anhaken.
goto end
:badhash
echo FEHLER: Die Pruefsumme einer Treiberdatei stimmt nicht mit der erwarteten Unity-Capture-Version ueberein.
echo Ordner driver loeschen und build.bat erneut starten, dann werden die Dateien neu geladen.
goto end
:nodriver
echo FEHLER: Treiberdateien fehlen. Entweder Internet pruefen oder UnityCaptureFilter32.dll und
echo UnityCaptureFilter64.dll aus dem Unity-Capture-Ordner Install nach driver\ kopieren.
goto end
:noinno
echo FEHLER: Inno Setup 6 nicht gefunden. Installieren von jrsoftware.org.
goto end
:fail
echo.
echo FEHLER: Der Build ist fehlgeschlagen. Meldung oben lesen.

:end
echo.
pause
