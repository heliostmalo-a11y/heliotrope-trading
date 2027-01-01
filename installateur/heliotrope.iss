; Installateur d'Héliotrope Trading Marché (Inno Setup 6), sans droits administrateur.
; Compilation : voir construire.ps1
#define Nom "Héliotrope Trading Marché"
#define Version "118"
#define Exe "HeliotropeTrading.exe"
#ifndef Travail
  #error Lancer construire.ps1
#endif

[Setup]
AppId={{6B0E2C0B-7C0A-4B7B-9E1B-3F0B5D7A1182}
AppName={#Nom}
AppVersion={#Version}
AppVerName={#Nom} v{#Version}
AppPublisher=heliostmalo-a11y (GitHub)
AppPublisherURL=https://github.com/heliostmalo-a11y/heliotrope-trading
AppSupportURL=https://github.com/heliostmalo-a11y/heliotrope-trading/issues
VersionInfoVersion={#Version}.0.0.0
DefaultDirName={localappdata}\Programs\HeliotropeTrading
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
LicenseFile={#Travail}\conditions.txt
SetupIconFile=..\icone_trading.ico
UninstallDisplayIcon={app}\icone_trading.ico
UninstallDisplayName={#Nom}
OutputDir={#Travail}\sortie
OutputBaseFilename=Heliotrope-Trading-v{#Version}-Setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[InstallDelete]
; Une mise à jour ne doit pas mélanger deux versions de Python.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#Travail}\dist\HeliotropeTrading\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Travail}\licences\*"; DestDir: "{app}\licences"; Flags: ignoreversion
Source: "..\calculateur_turbos.pyw"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\icone_*"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\indicateurs\*.py"; DestDir: "{app}\indicateurs"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\CONDITIONS_UTILISATION.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\CONFIDENTIALITE.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\{#Nom}"; Filename: "{app}\{#Exe}"; WorkingDir: "{app}"; IconFilename: "{app}\icone_trading.ico"
; Un raccourci du même nom (version lancée depuis les sources) n'est jamais remplacé.
Name: "{userdesktop}\{#Nom}"; Filename: "{app}\{#Exe}"; WorkingDir: "{app}"; IconFilename: "{app}\icone_trading.ico"; Check: not FileExists(ExpandConstant('{userdesktop}\{#Nom}.lnk'))

[Run]
Filename: "{app}\{#Exe}"; Description: "Lancer {#Nom}"; Flags: nowait postinstall skipifsilent
