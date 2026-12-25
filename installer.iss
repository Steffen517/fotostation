#ifndef Version
  #define Version "0.0.0"
#endif

[Setup]
AppId={{7B3E4C1A-52D9-4F0E-9C61-FA0705A71001}
AppName=Fotostation
AppVersion={#Version}
DefaultDirName={localappdata}\Programs\Fotostation
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=ausgabe
OutputBaseFilename=Fotostation-Setup-{#Version}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\Fotostation\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Fotostation"; Filename: "{app}\Fotostation.exe"
Name: "{autodesktop}\Fotostation"; Filename: "{app}\Fotostation.exe"

[Run]
Filename: "{app}\Fotostation.exe"; Description: "Fotostation starten"; Flags: nowait postinstall skipifsilent
Filename: "{app}\Fotostation.exe"; Flags: nowait; Check: WizardSilent

[Code]
// Vor dem Löschen warten, bis das alte Programm beendet ist (höchstens 30 s).
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Exe: String;
  I: Integer;
begin
  Result := '';
  Exe := ExpandConstant('{app}\Fotostation.exe');
  if not FileExists(Exe) then exit;
  for I := 1 to 60 do
  begin
    if RenameFile(Exe, Exe + '.alt') then
    begin
      RenameFile(Exe + '.alt', Exe);
      exit;
    end;
    Sleep(500);
  end;
  Result := 'Die Fotostation läuft noch. Bitte beenden und das Setup erneut starten.';
end;
