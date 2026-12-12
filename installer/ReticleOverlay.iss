; EXPERIMENTAL and not tested yet. An Inno Setup script (https://jrsoftware.org/isinfo.php).
; It installs the app files plus an embeddable Python so users need nothing else.
; Steps: 1) unzip python-3.12.x-embed-amd64.zip into installer\python
;        2) install the packages into it:  pip install -r requirements.txt --target installer\python\Lib\site-packages
;        3) compile this file with Inno Setup.
; tkinter is NOT in the embeddable build, so it also needs tcl/tk copied in. That is the open problem.
[Setup]
AppName=Reticle Overlay
AppVersion=1.5.0
DefaultDirName={autopf}\Reticle Overlay
DefaultGroupName=Reticle Overlay
OutputBaseFilename=ReticleOverlay-Setup
Compression=lzma2
PrivilegesRequired=lowest

[Files]
Source: "..\*.py"; DestDir: "{app}"; Excludes: "_tmp\*"
Source: "..\*.pyw"; DestDir: "{app}"
Source: "..\assets\*"; DestDir: "{app}\assets"; Flags: recursesubdirs skipifsourcedoesntexist
Source: "..\looks\*"; DestDir: "{app}\looks"
Source: "python\*"; DestDir: "{app}\python"; Flags: recursesubdirs

[Icons]
Name: "{group}\Reticle Overlay"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\ReticleApp.pyw"""; WorkingDir: "{app}"
