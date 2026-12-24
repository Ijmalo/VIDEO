# Descarga libmpv, FFmpeg y exiftool para la versión portable de Windows.
# Uso: pwsh scripts/fetch_tools_windows.ps1 -Dest dist/VisorPericial/tools
param([Parameter(Mandatory = $true)][string]$Dest)
$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path $Dest | Out-Null
$tmp = Join-Path $env:RUNNER_TEMP "vp_tools"
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
$headers = @{ "User-Agent" = "visorpericial-build" }
if ($env:GITHUB_TOKEN) { $headers["Authorization"] = "Bearer $env:GITHUB_TOKEN" }

function Get-Asset($repo, $pattern) {
    # BtbN vacía su publicación «latest» mientras sube la compilación del día: se reintenta unos minutos (0.16.2)
    foreach ($try in 1..5) {
        $rels = Invoke-RestMethod -Headers $headers -Uri "https://api.github.com/repos/$repo/releases?per_page=10"
        foreach ($r in $rels) {
            $a = $r.assets | Where-Object { $_.name -match $pattern } | Sort-Object name -Descending | Select-Object -First 1
            if ($a) { return $a }
        }
        if ($try -lt 5) { Write-Host "Aún no está $pattern en $repo; se reintenta"; Start-Sleep -Seconds 60 }
    }
    throw "No se encontró $pattern en $repo"
}

# --- libmpv (compilación de shinchiro: libmpv-2.dll)
$mpv = Get-Asset "shinchiro/mpv-winbuild-cmake" '^mpv-dev-x86_64-\d{8}-git-[0-9a-f]+\.7z$'
Write-Host "libmpv: $($mpv.name)"
$mpv7z = Join-Path $tmp $mpv.name
Invoke-WebRequest -Headers $headers -Uri $mpv.browser_download_url -OutFile $mpv7z
7z x -y "-o$tmp\mpv" $mpv7z | Out-Null
Copy-Item (Get-ChildItem -Recurse "$tmp\mpv" -Filter "libmpv-2.dll" | Select-Object -First 1).FullName $Dest

# --- FFmpeg (BtbN, rama estable más reciente, GPL)
$ff = Get-Asset "BtbN/FFmpeg-Builds" '^ffmpeg-n\d+\.\d+[\w.-]*-win64-gpl-\d+\.\d+\.zip$'  # «latest» o la fechada
Write-Host "FFmpeg: $($ff.name)"
$ffzip = Join-Path $tmp $ff.name
Invoke-WebRequest -Headers $headers -Uri $ff.browser_download_url -OutFile $ffzip
Expand-Archive -Force $ffzip "$tmp\ff"
$bin = (Get-ChildItem -Recurse "$tmp\ff" -Filter "ffmpeg.exe" | Select-Object -First 1).Directory.FullName
Copy-Item "$bin\ffmpeg.exe", "$bin\ffprobe.exe" $Dest
$lic = Get-ChildItem -Recurse "$tmp\ff" -Filter "LICENSE*" | Select-Object -First 1
if ($lic) { Copy-Item $lic.FullName (Join-Path $Dest "FFMPEG_LICENSE.txt") }

# --- exiftool (opcional: si falla, la app usa Pillow/ffprobe para los metadatos)
# exiftool.org ya no sirve el ZIP de Windows (da 404, 0.13.1): ahora se descarga de SourceForge, y
# exiftool.org queda como segunda opción por si vuelve. Se comprueba que lo descargado es un ZIP de verdad
# (SourceForge puede devolver una página web en vez del archivo).
try {
    $ver = (Invoke-WebRequest -UseBasicParsing -Uri "https://exiftool.org/ver.txt").Content.Trim()
    $ezip = Join-Path $tmp "exiftool.zip"
    $urls = @(
        "https://sourceforge.net/projects/exiftool/files/exiftool-${ver}_64.zip/download",
        "https://exiftool.org/exiftool-${ver}_64.zip"
    )
    $ok = $false
    foreach ($u in $urls) {
        try {
            Invoke-WebRequest -UseBasicParsing -UserAgent "Wget" -Uri $u -OutFile $ezip
            $sig = [System.IO.File]::ReadAllBytes($ezip)[0..1]
            if ($sig[0] -eq 0x50 -and $sig[1] -eq 0x4B) { $ok = $true; break }
            Write-Warning "exiftool: $u no devolvió un ZIP"
        } catch {
            Write-Warning "exiftool: falló $u ($_)"
        }
    }
    if (-not $ok) { throw "no se pudo descargar exiftool $ver" }
    Expand-Archive -Force $ezip "$tmp\exif"
    $root = (Get-ChildItem -Recurse "$tmp\exif" -Filter "exiftool*.exe" | Select-Object -First 1).Directory.FullName
    New-Item -ItemType Directory -Force -Path "$Dest\exiftool" | Out-Null
    Copy-Item -Recurse "$root\*" "$Dest\exiftool\"
    Get-ChildItem "$Dest\exiftool" -Filter "exiftool*.exe" | Rename-Item -NewName "exiftool.exe"
    Write-Host "exiftool $ver incluido"
} catch {
    # Anotación visible en el resumen de GitHub Actions: antes el fallo pasaba desapercibido
    Write-Host "::warning title=exiftool::No se pudo incluir exiftool en la versión de Windows: $_"
    Write-Warning "No se pudo incluir exiftool: $_"
}
Get-ChildItem -Recurse $Dest | Select-Object -First 40 | ForEach-Object { Write-Host $_.FullName }
