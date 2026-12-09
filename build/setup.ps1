# Richtet die Entwicklungsumgebung auf einem neuen Rechner ein (nach git clone):
#   portables Python 3.12.8 (NuGet) nach _tools\python und alle Pakete aus requirements.txt.
# Aufruf:  powershell -ExecutionPolicy Bypass -File build\setup.ps1   [-Target <Ordner>]
param([string]$Target = "")
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
if (-not $Target) { $Target = Join-Path $root "_tools\python" }
$py = Join-Path $Target "python.exe"

if (-not (Test-Path $py)) {
    $dl = Join-Path $root "_tools\dl"
    New-Item -ItemType Directory -Force $dl | Out-Null
    $zip = Join-Path $dl "python.zip"
    if (-not (Test-Path $zip)) {
        Write-Host "Lade Python 3.12.8 (NuGet) ..."
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest "https://www.nuget.org/api/v2/package/python/3.12.8" -OutFile $zip -UseBasicParsing
    }
    $tmp = Join-Path $dl "python_pkg"
    if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
    Expand-Archive $zip $tmp
    New-Item -ItemType Directory -Force (Split-Path $Target -Parent) | Out-Null
    Move-Item (Join-Path $tmp "tools") $Target
    Remove-Item $tmp -Recurse -Force
}

& $py -m ensurepip --upgrade | Out-Null
& $py -m pip install --upgrade pip --disable-pip-version-check -q
& $py -m pip install -r (Join-Path $root "requirements.txt") --disable-pip-version-check
if ($LASTEXITCODE -ne 0) { throw "pip install fehlgeschlagen" }
& $py -c "import numpy, scipy, numba, gmsh, pypardiso, pyvista, pyvistaqt, PySide6; print('Umgebung OK:', __import__('sys').version.split()[0])"

# Strömungslöser SU2 (OpenMP-Build, keine Installation/MPI nötig) nach _tools\su2
$su2ver = "8.6.0"
$su2 = Join-Path $root "_tools\su2"
if (-not (Test-Path (Join-Path $su2 "SU2_CFD.exe"))) {
    $dl = Join-Path $root "_tools\dl\su2"
    New-Item -ItemType Directory -Force $dl | Out-Null
    $zip = Join-Path $dl "su2.zip"
    Write-Host "Lade SU2 $su2ver ..."
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest "https://github.com/su2code/SU2/releases/download/v$su2ver/SU2_v${su2ver}_win64-omp.zip" -OutFile $zip -UseBasicParsing
    $x = Join-Path $dl "x"
    if (Test-Path $x) { Remove-Item $x -Recurse -Force }
    Expand-Archive $zip $x
    New-Item -ItemType Directory -Force $su2 | Out-Null
    Copy-Item (Join-Path $x "bin\SU2_CFD.exe"), (Join-Path $x "bin\SU2_SOL.exe") $su2
}
& (Join-Path $su2 "SU2_CFD.exe") --help | Select-Object -First 1
Write-Host "Fertig. Test:  $py src\tests\validate.py"
