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
REM  Red de seguridad. Este script borra su propia carpeta de forma
REM  recursiva, elevado y sin papelera. Si alguien lo ejecuta desde el
REM  Escritorio, desde la raiz de una unidad o desde la carpeta del
REM  proyecto, se llevaria por delante todo lo que haya alli. Antes de
REM  tocar nada comprobamos que esto es de verdad una instalacion.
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
echo Se va a borrar por completo esta carpeta:
echo   %DESTINO%
echo.

set "RESP="
set /p "RESP=Escribe S para continuar: "
if /i not "!RESP!"=="S" (
    echo Cancelado. No se ha tocado nada.
    pause
    exit /b
)

echo.
echo Quitando accesos directos...
powershell -NoProfile -Command ^
  "$d=[Environment]::GetFolderPath('Desktop');" ^
  "Remove-Item (Join-Path $d '%NOMBRE%.lnk') -ErrorAction SilentlyContinue;" ^
  "$m=Join-Path $env:ProgramData 'Microsoft\Windows\Start Menu\Programs';" ^
  "Remove-Item (Join-Path $m '%NOMBRE%.lnk') -ErrorAction SilentlyContinue"

echo Quitando el registro de aplicaciones...
reg delete "HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\%NOMBRE%" /f >nul 2>&1

echo Borrando la carpeta del programa...
REM ======================================================================
REM  Este archivo vive dentro de la carpeta que hay que borrar, asi que la
REM  orden se lanza en una ventana aparte que espera a que esto termine.
REM
REM  El "cd /d" del principio es imprescindible: un proceso no puede
REM  borrar el directorio en el que esta situado, y la ventana hija hereda
REM  el directorio actual de esta. Sin el, rmdir vaciaba el contenido pero
REM  dejaba la carpeta y el propio desinstalar.bat ahi plantados.
REM
REM  La espera del hijo (6 s) tiene que ser mayor que lo que le queda de
REM  vida a esta ventana (2 s), por el mismo motivo.
REM ======================================================================
start "" /min cmd /c "cd /d ""%SystemRoot%"" & timeout /t 6 >nul & rmdir /s /q ""%DESTINO%"""

echo.
echo ============================================
echo   %NOMBRE% desinstalado
echo ============================================
echo.
echo   La carpeta se borra en unos segundos, cuando esta ventana se cierre.
echo   Si pasado medio minuto sigue ahi, borrala a mano: significa que algun
echo   archivo estaba abierto.
echo.
echo   Los archivos que moviste con el programa siguen donde los dejaste.
echo   El registro de actividad se conserva en:
echo     %LOCALAPPDATA%\Discan\actividad.jsonl
echo.
timeout /t 2 >nul
exit /b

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
