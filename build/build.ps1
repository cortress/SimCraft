# Builds the portable version into ..\dist\SimCraft and checks it with the self-test.
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$py = Join-Path $root "_tools\python\python.exe"
Set-Location $PSScriptRoot

& $py (Join-Path $root "src\tests\validate.py")
if ($LASTEXITCODE -ne 0) { throw "Validation failed" }

& $py -m PyInstaller simcraft.spec --noconfirm --distpath (Join-Path $root "dist") --workpath (Join-Path $PSScriptRoot "work") --log-level ERROR
Copy-Item (Join-Path $root "README.md") (Join-Path $root "dist\SimCraft\README.md")
foreach ($f in "LICENSE", "LICENSES.md") { Copy-Item (Join-Path $root $f) (Join-Path $root "dist\SimCraft\$f") }
# flow solver SU2 (only SU2_CFD.exe is needed) next to the EXE
$su2 = Join-Path $root "_tools\su2\SU2_CFD.exe"
if (Test-Path $su2) {
    New-Item -ItemType Directory -Force (Join-Path $root "dist\SimCraft\su2") | Out-Null
    Copy-Item $su2 (Join-Path $root "dist\SimCraft\su2\SU2_CFD.exe")
    $lic = Join-Path $root "_tools\su2\LICENSE.md"
    if (Test-Path $lic) { Copy-Item $lic (Join-Path $root "dist\SimCraft\su2\LICENSE.md") }
} else { Write-Warning "SU2 missing (_tools\su2) - flow studies will not run in this build" }
# sample models
New-Item -ItemType Directory -Force (Join-Path $root "dist\SimCraft\samples") | Out-Null
Copy-Item (Join-Path $root "samples\*") (Join-Path $root "dist\SimCraft\samples") -Include *.step, *.stl

$p = Start-Process (Join-Path $root "dist\SimCraft\SimCraft.exe") -ArgumentList "--selftest" -Wait -PassThru
Get-Content (Join-Path $root "dist\SimCraft\selftest.txt")
if ($p.ExitCode -ne 0) { throw "EXE self-test failed" }
Remove-Item (Join-Path $root "dist\SimCraft\selftest.txt")
# do not ship the Numba cache of the self-test (only valid for this CPU, recreated at first start)
Remove-Item (Join-Path $root "dist\SimCraft\cache") -Recurse -Force -ErrorAction SilentlyContinue
$mb = (Get-ChildItem (Join-Path $root "dist\SimCraft") -Recurse -File | Measure-Object Length -Sum).Sum / 1MB
Write-Host ("Size: {0:N0} MB" -f $mb)
Write-Host "Done: $root\dist\SimCraft\SimCraft.exe"
