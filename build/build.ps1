# Baut die portable Version nach ..\dist\SimCraft und prueft sie mit dem Selbsttest.
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$py = Join-Path $root "_tools\python\python.exe"
Set-Location $PSScriptRoot

& $py (Join-Path $root "src\tests\validate.py")
if ($LASTEXITCODE -ne 0) { throw "Validierung fehlgeschlagen" }

& $py -m PyInstaller simcraft.spec --noconfirm --distpath (Join-Path $root "dist") --workpath (Join-Path $PSScriptRoot "work") --log-level ERROR
Copy-Item (Join-Path $root "README.md") (Join-Path $root "dist\SimCraft\README.md")
foreach ($f in "LICENSE", "LICENSES.md") { Copy-Item (Join-Path $root $f) (Join-Path $root "dist\SimCraft\$f") }
# Strömungslöser SU2 (nur SU2_CFD.exe wird gebraucht) neben die EXE
$su2 = Join-Path $root "_tools\su2\SU2_CFD.exe"
if (Test-Path $su2) {
    New-Item -ItemType Directory -Force (Join-Path $root "dist\SimCraft\su2") | Out-Null
    Copy-Item $su2 (Join-Path $root "dist\SimCraft\su2\SU2_CFD.exe")
    $lic = Join-Path $root "_tools\su2\LICENSE.md"
    if (Test-Path $lic) { Copy-Item $lic (Join-Path $root "dist\SimCraft\su2\LICENSE.md") }
} else { Write-Warning "SU2 fehlt (_tools\su2) - Strömungsstudien laufen in diesem Build nicht" }
# Beispielmodelle
New-Item -ItemType Directory -Force (Join-Path $root "dist\SimCraft\samples") | Out-Null
Copy-Item (Join-Path $root "samples\*") (Join-Path $root "dist\SimCraft\samples") -Include *.step, *.stl

$p = Start-Process (Join-Path $root "dist\SimCraft\SimCraft.exe") -ArgumentList "--selftest" -Wait -PassThru
Get-Content (Join-Path $root "dist\SimCraft\selftest.txt")
if ($p.ExitCode -ne 0) { throw "Selbsttest der EXE fehlgeschlagen" }
Remove-Item (Join-Path $root "dist\SimCraft\selftest.txt")
# Numba-Cache des Selbsttests nicht ausliefern (gilt nur für diese CPU, wird beim ersten Start neu angelegt)
Remove-Item (Join-Path $root "dist\SimCraft\cache") -Recurse -Force -ErrorAction SilentlyContinue
$mb = (Get-ChildItem (Join-Path $root "dist\SimCraft") -Recurse -File | Measure-Object Length -Sum).Sum / 1MB
Write-Host ("Größe: {0:N0} MB" -f $mb)
Write-Host "Fertig: $root\dist\SimCraft\SimCraft.exe"
