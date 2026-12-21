[Setup]
AppId=HardwareArena.Gaming
AppName=Hardware Arena
AppVersion=2.3.0
AppPublisher=YziKKs
UninstallDisplayIcon={app}\HardwareArena.exe
DefaultDirName={localappdata}\Programs\HardwareArena
DefaultGroupName=Hardware Arena
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\releases
OutputBaseFilename=HardwareArena_Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
[Files]
Source: "..\dist\HardwareArena\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
[Tasks]
Name: desktopicon; Description: "Criar atalho na área de trabalho"; Flags: unchecked
[Icons]
Name: "{group}\Hardware Arena"; Filename: "{app}\HardwareArena.exe"
Name: "{autodesktop}\Hardware Arena"; Filename: "{app}\HardwareArena.exe"; Tasks: desktopicon
[Run]
Filename: "{app}\HardwareArena.exe"; Description: "Abrir Hardware Arena"; Flags: nowait postinstall skipifsilent
