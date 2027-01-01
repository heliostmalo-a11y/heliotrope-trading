# Construit l'installateur Windows. Prérequis : Python 3.13 (Tkinter), pyinstaller, pillow, pypdf, pycryptodome, certifi, cryptography (licence Apache), Inno Setup 6.
param([string]$Travail = (Join-Path $PSScriptRoot 'travail'), [string]$Python = 'python')
$ErrorActionPreference = 'Stop'
$depot = Split-Path $PSScriptRoot
New-Item -ItemType Directory -Force $Travail, "$Travail\licences" | Out-Null
$Travail = (Resolve-Path $Travail).Path

& $Python -X utf8 -m PyInstaller --noconfirm --clean --distpath "$Travail\dist" --workpath "$Travail\build" "$PSScriptRoot\heliotrope.spec"
if ($LASTEXITCODE) { throw 'PyInstaller a échoué' }

# Textes affichés par l'installateur et licences des composants embarqués.
$conditions = (Get-Content "$depot\CONDITIONS_UTILISATION.md" -Raw -Encoding utf8) -replace '(?m)^#+ ', '' -replace '\*\*|`', '' -replace '(?m)^\*(.+?)\*(?=\r?$)', '$1'
Set-Content "$Travail\conditions.txt" $conditions -Encoding utf8BOM
& $Python -X utf8 "$PSScriptRoot\licences.py" "$Travail\licences"
if ($LASTEXITCODE) { throw 'Licences incomplètes' }

$iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
& $iscc /Qp "/DTravail=$Travail" "$PSScriptRoot\heliotrope.iss"
if ($LASTEXITCODE) { throw 'Inno Setup a échoué' }
Get-FileHash "$Travail\sortie\*.exe"
