# Reúne libmpv, FFmpeg y exiftool para la versión portable de Windows, con las versiones fijadas en
# packaging/componentes.json (ver scripts/componentes.py).
# Uso: pwsh scripts/fetch_tools_windows.ps1 -Dest dist/VisorPericial/tools
param([Parameter(Mandatory = $true)][string]$Dest)
$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path $Dest | Out-Null
$tmp = Join-Path $env:RUNNER_TEMP "vp_tools"
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
$env:PYTHONUTF8 = "1"

function Get-Component($key) {
    $f = python "$PSScriptRoot/componentes.py" bajar windows $key $tmp
    if ($LASTEXITCODE -ne 0 -or -not $f) { throw "No se ha podido bajar $key" }
    return $f
}

# --- libmpv (compilación de shinchiro: libmpv-2.dll)
$mpv7z = Get-Component "libmpv"
7z x -y "-o$tmp\mpv" $mpv7z | Out-Null
Copy-Item (Get-ChildItem -Recurse "$tmp\mpv" -Filter "libmpv-2.dll" | Select-Object -First 1).FullName $Dest

# --- FFmpeg (BtbN, rama estable, GPL)
$ffzip = Get-Component "ffmpeg"
Expand-Archive -Force $ffzip "$tmp\ff"
$bin = (Get-ChildItem -Recurse "$tmp\ff" -Filter "ffmpeg.exe" | Select-Object -First 1).Directory.FullName
Copy-Item "$bin\ffmpeg.exe", "$bin\ffprobe.exe" $Dest
$lic = Get-ChildItem -Recurse "$tmp\ff" -Filter "LICENSE*" | Select-Object -First 1
if ($lic) { Copy-Item $lic.FullName (Join-Path $Dest "FFMPEG_LICENSE.txt") }

# --- exiftool
$ezip = Get-Component "exiftool"
Expand-Archive -Force $ezip "$tmp\exif"
$root = (Get-ChildItem -Recurse "$tmp\exif" -Filter "exiftool*.exe" | Select-Object -First 1).Directory.FullName
New-Item -ItemType Directory -Force -Path "$Dest\exiftool" | Out-Null
Copy-Item -Recurse "$root\*" "$Dest\exiftool\"
Get-ChildItem "$Dest\exiftool" -Filter "exiftool*.exe" | Rename-Item -NewName "exiftool.exe"

Get-ChildItem -Recurse $Dest | Select-Object -First 40 | ForEach-Object { Write-Host $_.FullName }
