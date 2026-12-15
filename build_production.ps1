# Build OUT DAL for production on Windows.
# Put app.ico in the project root, then run:
#   powershell -ExecutionPolicy Bypass -File .\build_production.ps1

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

foreach ($file in @("main.py", "config.py", "requirements.txt", "app.ico")) {
    if (-not (Test-Path ".\$file")) {
        throw "$file not found. Put this script and app.ico in the project root."
    }
}

function Test-PythonCommand {
    param([string[]]$Command)
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $cmdArgs = @(); if ($Command.Count -gt 1) { $cmdArgs = $Command[1..($Command.Count - 1)] }
        & $Command[0] @cmdArgs -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" 2>$null | Out-Null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    } finally {
        $ErrorActionPreference = $previous
    }
}

if (-not (Test-Path ".\.venv\Scripts\python.exe")) {
    $creator = $null
    foreach ($version in @("-3.12", "-3.11", "-3")) {
        if (Test-PythonCommand @("py", $version)) { $creator = @("py", $version); break }
    }
    if (-not $creator -and (Test-PythonCommand @("python"))) {
        $creator = @("python")
    }
    if (-not $creator) {
        throw "No Python 3.10+ runtime found. Install Python 3.12 (64-bit) from python.org, tick 'py launcher' and 'Add python.exe to PATH', then run this script again."
    }
    Write-Host "Creating .venv with $($creator -join ' ') ..."
    $creatorArgs = @(); if ($creator.Count -gt 1) { $creatorArgs = $creator[1..($creator.Count - 1)] }
    & $creator[0] @creatorArgs -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Could not create .venv." }
}

$python = ".\.venv\Scripts\python.exe"
& $python -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed." }
& $python -m pip install -r requirements.txt pyinstaller
if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed." }

# No config patching: config.py detects the frozen EXE itself
# (D drive + no sample data), and the smoke test enables the
# simulated scanner through an environment variable.
$env:OUT_DAL_SIMULATE = "1"
try {
    Write-Host "Running smoke test (simulated scanner) ..."
    & $python tests\smoke_test.py
    if ($LASTEXITCODE -ne 0) { throw "Smoke test failed. EXE was not built." }
}
finally {
    Remove-Item Env:OUT_DAL_SIMULATE -ErrorAction SilentlyContinue
}

# Bundle Tesseract (exe + DLLs + ara/fra/eng/osd data) inside the EXE
# folder when it is installed on this build PC, so the production PC
# needs no separate Tesseract install.
$pyinstallerArgs = @("--noconfirm", "--clean", "--windowed",
    "--name", "OUT_DAL", "--icon", "app.ico",
    "--hidden-import", "fitz", "--hidden-import", "openpyxl",
    "--hidden-import", "win32com.client")
$tessDir = "C:\Program Files\Tesseract-OCR"
if (Test-Path "$tessDir\tesseract.exe") {
    $stage = Join-Path $PSScriptRoot "build_tesseract"
    if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
    New-Item -ItemType Directory -Path "$stage\tessdata" | Out-Null
    Copy-Item "$tessDir\tesseract.exe" $stage
    Copy-Item "$tessDir\*.dll" $stage -ErrorAction SilentlyContinue
    foreach ($lang in @("ara", "fra", "eng", "osd")) {
        $data = "$tessDir\tessdata\$lang.traineddata"
        if (Test-Path $data) { Copy-Item $data "$stage\tessdata" }
        else { Write-Host "WARNING: $lang.traineddata missing, OCR language unavailable." }
    }
    $pyinstallerArgs += @("--add-data", "$stage;tesseract")
    Write-Host "Bundling Tesseract from $tessDir"
} else {
    Write-Host "WARNING: Tesseract not found on this PC; EXE will need it installed separately."
}

Write-Host "Building EXE ..."
& $python -m PyInstaller @pyinstallerArgs main.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed." }

$exe = Join-Path $PSScriptRoot "dist\OUT_DAL\OUT_DAL.exe"
if (-not (Test-Path $exe)) { throw "Build finished but the EXE was not found: $exe" }

Write-Host ""
Write-Host "DONE: $exe"
Write-Host "Copy the WHOLE dist\OUT_DAL folder to the production PC (not the EXE alone)."
Write-Host "Production data folder is on drive D: (outgoing-mail folder: D:\DAL OUTBOX)."
