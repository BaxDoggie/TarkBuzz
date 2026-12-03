# Build dist\TarkBuzz.exe, a single windowed executable that needs no Python.
#
# Usage (from the repository folder, in PowerShell):
#   powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
#
# The build environment and PyInstaller's working files live in
# %LOCALAPPDATA%\TarkBuzz-build, outside the repository (and outside
# OneDrive), so your normal Python install is left alone. Only the finished
# exe is written to dist\.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$buildRoot = Join-Path $env:LOCALAPPDATA "TarkBuzz-build"
$venv = Join-Path $buildRoot "venv"
$python = Join-Path $venv "Scripts\python.exe"

if (-not (Test-Path $python)) {
    py -3.13 -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw "Could not create the build environment (is Python 3.13 installed?)" }
}

& $python -m pip install --upgrade pip
& $python -m pip install -r requirements.txt pyinstaller==6.22.3
if ($LASTEXITCODE -ne 0) { throw "Installing build dependencies failed" }

& $python -m unittest discover -s tests
if ($LASTEXITCODE -ne 0) { throw "Tests failed; not building" }

& $python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name TarkBuzz `
    --icon "$PSScriptRoot\assets\TarkBuzz.ico" `
    --workpath (Join-Path $buildRoot "work") `
    --specpath $buildRoot `
    --distpath dist `
    --collect-submodules dxcam `
    --collect-submodules buttplug `
    --add-data "$PSScriptRoot\assets;assets" `
    TarkBuzz_gui.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

Write-Host "Built dist\TarkBuzz.exe"
