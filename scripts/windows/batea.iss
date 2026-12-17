; Instalador de Batea para Windows (versión de prueba, sin firma). Lo arma scripts/make_windows.sh con Inno Setup 6:
;   ISCC /DVersion=0.5.1 /DSourceDir=<carpeta Batea de PyInstaller> /DOutputDir=<salida> /DIconFile=<Batea.ico> batea.iss
;
; Instala solo para el usuario actual (sin administrador ni aviso de UAC) en %LOCALAPPDATA%\Programs\Batea.
; El desinstalador quita la carpeta del programa y las claves que agregó; no toca los datos (%APPDATA%\Batea) ni los registros (%LOCALAPPDATA%\Batea\Logs).
; No lleva UPX ni el instalador de WebView2: si falta, Batea lo avisa al abrir.
; Este archivo va en UTF-8 con BOM: sin el BOM, Inno lo lee como ANSI y los acentos salen mal.

#ifndef Version
  #error Falta /DVersion=X.Y.Z
#endif
#ifndef SourceDir
  #error Falta /DSourceDir=carpeta con Batea.exe
#endif
#ifndef OutputDir
  #error Falta /DOutputDir=carpeta de salida
#endif
#ifndef IconFile
  #error Falta /DIconFile=Batea.ico
#endif

[Setup]
; No cambiar nunca: es lo que le permite a una versión nueva reemplazar a la anterior y desinstalarla.
AppId={{6C1E3A7B-4F52-4B8D-9A3E-5D0B7E2F81C4}
AppName=Batea
AppVersion={#Version}
AppVerName=Batea {#Version} (beta)
AppPublisher=Batea
DefaultDirName={localappdata}\Programs\Batea
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Mismo nombre que el mutex de arranque_win.py: si Batea está abierta, el instalador y el desinstalador piden cerrarla.
AppMutex=Local\Batea-instancia-unica
CloseApplications=no
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
OutputDir={#OutputDir}
OutputBaseFilename=Batea-Setup-{#Version}-beta
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\Batea.exe
UninstallDisplayName=Batea
VersionInfoVersion={#Version}.0
VersionInfoCompany=Batea
VersionInfoDescription=Instalador de Batea (beta)
VersionInfoProductName=Batea
VersionInfoProductVersion={#Version}

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Messages]
es.WelcomeLabel2=Se instalará [name/ver] en este equipo, solo para este usuario.%n%nEs una versión de prueba (beta) y no está firmada: Windows puede mostrar un aviso al abrirla.%n%nSi Batea está abierta, hay que cerrarla antes de continuar.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Batea"; Filename: "{app}\Batea.exe"
Name: "{autodesktop}\Batea"; Filename: "{app}\Batea.exe"; Tasks: desktopicon

[Registry]
; Links batea:// (desde Claude, Codex, T3…): el mismo punto de entrada que usa Batea.app en Mac (`Batea --run-module batea.links <link>`).
Root: HKCU; Subkey: "Software\Classes\batea"; ValueType: string; ValueName: ""; ValueData: "URL:Batea"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\batea"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""
Root: HKCU; Subkey: "Software\Classes\batea\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\Batea.exe,0"
Root: HKCU; Subkey: "Software\Classes\batea\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\Batea.exe"" --run-module batea.links ""%1"""

[UninstallDelete]
; Lo que Batea o numba escriban dentro de la carpeta del programa también se va; los datos y los registros están en otras carpetas.
Type: filesandordirs; Name: "{app}"

[Run]
Filename: "{app}\Batea.exe"; Description: "{cm:LaunchProgram,Batea}"; Flags: nowait postinstall skipifsilent
