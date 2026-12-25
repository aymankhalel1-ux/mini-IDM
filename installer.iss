; ============================================================
; Mini IDM installer — Setup.exe زي برامج ويندوز العادية (IDM)
; ============================================================
; الخطوات (على جهاز ويندوز):
;   1) شغّل build.bat الأول -> يطلع dist\MiniIDM.exe
;   2) ثبّت Inno Setup 6 (مجاني) من https://jrsoftware.org/isdl.php
;   3) افتح الملف ده في Inno Setup Compiler واضغط Compile (Ctrl+F9)
;   4) المثبّت هيطلع في مجلد "installer": MiniIDM-Setup.exe
; ثبّته زي أي برنامج: معالج تثبيت، مجلد Program Files،
; أيقونة على سطح المكتب، وإلغاء تثبيت من لوحة التحكم.
; المثبّت بيحط مع البرنامج مجلد الإضافة (extension) في نفس
; مكان التثبيت، عشان بعد التثبيت تحمّل الإضافة من
; chrome://extensions أو brave://extensions باختيار مجلد
; extension اللي جوه مجلد البرنامج.
; ============================================================

#define MyAppName "Mini IDM"
#define MyAppVersion "3.14.3"
#define MyAppPublisher "Ayman Khalil"
#define MyAppExeName "MiniIDM.exe"

[Setup]
AppId={{6e71fda0-cba6-4813-b295-756e8538b714}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
OutputDir=installer
OutputBaseFilename=MiniIDM-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "arabic"; MessagesFile: "compiler:Languages\Arabic.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
; مجلد إضافة المتصفح (Chrome و Brave) — يتركّب مع البرنامج
Source: "extension\*"; DestDir: "{app}\extension"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
