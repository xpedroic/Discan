@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"

REM ======================================================================
REM  Si al ejecutar esto dice que "python" no se reconoce, o que la
REM  version es menor que 3.10, pon aqui la ruta completa entre comillas.
REM  Ejemplo:
REM  set "PY=C:\Users\TU_USUARIO\AppData\Local\Programs\Python\Python312\python.exe"
REM ======================================================================
REM  Por defecto se usa el lanzador "py", que viene con Python de python.org.
set "PY=py"

set "NOMBRE=Discan"
set "AUTOR=Discan"

echo.
echo   AVISO: entre el entorno, PyInstaller y el resultado, esta carpeta
echo   va a ocupar cerca de 1 GB. Si vas justo de espacio en esta unidad,
echo   mueve la carpeta del proyecto a otra antes de seguir.
echo.
echo == 1/4  Comprobando Python ==========================================
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" 2>nul
if errorlevel 1 (
    echo   ERROR: Python no encontrado o anterior a 3.10.
    echo   Edita la linea "set PY=" de este archivo con la ruta correcta.
    goto fin
)
for /f "delims=" %%v in ('%PY% -c "import sys;print(sys.version.split()[0])"') do set "PYVER=%%v"
echo   Python !PYVER! correcto.

echo.
echo == 2/4  Entorno aislado y dependencias ==============================
for /f "delims=" %%v in ('%PY% -c "import re;print(re.search(r'^VERSION = .(.*?).$', open('app.py',encoding='utf-8').read(), re.M).group(1))"') do set "VERSION=%%v"
if "!VERSION!"=="" ( echo   ERROR: no se pudo leer VERSION de app.py & goto fin )
echo   Version !VERSION! (definida en app.py)

REM Todo se instala en una carpeta .venv dentro del proyecto. Asi no se
REM tocan los paquetes del Python del sistema y no se rompe nada de lo que
REM ya tengas instalado.
set "VENV=%~dp0.venv"
set "PYV=!VENV!\Scripts\python.exe"

if not exist "!PYV!" (
    echo   Creando entorno aislado en .venv ...
    %PY% -m venv "!VENV!"
)
if not exist "!PYV!" (
    echo.
    echo   ERROR: el entorno no se creo. El interprete que has puesto en
    echo   "set PY=" no puede crear entornos virtuales.
    echo   Suele pasar con el Python de la Microsoft Store.
    echo   Instala Python 3.12 desde python.org y apunta ahi la linea PY.
    goto fin
)

REM Algunos Python no dejan pip dentro del entorno. Se comprueba aparte
REM porque el mensaje de error de pip es mucho mas claro que el de importar.
"!PYV!" -m pip --version >nul 2>&1
if errorlevel 1 (
    echo   El entorno se creo sin pip. Intentando repararlo...
    "!PYV!" -m ensurepip --upgrade
    "!PYV!" -m pip --version >nul 2>&1
    if errorlevel 1 (
        echo.
        echo   ERROR: no hay pip en el entorno y no se puede reparar.
        echo   Borra la carpeta .venv e instala Python desde python.org.
        goto fin
    )
)

echo   Instalando dependencias. La primera vez tarda varios minutos.
echo   ------------------------------------------------------------------
"!PYV!" -m pip install --upgrade pip --disable-pip-version-check
"!PYV!" -m pip install -r requirements.txt --disable-pip-version-check
echo   ------------------------------------------------------------------

"!PYV!" -c "import flet_cli" 2>nul
if errorlevel 1 (
    echo   ERROR: flet-cli no quedo instalado. Mira los mensajes de arriba.
    echo   Suele arreglarse borrando la carpeta .venv y repitiendo.
    goto fin
)
"!PYV!" -c "import PyInstaller" 2>nul
if errorlevel 1 (
    echo   ERROR: PyInstaller no quedo instalado. Mira los mensajes de arriba.
    echo   Suele arreglarse borrando la carpeta .venv y repitiendo.
    goto fin
)
echo   Entorno listo.

echo.
echo == 3/4  Empaquetando el ejecutable =================================
echo   Esto tarda varios minutos la primera vez.
if exist "dist\%NOMBRE%" rmdir /s /q "dist\%NOMBRE%"
"!PYV!" -m flet_cli.cli pack app.py ^
    --name %NOMBRE% ^
    --onedir ^
    --uac-admin ^
    --product-name "%NOMBRE%" ^
    --product-version "!VERSION!" ^
    --file-version "!VERSION!" ^
    --file-description "Analizador de espacio en disco" ^
    --company-name "%AUTOR%" ^
    --yes
if errorlevel 1 ( echo   ERROR al empaquetar. & goto fin )
if not exist "dist\%NOMBRE%\%NOMBRE%.exe" (
    echo   ERROR: no se genero dist\%NOMBRE%\%NOMBRE%.exe
    goto fin
)
echo   Listo: dist\%NOMBRE%\%NOMBRE%.exe

echo.
echo == Paquete para compartir ==========================================
REM Un .zip con el programa ya construido y los scripts de instalacion.
REM Es lo que se sube a las Releases de GitHub: quien lo descargue no
REM necesita Python ni nada, solo descomprimir y ejecutar instalar.bat.
set "PAQ=%NOMBRE%-!VERSION!-windows"
if exist "publicar\!PAQ!" rmdir /s /q "publicar\!PAQ!"
if exist "publicar\!PAQ!.zip" del /q "publicar\!PAQ!.zip"
robocopy "dist\%NOMBRE%" "publicar\!PAQ!\dist\%NOMBRE%" /E /NFL /NDL /NJH /NJS /NP >nul
copy /y instalar.bat "publicar\!PAQ!\" >nul
copy /y desinstalar.bat "publicar\!PAQ!\" >nul
copy /y INSTRUCCIONES.md "publicar\!PAQ!\" >nul
if exist LICENSE copy /y LICENSE "publicar\!PAQ!\LICENSE.txt" >nul
(
  echo %NOMBRE% !VERSION!
  echo.
  echo 1. Descomprime el .zip entero. Desde dentro del .zip no funciona.
  echo 2. Doble clic en instalar.bat y acepta el permiso de administrador.
  echo 3. Pulsa Enter para aceptar la carpeta propuesta, o escribe otra.
  echo 4. Abre %NOMBRE% desde el acceso directo del escritorio.
  echo.
  echo Si Windows muestra "Windows protegio tu PC", pulsa
  echo "Mas informacion" y despues "Ejecutar de todas formas".
  echo Sale porque el programa no esta firmado digitalmente.
  echo.
  echo Para desinstalarlo: Configuracion ^> Aplicaciones ^> %NOMBRE%.
) > "publicar\!PAQ!\LEEME.txt"
powershell -NoProfile -Command "Compress-Archive -Path 'publicar\!PAQ!\*' -DestinationPath 'publicar\!PAQ!.zip' -Force"
if exist "publicar\!PAQ!.zip" (
    rmdir /s /q "publicar\!PAQ!"
    echo   Listo: publicar\!PAQ!.zip
    echo   Ese es el archivo que se sube a las Releases de GitHub.
) else (
    echo   AVISO: no se pudo crear el .zip. El programa si esta en dist\%NOMBRE%
)

echo.
echo == 4/4  Instalador con un solo archivo (opcional) ===================
set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "!ISCC!" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist "!ISCC!" (
    echo   Inno Setup no esta instalado. No pasa nada, me salto este paso.
    echo.
    echo   El programa ya esta construido. Para instalarlo:
    echo      ejecuta  instalar.bat
    echo   Hace lo mismo sin necesidad de ningun programa extra.
    goto fin
)
"!ISCC!" /DVersion=!VERSION! instalador.iss
if errorlevel 1 ( echo   ERROR al generar el instalador. & goto fin )
echo.
echo   HECHO. Instalador en: instalador\%NOMBRE%-!VERSION!-instalador.exe

:fin
echo.
pause
