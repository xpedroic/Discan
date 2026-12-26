@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"

set "NOMBRE=Discan"
set "ORIGEN=%~dp0dist\%NOMBRE%"
if "%ORIGEN:~-1%"=="\" set "ORIGEN=%ORIGEN:~0,-1%"

REM ---- Pedir permisos de administrador si no los tenemos --------------
net session >nul 2>&1
if errorlevel 1 (
    echo Hace falta permiso de administrador. Acepta el aviso de Windows.
    powershell -NoProfile -Command "try { Start-Process -FilePath '%~f0' -Verb RunAs } catch { Write-Host 'Permiso denegado. No se ha instalado nada.' ; Start-Sleep 3 }"
    exit /b
)

echo.
echo ============================================
echo   Instalador de %NOMBRE%
echo ============================================
echo.

if not exist "%ORIGEN%\%NOMBRE%.exe" (
    echo ERROR: no encuentro "%ORIGEN%\%NOMBRE%.exe"
    echo.
    echo Si lo has descargado: descomprime el .zip entero y ejecuta
    echo instalar.bat desde la carpeta descomprimida, no desde dentro del .zip.
    echo Si tienes el codigo fuente: ejecuta antes construir.bat.
    goto fin
)

REM ---- El .exe no se puede sobrescribir si esta abierto ---------------
tasklist /fi "imagename eq %NOMBRE%.exe" 2>nul | find /i "%NOMBRE%.exe" >nul
if not errorlevel 1 (
    echo ERROR: %NOMBRE% esta abierto ahora mismo.
    echo Cierralo y vuelve a ejecutar este instalador: Windows no deja
    echo sobrescribir un ejecutable en uso y la copia quedaria a medias.
    goto fin
)

REM ---- Version leida del propio ejecutable ----------------------------
set "VERSION=0.0.0"
for /f "delims=" %%v in ('powershell -NoProfile -Command "(Get-Item '%ORIGEN%\%NOMBRE%.exe').VersionInfo.ProductVersion" 2^>nul') do set "VERSION=%%v"

REM ---- Donde instalar -------------------------------------------------
REM  Por defecto, el sitio estandar de Windows. Si en C: queda poco hueco
REM  se propone la unidad fija con mas espacio libre, que es lo que suele
REM  hacer falta en el ordenador donde uno instala un limpiador de disco.
set "DESTINO=%ProgramFiles%\%NOMBRE%"
for /f "delims=" %%l in ('powershell -NoProfile -Command ^
  "$c=Get-PSDrive -PSProvider FileSystem ^| Where-Object { $_.Name -eq 'C' };" ^
  "if ($c -and $c.Free -lt 2GB) {" ^
  "  $d=Get-PSDrive -PSProvider FileSystem ^| Where-Object { $_.Free -ne $null -and $_.Name -ne 'C' } ^| Sort-Object Free -Descending ^| Select-Object -First 1;" ^
  "  if ($d) { Write-Output ($d.Name + ':\%NOMBRE%') } }" 2^>nul') do set "DESTINO=%%l"

echo Carpeta de instalacion propuesta: !DESTINO!
set "RESP="
set /p "RESP=Pulsa Enter para aceptar, o escribe otra ruta: "
if not "!RESP!"=="" set "DESTINO=!RESP!"
echo.

REM ---- El programa va siempre en una carpeta propia --------------------
REM  La copia de mas abajo borra del destino todo lo que no sea Discan. Si
REM  alguien escribe D:\Juegos hay que instalar en D:\Juegos\Discan, nunca
REM  encima de sus juegos.
set "DESTINO=!DESTINO:"=!"
for %%i in ("%DESTINO%\.") do set "DESTINO=%%~fi"
if "!DESTINO:~-1!"=="\" set "DESTINO=!DESTINO:~0,-1!"
for %%i in ("%DESTINO%") do set "HOJA=%%~nxi"
if /i not "!HOJA!"=="%NOMBRE%" set "DESTINO=!DESTINO!\%NOMBRE%"
echo Se instalara en: !DESTINO!
echo.

REM ---- Nunca instalar encima de la carpeta del proyecto ----------------
if /i "!DESTINO!"=="%ORIGEN%" goto mismaCarpeta
if exist "!DESTINO!\construir.bat" goto mismaCarpeta
if exist "!DESTINO!\instalar.bat" goto mismaCarpeta

REM ---- Ni encima de una carpeta con cosas que no son de Discan ---------
if exist "!DESTINO!\%NOMBRE%.exe" goto destinoValido
set "OCUPADA="
for /f "delims=" %%f in ('dir /b /a "%DESTINO%" 2^>nul') do set "OCUPADA=1"
if defined OCUPADA goto carpetaAjena
:destinoValido

REM ---- Copiar ---------------------------------------------------------
REM  /MIR y no /E: con /E los archivos de una version anterior se quedaban
REM  mezclados con los nuevos. PyInstaller reparte decenas de .pyd y .dll
REM  en esa carpeta, y una mezcla de dos versiones da cuelgues al arrancar
REM  imposibles de diagnosticar. /MIR deja el destino identico al origen.
REM  desinstalar.bat e INSTRUCCIONES.md se copian despues, a proposito.
echo Copiando archivos a "!DESTINO!" ...
robocopy "%ORIGEN%" "!DESTINO!" /MIR /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 (
    echo ERROR al copiar. Comprueba que la ruta es valida y hay espacio.
    goto fin
)
if exist "%~dp0desinstalar.bat" copy /y "%~dp0desinstalar.bat" "!DESTINO!\" >nul
if exist "%~dp0INSTRUCCIONES.md" copy /y "%~dp0INSTRUCCIONES.md" "!DESTINO!\" >nul

REM ---- Accesos directos (escritorio y menu inicio) --------------------
echo Creando accesos directos...
powershell -NoProfile -Command ^
  "$e='!DESTINO!\%NOMBRE%.exe';" ^
  "$w=New-Object -ComObject WScript.Shell;" ^
  "$d=[Environment]::GetFolderPath('Desktop');" ^
  "$s=$w.CreateShortcut((Join-Path $d '%NOMBRE%.lnk'));" ^
  "$s.TargetPath=$e; $s.WorkingDirectory='!DESTINO!'; $s.Description='Analizador de espacio en disco'; $s.Save();" ^
  "$m=Join-Path $env:ProgramData 'Microsoft\Windows\Start Menu\Programs';" ^
  "$s2=$w.CreateShortcut((Join-Path $m '%NOMBRE%.lnk'));" ^
  "$s2.TargetPath=$e; $s2.WorkingDirectory='!DESTINO!'; $s2.Save()"

REM ---- Registrarlo en Configuracion > Aplicaciones --------------------
REM  Se rellenan tambien EstimatedSize e InstallDate: son justo los campos
REM  que el propio programa lee para estimar el tamano de lo instalado, y
REM  quedaba feo que Discan no se los diera a los demas.
echo Registrando en la lista de aplicaciones...
set "TAMKB=0"
for /f "delims=" %%t in ('powershell -NoProfile -Command ^
  "[int]((Get-ChildItem -LiteralPath '!DESTINO!' -Recurse -File ^| Measure-Object Length -Sum).Sum / 1KB)" 2^>nul') do set "TAMKB=%%t"
for /f "delims=" %%f in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd"') do set "HOY=%%f"

set "CLAVE=HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\%NOMBRE%"
reg add "%CLAVE%" /v DisplayName          /t REG_SZ /d "%NOMBRE%" /f >nul
reg add "%CLAVE%" /v DisplayVersion       /t REG_SZ /d "!VERSION!" /f >nul
reg add "%CLAVE%" /v Publisher            /t REG_SZ /d "Discan" /f >nul
reg add "%CLAVE%" /v InstallLocation      /t REG_SZ /d "!DESTINO!" /f >nul
reg add "%CLAVE%" /v InstallDate          /t REG_SZ /d "!HOY!" /f >nul
reg add "%CLAVE%" /v DisplayIcon          /t REG_SZ /d "!DESTINO!\%NOMBRE%.exe" /f >nul
reg add "%CLAVE%" /v UninstallString      /t REG_SZ /d "\"!DESTINO!\desinstalar.bat\"" /f >nul
reg add "%CLAVE%" /v EstimatedSize        /t REG_DWORD /d !TAMKB! /f >nul
reg add "%CLAVE%" /v NoModify             /t REG_DWORD /d 1 /f >nul
reg add "%CLAVE%" /v NoRepair             /t REG_DWORD /d 1 /f >nul

echo.
echo ============================================
echo   %NOMBRE% !VERSION! instalado correctamente
echo ============================================
echo.
echo   Carpeta:     !DESTINO!
echo   Escritorio:  acceso directo creado
echo   Desinstalar: Configuracion ^> Aplicaciones,
echo                o ejecuta desinstalar.bat de la carpeta instalada
echo.
goto fin

:mismaCarpeta
echo ERROR: el destino es la carpeta del proyecto o la descomprimida.
echo Elige otra ruta: instalar encima borraria los archivos originales.
goto fin

:carpetaAjena
echo ERROR: "!DESTINO!"
echo ya existe y contiene archivos que no son de una instalacion de %NOMBRE%.
echo Instalar ahi los borraria, asi que no se ha tocado nada.
echo Elige otra ruta, o vacia tu esa carpeta si no te hace falta.

:fin
echo.
pause
