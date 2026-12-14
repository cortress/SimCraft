# Veroeffentlicht eine Version auf GitHub: ZIP aus dist\SimCraft packen, Tag pushen, Release anlegen, ZIP hochladen.
# Voraussetzung: build\build.ps1 ist durchgelaufen, Commit ist gepusht, Git-Anmeldung (Git Credential Manager) besteht.
# Aufruf:  powershell -ExecutionPolicy Bypass -File build\release.ps1 -Notes docs\release-notes\v0.3.0.md
param([Parameter(Mandatory)][string]$Notes)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
$git = Join-Path $root "_tools\git\cmd\git.exe"
if (-not (Test-Path $git)) { $git = "git" }
$env:GCM_INTERACTIVE = "auto"
$repo = "cortress/SimCraft"

$ver = (Select-String "src\simcraft\__init__.py" -Pattern '__version__ = "(.+)"').Matches[0].Groups[1].Value
$tag = "v$ver"
$name = "SimCraft-$ver-win64.zip"
$zip = Join-Path $root "release\$name"

# Numba-Cache (entsteht bei jedem Probestart der EXE, gilt nur für diese CPU) nicht mitpacken
Remove-Item (Join-Path $root "dist\SimCraft\cache") -Recurse -Force -ErrorAction SilentlyContinue
if (-not (Test-Path $zip)) {
    New-Item -ItemType Directory -Force (Join-Path $root "release") | Out-Null
    Write-Host "Packe $name ..."
    Compress-Archive (Join-Path $root "dist\SimCraft") $zip -CompressionLevel Optimal
}

if (-not (& $git tag -l $tag)) {      # annotierter Tag braucht einen Autor (im Repo ist keiner eingestellt)
    & $git -c user.name=cortress -c user.email=cortress@users.noreply.github.com tag -a $tag -m "SimCraft $ver"
    if ($LASTEXITCODE -ne 0) { throw "Tag $tag konnte nicht angelegt werden" }
}
$ErrorActionPreference = "Continue"            # git schreibt Fortschritt nach stderr (PS 5.1 wertet das als Fehler)
& $git push origin $tag 2>&1 | % { "$_" }
if ($LASTEXITCODE -ne 0) { throw "Tag-Push fehlgeschlagen" }
$ErrorActionPreference = "Stop"

# Eingabe als Datei mit reinen LF-Zeilen ohne BOM; die PowerShell-Pipe haengt CRLF/BOM an und git lehnt das ab.
$cf = Join-Path $env:TEMP "simcraft_cred.txt"
[IO.File]::WriteAllText($cf, "protocol=https`nhost=github.com`n`n", (New-Object Text.UTF8Encoding $false))
$cred = cmd /c "`"$git`" credential fill < `"$cf`""
Remove-Item $cf -Force
$tok = ($cred | Where-Object { $_ -like 'password=*' }) -replace '^password=', ''
if (-not $tok) { throw "Kein GitHub-Token (einmal 'git push' ausfuehren und anmelden)" }
$h = @{ Authorization = "Bearer $tok"; 'User-Agent' = 'simcraft-release'; Accept = 'application/vnd.github+json' }

$text = [IO.File]::ReadAllText((Resolve-Path $Notes), [Text.Encoding]::UTF8)
$body = @{ tag_name = $tag; name = "SimCraft $ver"; body = $text } | ConvertTo-Json
$rel = Invoke-RestMethod -Method Post "https://api.github.com/repos/$repo/releases" -Headers $h `
    -Body ([Text.Encoding]::UTF8.GetBytes($body)) -ContentType 'application/json'
Write-Host "Release: $($rel.html_url)"

$hf = Join-Path $env:TEMP "simcraft_hdr.txt"
"Authorization: Bearer $tok" | Out-File $hf -Encoding ascii
try {
    $up = "https://uploads.github.com/repos/$repo/releases/$($rel.id)/assets?name=$name"
    $res = curl.exe -s -S -X POST -H "@$hf" -H "Content-Type: application/zip" -H "User-Agent: simcraft-release" `
        --data-binary "@$zip" $up
} finally { Remove-Item $hf -Force }
$a = $res | ConvertFrom-Json
Write-Host "Asset: $($a.name) $([math]::Round($a.size / 1MB)) MB, state=$($a.state)"
Write-Host $a.browser_download_url
