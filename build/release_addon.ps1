# Publishes an add-on (e.g. OpenFOAM) as a separate GitHub release with the tag from addons.CATALOG.
# The release is a pre-release (not "latest") so that the updater does not take it for a
# SimCraft update. SimCraft downloads the package via /releases/tags/<tag> (simcraft/addons.py).
# Requires: package built (build\make_addon_openfoam.py), a git login (Git Credential Manager) exists.
# Usage:  powershell -ExecutionPolicy Bypass -File build\release_addon.ps1 -Id openfoam
param([Parameter(Mandatory)][string]$Id)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
$git = Join-Path $root "_tools\git\cmd\git.exe"
if (-not (Test-Path $git)) { $git = "git" }
$py = Join-Path $root "_tools\python\python.exe"
$env:GCM_INTERACTIVE = "auto"
$repo = "cortress/SimCraft"

$spec = & $py -c "import sys, json; sys.path.insert(0, 'src'); from simcraft import addons; print(json.dumps(addons.CATALOG['$Id']))" | ConvertFrom-Json
$zip = Join-Path $root "dist\addons\$($spec.asset)"
if (-not (Test-Path $zip)) { throw "$zip missing - build the package first" }

$cf = Join-Path $env:TEMP "simcraft_cred.txt"
[IO.File]::WriteAllText($cf, "protocol=https`nhost=github.com`n`n", (New-Object Text.UTF8Encoding $false))
$cred = cmd /c "`"$git`" credential fill < `"$cf`""
Remove-Item $cf -Force
$tok = ($cred | Where-Object { $_ -like 'password=*' }) -replace '^password=', ''
if (-not $tok) { throw "No GitHub token (run 'git push' once and log in)" }
$h = @{ Authorization = "Bearer $tok"; 'User-Agent' = 'simcraft-release'; Accept = 'application/vnd.github+json' }

$src = Get-Content (Join-Path $root "src\addons\$Id\SOURCE.txt") -Raw -Encoding UTF8
$text = "Add-on for SimCraft: $($spec.name) $($spec.version).`n`n" +
        "Downloaded by SimCraft on demand (File > Settings > Add-ons) - do not unpack by hand.`n`n" +
        "``````n$src``````"
$body = @{ tag_name = $spec.tag; target_commitish = "main"; name = "Add-on: $($spec.name) $($spec.version)";
           body = $text; prerelease = $true; make_latest = "false" } | ConvertTo-Json
$rel = Invoke-RestMethod -Method Post "https://api.github.com/repos/$repo/releases" -Headers $h `
    -Body ([Text.Encoding]::UTF8.GetBytes($body)) -ContentType 'application/json'
Write-Host "Release: $($rel.html_url)"

$hf = Join-Path $env:TEMP "simcraft_hdr.txt"
"Authorization: Bearer $tok" | Out-File $hf -Encoding ascii
try {
    $up = "https://uploads.github.com/repos/$repo/releases/$($rel.id)/assets?name=$($spec.asset)"
    $res = curl.exe -s -S -X POST -H "@$hf" -H "Content-Type: application/zip" -H "User-Agent: simcraft-release" `
        --data-binary "@$zip" $up
} finally { Remove-Item $hf -Force }
$a = $res | ConvertFrom-Json
Write-Host "Asset: $($a.name) $([math]::Round($a.size / 1MB)) MB, state=$($a.state), digest=$($a.digest)"
