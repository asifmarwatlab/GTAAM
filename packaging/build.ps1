# Builds dist\GTAAM\GTAAM.exe and dist\GTAAM.zip
# Run from anywhere:   powershell -ExecutionPolicy Bypass -File packaging\build.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)          # the project root

if (-not (Test-Path .venv)) { py -3.13 -m venv .venv }
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements-build.txt
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

& $py -m PyInstaller packaging\gtaam.spec --noconfirm --clean --distpath dist --workpath build
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

# Sample data so a tester can start at once (copied only if the files exist on this computer)
$sample = "dist\GTAAM\sample_data"
New-Item -ItemType Directory -Force $sample | Out-Null
foreach ($f in @("D:\New\arcmap_test\ALPSMLC30_N033E073_DSM.tif",
                 "D:\New\arcmap_test\basemap\basemap_73-74E_33-34N.tiff")) {
    if (Test-Path $f) { Copy-Item $f $sample } else { Write-Warning "sample file not found: $f" }
}
Copy-Item packaging\README_FIRST.txt dist\GTAAM\README_FIRST.txt

# Zip it. The virus scanner may still be looking at the new files, so try a few times.
$zip = "dist\GTAAM.zip"
$made = $false
for ($i = 1; $i -le 6 -and -not $made; $i++) {
    try {
        if (Test-Path $zip) { Remove-Item $zip -Force }
        Compress-Archive -Path dist\GTAAM -DestinationPath $zip -ErrorAction Stop
        $made = $true
    } catch {
        Write-Host "Zip attempt $i failed (files busy), waiting 10 seconds..."
        Start-Sleep -Seconds 10
    }
}
if (-not $made) { Write-Warning "Could not make the zip. The app is ready in dist\GTAAM - zip that folder by hand." }
Write-Host "Done: dist\GTAAM\GTAAM.exe"
