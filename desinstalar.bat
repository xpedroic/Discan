@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

set "NOMBRE=Discan"
set "DESTINO=%~dp0"
if "%DESTINO:~-1%"=="\" set "DESTINO=%DESTINO:~0,-1%"

REM ---- Pedir permisos de administrador si no los tenemos --------------
net session >nul 2>&1
if errorlevel 1 (
    echo Hace falta permiso de administrador. Acepta el aviso de Windows.
    powershell -NoProfile -Command "try { Start-Process -FilePath '%~f0' -Verb RunAs } catch { Write-Host 'Permiso denegado. No se ha desinstalado nada.' ; Start-Sleep 3 }"
    exit /b
)

REM ======================================================================
REM  Red de seguridad. Este script borra elevado y sin papelera, asi que
REM  antes de tocar nada comprobamos que esto es de verdad una instalacion.
REM  Y aun asi NUNCA borra la carpeta entera, solo los archivos que puso
REM  instalar.bat: la 1.3.0 dejaba instalar en una carpeta compartida.
REM ======================================================================

if "%DESTINO:~-1%"==":" goto noEsInstalacion

if not exist "%DESTINO%\%NOMBRE%.exe" goto noEsInstalacion

if exist "%DESTINO%\construir.bat" (
    echo.
    echo   Esta es la carpeta del proyecto, no una instalacion.
    echo   Aqui estan el codigo fuente y el entorno .venv.
    echo   No se toca nada.
    echo.
    pause
    exit /b 1
)

echo.
echo ============================================
echo   Desinstalador de %NOMBRE%
echo ============================================
echo.
echo Se va a quitar %NOMBRE% de esta carpeta:
echo   %DESTINO%
echo.
echo Solo se borra lo que puso el instalador. Si guardaste ahi algo tuyo,
echo se queda donde esta.
echo.

tasklist /fi "imagename eq %NOMBRE%.exe" 2>nul | find /i "%NOMBRE%.exe" >nul
if not errorlevel 1 (
    echo ERROR: %NOMBRE% esta abierto. Cierralo y vuelve a intentarlo.
    pause
    exit /b 1
)

set "RESP="
set /p "RESP=Escribe S para continuar: "
if /i not "!RESP!"=="S" (
    echo Cancelado. No se ha tocado nada.
    pause
    exit /b
)

echo.
echo Borrando el programa...
REM  El "cd" es imprescindible: un proceso no puede borrar la carpeta en la
REM  que esta situado.
cd /d "%SystemRoot%"
REM  El .exe va el ultimo: si algo falla antes, se puede volver a ejecutar
REM  este desinstalador, que exige que el .exe siga ahi.
if exist "%DESTINO%\_internal" rmdir /s /q "%DESTINO%\_internal"
if exist "%DESTINO%\_internal" goto noSePudo
if exist "%DESTINO%\INSTRUCCIONES.md" del /f /q "%DESTINO%\INSTRUCCIONES.md"
del /f /q "%DESTINO%\%NOMBRE%.exe"
if exist "%DESTINO%\%NOMBRE%.exe" goto noSePudo

REM  Los accesos directos y el registro son comunes: si hay otra copia
REM  instalada en otra carpeta, son suyos y no se tocan.
set "CLAVE=HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\%NOMBRE%"
set "REGISTRADA="
for /f "tokens=1,2,*" %%a in ('reg query "%CLAVE%" /v InstallLocation 2^>nul') do if /i "%%a"=="InstallLocation" set "REGISTRADA=%%c"
if not defined REGISTRADA goto quitarRegistro
if /i "!REGISTRADA!"=="%DESTINO%" goto quitarRegistro
echo Hay otra copia instalada en !REGISTRADA!
echo Se conservan sus accesos directos y su registro.
goto carpeta

:quitarRegistro
echo Quitando accesos directos...
powershell -NoProfile -Command ^
  "$d=[Environment]::GetFolderPath('Desktop');" ^
  "Remove-Item (Join-Path $d '%NOMBRE%.lnk') -ErrorAction SilentlyContinue;" ^
  "$m=Join-Path $env:ProgramData 'Microsoft\Windows\Start Menu\Programs';" ^
  "Remove-Item (Join-Path $m '%NOMBRE%.lnk') -ErrorAction SilentlyContinue"
echo Quitando el registro de aplicaciones...
reg delete "%CLAVE%" /f >nul 2>&1

:carpeta
set "QUEDA="
for /f "delims=" %%f in ('dir /b /a "%DESTINO%" 2^>nul') do if /i not "%%f"=="desinstalar.bat" set "QUEDA=1"

echo.
echo ============================================
echo   %NOMBRE% desinstalado
echo ============================================
echo.
if defined QUEDA (
    echo   La carpeta se conserva porque contiene archivos que no son de
    echo   %NOMBRE%. No se ha tocado ninguno.
) else (
    echo   La carpeta se borra al cerrarse esta ventana, en unos segundos.
)
echo.
echo   Los archivos que moviste con el programa siguen donde los dejaste.
echo   El registro de actividad se conserva en:
echo     %LOCALAPPDATA%\Discan\actividad.jsonl
echo.
timeout /t 6 >nul

REM ======================================================================
REM  Falta este mismo archivo. "(goto)" sin etiqueta da por terminado el
REM  script, pero cmd ejecuta igualmente lo que queda de la linea, que ya
REM  tiene leida: por eso va todo en una sola y tiene que ser la ultima.
REM  El rmdir va sin /s a proposito: solo quita la carpeta si esta vacia.
REM ======================================================================
(goto) 2>nul & del /f /q "%DESTINO%\desinstalar.bat" & rmdir "%DESTINO%" 2>nul
exit /b

:noSePudo
echo.
echo   ERROR: no se pudieron borrar todos los archivos de %NOMBRE%.
echo   Seguramente alguno esta en uso. Reinicia el ordenador y vuelve a
echo   ejecutar este desinstalador.
echo.
pause
exit /b 1

:noEsInstalacion
echo.
echo   ERROR: esta carpeta no es una instalacion de %NOMBRE%.
echo.
echo     %DESTINO%
echo.
echo   No se encuentra %NOMBRE%.exe aqui dentro, asi que no se borra nada.
echo   Este archivo esta pensado para ejecutarse desde la carpeta donde
echo   instalar.bat dejo el programa, o desde Configuracion ^> Aplicaciones.
echo.
pause
exit /b 1
