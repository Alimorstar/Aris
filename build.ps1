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

# Exit code 1 is EXPECTED on a clean machine (no backend running) - the old code
# threw here and made packaging fail every time. Accept 0 (backend reachable), and
# accept 1 only if stderr says "cannot connect" (U+8FDE U+4E0D U+4E0A, built from
# char codes so this file stays pure ASCII - PS 5.1 cannot parse non-ASCII).
$cannotConnect = [string]::Join("", [char[]](0x8FDE, 0x4E0D, 0x4E0A))

$prevEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"   # native stderr + 2>&1 must not become a terminating error
$smokeOut = (& $exe list 2>&1 | Out-String)
$smokeCode = $LASTEXITCODE
$ErrorActionPreference = $prevEap

if ($smokeCode -eq 0) {
    Write-Output "smoke: backend reachable (exit 0)"
} elseif ($smokeCode -eq 1 -and $smokeOut.Contains($cannotConnect)) {
    Write-Output "smoke: no backend running (exit 1, stderr says cannot connect) - OK"
} else {
    throw "packaged exe smoke test failed (exit $smokeCode): $smokeOut"
}

$size = (Get-ChildItem -Recurse -File (Join-Path $root "dist\Aris") |
         Measure-Object -Property Length -Sum).Sum / 1MB
Write-Output ("== done: {0}  ({1:N1} MB) ==" -f $exe, $size)
Write-Output "deploy: copy dist\Aris somewhere, then run Aris.exe"
