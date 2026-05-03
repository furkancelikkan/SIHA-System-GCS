# AQUILA: requirements kurulumu (pytest PATH sorunu icin: python -m pytest kullanin)
$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $root
python -m pip install --upgrade pip
python -m pip install -r (Join-Path $root "requirements.txt")
Write-Host ""
Write-Host "Tamam. Testler:  python -m pytest tests -v" -ForegroundColor Green
Write-Host "GCS arayuzu:     python gui_main.py" -ForegroundColor Green
