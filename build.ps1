# Build Aris 2.0 into dist/Aris (directory build, not one-file).
#
# Usage:
#   .\build.ps1                    # build with default python
#   .\build.ps1 -Python "C:\path\to\python.exe"
#   .\build.ps1 -Clean             # wipe build/ and dist/ first
#
# NOTE: keep this file pure ASCII. Windows PowerShell 5.1 fails to parse
# scripts that contain non-ASCII characters.

param(
    [string]$Python = "",
    [switch]$Clean
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

if (-not $Python) { $Python = "python" }

Write-Output "== Aris 2.0 build =="
Write-Output "root   : $root"
Write-Output "python : $Python"

& $Python -c "import sys; print('version:', sys.version.split()[0])"
if ($LASTEXITCODE -ne 0) { throw "python not runnable: $Python" }

& $Python -m PyInstaller --version | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller is not installed. Run: $Python -m pip install pyinstaller"
}

if ($Clean) {
    foreach ($dir in @("build", "dist")) {
        if (Test-Path $dir) {
            Write-Output "removing $dir"
            Remove-Item -Recurse -Force $dir
        }
    }
}

Write-Output "== running self tests before packaging =="
& $Python tools\run_tests.py
if ($LASTEXITCODE -ne 0) { throw "self tests failed - not packaging" }

Write-Output "== running docs check =="
& $Python tools\docs_check.py
if ($LASTEXITCODE -ne 0) { throw "docs check failed - not packaging" }

Write-Output "== running size check =="
& $Python tools\size_check.py --all
if ($LASTEXITCODE -ne 0) { throw "size check failed - not packaging" }

Write-Output "== PyInstaller =="
& $Python -m PyInstaller --noconfirm Aris.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$exe = Join-Path $root "dist\Aris\Aris.exe"
if (-not (Test-Path $exe)) { throw "expected output missing: $exe" }

Write-Output "== smoke test =="
& $exe version
if ($LASTEXITCODE -ne 0) { throw "packaged exe cannot run 'version'" }

& $exe list
if ($LASTEXITCODE -ne 0) { throw "packaged exe cannot reach backend (expected if none running)" }

$size = (Get-ChildItem -Recurse -File (Join-Path $root "dist\Aris") |
         Measure-Object -Property Length -Sum).Sum / 1MB
Write-Output ("== done: {0}  ({1:N1} MB) ==" -f $exe, $size)
Write-Output "deploy: copy dist\Aris somewhere, then run Aris.exe"
