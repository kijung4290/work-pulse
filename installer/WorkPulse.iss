#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#define AppName "워크펄스"
#define AppExe "WorkPulse.exe"

[Setup]
AppId={{6D2B7A1E-48F9-4C12-9A55-73E1C8B40F91}
AppMutex=WorkPulseDesktopAppMutex
AppName={#AppName}
AppVersion={#AppVersion}
VersionInfoVersion={#AppVersion}
VersionInfoDescription={#AppName}(WorkPulse) 로컬 PC 업무 활동 분석 및 자동 메일 보고서 프로그램
DefaultDirName={localappdata}\Programs\WorkPulse
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.19041
OutputDir=..\dist
OutputBaseFilename=WorkPulse-Setup-{#AppVersion}-x64
SetupIconFile=..\assets\app.ico
UninstallDisplayIcon={app}\{#AppExe}
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
CloseApplications=yes
CloseApplicationsFilter=WorkPulse.exe

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"

[Files]
Source: "..\dist\WorkPulse\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion

[Tasks]
Name: "desktopicon"; Description: "바탕화면에 바로가기 만들기"; Flags: checkedonce
Name: "autostart"; Description: "Windows 시작 시 백그라운드 자동 실행 (권장)"; Flags: checkedonce

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "WorkPulse"; ValueData: """{app}\{#AppExe}"" --background"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#AppExe}"; Description: "{#AppName} 실행"; Flags: postinstall nowait skipifsilent
Filename: "{app}\{#AppExe}"; Parameters: "--background"; Flags: nowait; Check: IsWorkPulseUpdate

[Code]
function IsWorkPulseUpdate: Boolean;
begin
  Result := ExpandConstant('{param:WORKPULSEUPDATE|0}') = '1';
end;
