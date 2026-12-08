; Inno Setup skeleton for a Windows Qt build.
; Build with windeployqt first, then pass /DAppDir=<portable-dir> to ISCC.
#ifndef AppDir
  #define AppDir "dist\Migrator-Qt-windows-x64"
#endif
#define AppName "Migrator Qt"
#define AppVersion "1.0.0"

[Setup]
AppId={{D6E9B2D7-5F89-4C3D-9D6B-7A2E2D8C2A11}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={autopf}\MigratorQt
DefaultGroupName={#AppName}
OutputDir=dist
OutputBaseFilename=Migrator-Qt-{#AppVersion}-windows-x64-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Files]
Source: "{#AppDir}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Migrator Qt"; Filename: "{app}\migrator_gui.exe"
Name: "{autodesktop}\Migrator Qt"; Filename: "{app}\migrator_gui.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"

[Run]
Filename: "{app}\migrator_gui.exe"; Description: "Launch Migrator Qt"; Flags: nowait postinstall skipifsilent
