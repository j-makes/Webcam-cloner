; Inno Setup script for Webcam-Cloner
; Run build.bat first, it builds the program into dist\WebcamCloner.

#ifndef AppVersion
  #define AppVersion "1.2.0"
#endif

[Setup]
AppName=Webcam-Cloner
AppVersion={#AppVersion}
AppPublisher=Thomas
DefaultDirName={autopf}\Webcam-Cloner
DefaultGroupName=Webcam-Cloner
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputBaseFilename=WebcamCloner-Setup
OutputDir=installer_output
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=assets\icon.ico
UninstallDisplayIcon={app}\WebcamCloner.exe

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "german"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "dist\WebcamCloner\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "driver\*"; DestDir: "{app}\driver"; Flags: ignoreversion
Source: "THIRD_PARTY_LICENSES.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "NOTICE"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Webcam-Cloner"; Filename: "{app}\WebcamCloner.exe"
Name: "{autodesktop}\Webcam-Cloner"; Filename: "{app}\WebcamCloner.exe"; Tasks: desktopicon

[Run]
; Registers the virtual cameras (3 devices, name "Webcam-Cloner"; can be changed later inside the program)
Filename: "{sys}\regsvr32.exe"; Parameters: "/s ""{app}\driver\UnityCaptureFilter64.dll"" ""/i:UnityCaptureDevices=3"" ""/i:UnityCaptureName=Webcam-Cloner"""; Flags: runhidden waituntilterminated; StatusMsg: "Setting up virtual cameras ..."
Filename: "{syswow64}\regsvr32.exe"; Parameters: "/s ""{app}\driver\UnityCaptureFilter32.dll"" ""/i:UnityCaptureDevices=3"" ""/i:UnityCaptureName=Webcam-Cloner"""; Flags: runhidden waituntilterminated
Filename: "{app}\WebcamCloner.exe"; Description: "Start Webcam-Cloner"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\regsvr32.exe"; Parameters: "/s /u ""{app}\driver\UnityCaptureFilter64.dll"""; Flags: runhidden; RunOnceId: "UnregCam64"
Filename: "{syswow64}\regsvr32.exe"; Parameters: "/s /u ""{app}\driver\UnityCaptureFilter32.dll"""; Flags: runhidden; RunOnceId: "UnregCam32"
