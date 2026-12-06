; Installer for Windows. Built by the GitHub workflow: iscc /DVersion=x packaging\installer.iss
#ifndef Version
  #define Version "0"
#endif

[Setup]
AppId={{6F1C2A4E-8B37-4D52-9E61-2C7A5B0D9F13}
AppName=Telegram парсер
AppVersion={#Version}
AppPublisher=Telegram парсер
DefaultDirName={localappdata}\Programs\TelegramParser
DefaultGroupName=Telegram парсер
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=TelegramParser-Setup
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\TelegramParser.exe
UninstallDisplayName=Telegram парсер
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Значок на рабочем столе"; GroupDescription: "Значки:"

[Files]
Source: "..\dist\TelegramParser\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; old program files go away on update; settings in %APPDATA% stay
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{group}\Telegram парсер"; Filename: "{app}\TelegramParser.exe"
Name: "{autodesktop}\Telegram парсер"; Filename: "{app}\TelegramParser.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\TelegramParser.exe"; Description: "Запустить Telegram парсер"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{cmd}"; Parameters: "/C taskkill /IM TelegramParser.exe /F"; Flags: runhidden; RunOnceId: "StopApp"

[Registry]
; autostart value written by the program itself
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "TelegramParser"; Flags: uninsdeletevalue dontcreatekey
