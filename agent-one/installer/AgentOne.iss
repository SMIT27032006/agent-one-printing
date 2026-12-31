; Inno Setup 6 installer script for Agent One Windows Print Agent
; Builds: agent-one\dist_installer\AgentOneSetup-1.0.0.exe
;
; Security guarantees:
;   - NEVER bundles agent_config.json, device tokens, logs, backups, or .env files.
;   - Installs binaries under {localappdata}\Programs\AgentOne (or {autopf}\AgentOne).
;   - Stores runtime config, logs, temp PDFs, and backups in {localappdata}\AgentOne.
;   - Clean uninstaller removes installed binaries & shortcuts cleanly.

#define MyAppName "Agent One Print Agent"
#define MyAppVersion "1.0.1"
#define MyAppPublisher "Xerox Printing Platform"
#define MyAppExeName "AgentOne.exe"

[Setup]
AppId={{8D6B4A7E-31F5-4D9C-9B2E-5C0F2A7E1104}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\AgentOne
DefaultGroupName=Agent One
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist_installer
OutputBaseFilename=AgentOneSetup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "autostart"; Description: "Start Agent One automatically when Windows starts"; GroupDescription: "Background Operation:"; Flags: checkedonce
Name: "setupoffice"; Description: "Check or install LibreOffice for Word, PowerPoint and Excel printing (uses offline MSI if present, otherwise WinGet)"; GroupDescription: "Document Conversion:"; Flags: unchecked

[Files]
Source: "..\dist\AgentOne\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; Bundled unmodified SumatraPDF portable binaries (GPLv3 notice included)
Source: "..\deps\SumatraPDF\*"; DestDir: "{app}\deps\SumatraPDF"; Flags: ignoreversion recursesubdirs createallsubdirs
; LibreOffice detection & offline/online setup helper
Source: "..\scripts\setup_office_support.ps1"; DestDir: "{app}\scripts"; Flags: ignoreversion

[Dirs]
Name: "{localappdata}\AgentOne"
Name: "{localappdata}\AgentOne\logs"
Name: "{localappdata}\AgentOne\temp_jobs"
Name: "{localappdata}\AgentOne\backups"
Name: "{localappdata}\AgentOne\test_output"

[Icons]
Name: "{group}\Agent One First-Time Setup"; Filename: "{cmd}"; Parameters: "/k ""{app}\{#MyAppExeName}"" first-time-setup"; WorkingDir: "{localappdata}\AgentOne"
Name: "{group}\Agent One Status UI"; Filename: "{app}\{#MyAppExeName}"; Parameters: "status-ui --port 8787"; WorkingDir: "{localappdata}\AgentOne"
Name: "{group}\Agent One CLI Prompt"; Filename: "{cmd}"; Parameters: "/k ""{app}\{#MyAppExeName}"" version & echo Commands: first-time-setup, list-printers, select-printer, set-token, test-connection, check-converters, xerox-preflight, backup-full, status"; WorkingDir: "{app}"
Name: "{group}\Install Office Support (LibreOffice)"; Filename: "powershell.exe"; Parameters: "-NoExit -ExecutionPolicy Bypass -File ""{app}\scripts\setup_office_support.ps1"""; WorkingDir: "{app}"
Name: "{group}\Start Agent One (Background)"; Filename: "{app}\{#MyAppExeName}"; Parameters: "run"; WorkingDir: "{localappdata}\AgentOne"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Agent One Status"; Filename: "{app}\{#MyAppExeName}"; Parameters: "status-ui --port 8787"; WorkingDir: "{localappdata}\AgentOne"; Tasks: desktopicon

[Registry]
; Clean per-user Windows auto-start entry (removed automatically on uninstall!)
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "AgentOnePrintAgent"; ValueData: """{app}\{#MyAppExeName}"" run"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
; Initialize non-secret AppData config template only if none exists yet
Filename: "{app}\{#MyAppExeName}"; Parameters: "init-config --env production"; Flags: runhidden waituntilterminated skipifdoesntexist
; Optional LibreOffice verification / install (runs visibly so failures are NEVER hidden)
Filename: "powershell.exe"; Parameters: "-NoExit -ExecutionPolicy Bypass -File ""{app}\scripts\setup_office_support.ps1"""; Tasks: setupoffice; Flags: postinstall skipifsilent
; Launch First-Time Setup checklist after interactive install
Filename: "{cmd}"; Parameters: "/k ""{app}\{#MyAppExeName}"" first-time-setup"; Description: "Run Agent One First-Time Setup check now"; Flags: postinstall skipifsilent nowait

[UninstallRun]
; Stop running AgentOne.exe worker cleanly before uninstalling files
Filename: "{sys}\taskkill.exe"; Parameters: "/IM AgentOne.exe /F"; Flags: runhidden; RunOnceId: "StopAgentOne"
