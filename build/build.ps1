# Baut die portable Version nach ..\dist\FEMSim und prueft sie mit dem Selbsttest.
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$py = Join-Path $root "_tools\python\python.exe"
Set-Location $PSScriptRoot

& $py (Join-Path $root "src\tests\validate.py")
if ($LASTEXITCODE -ne 0) { throw "Validierung fehlgeschlagen" }

& $py -m PyInstaller femsim.spec --noconfirm --distpath (Join-Path $root "dist") --workpath (Join-Path $PSScriptRoot "work") --log-level ERROR
Copy-Item (Join-Path $root "README.md") (Join-Path $root "dist\FEMSim\README.md")

$p = Start-Process (Join-Path $root "dist\FEMSim\FEMSim.exe") -ArgumentList "--selftest" -Wait -PassThru
Get-Content (Join-Path $root "dist\FEMSim\selftest.txt")
if ($p.ExitCode -ne 0) { throw "Selbsttest der EXE fehlgeschlagen" }
Remove-Item (Join-Path $root "dist\FEMSim\selftest.txt")
Write-Host "Fertig: $root\dist\FEMSim\FEMSim.exe"
