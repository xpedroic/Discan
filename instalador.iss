; Instalador de Discan. Se compila solo desde construir.bat,
; que le pasa la version leida de app.py.

#define Nombre "Discan"
#ifndef Version
  #define Version "1.0.0"
#endif

[Setup]
; Este identificador es lo que permite que una instalacion nueva
; reconozca y sustituya a la anterior en lugar de duplicarla.
; No lo cambies nunca entre versiones.
AppId={{9F3C61A2-4D7E-4B8A-9E21-DA5B7C0F4E13}
AppName={#Nombre}
AppVersion={#Version}
AppVerName={#Nombre} {#Version}
AppPublisher=Discan
DefaultDirName={autopf}\{#Nombre}
DefaultGroupName={#Nombre}
UninstallDisplayName={#Nombre} {#Version}
UninstallDisplayIcon={app}\{#Nombre}.exe
OutputDir=instalador
OutputBaseFilename={#Nombre}-{#Version}-instalador
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
ArchitecturesInstallIn64BitMode=x64compatible
; Deja visible la pagina de carpeta: conviene poder elegir E:\ si C:\ va justo.
DisableDirPage=no
DisableProgramGroupPage=yes

[Languages]
; Si al compilar dice que no encuentra Spanish.isl, borra estas dos lineas.
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "Crear un acceso directo en el escritorio"; GroupDescription: "Accesos directos:"

[Files]
Source: "dist\{#Nombre}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "INSTRUCCIONES.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#Nombre}"; Filename: "{app}\{#Nombre}.exe"
Name: "{group}\Desinstalar {#Nombre}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#Nombre}"; Filename: "{app}\{#Nombre}.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\{#Nombre}.exe"; Description: "Abrir {#Nombre} ahora"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Restos que PyInstaller puede dejar en la carpeta al ejecutarse.
Type: filesandordirs; Name: "{app}\_internal\__pycache__"
Type: dirifempty; Name: "{app}"
