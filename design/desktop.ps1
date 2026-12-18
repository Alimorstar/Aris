# Build the existing Tauri relay with an isolated frontend and target directory.
param([switch]$StageOnly)
$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
$stage = Join-Path $repo '.temp/aris-design-web'
$target = Join-Path $repo '.temp/aris-design-target'
New-Item -ItemType Directory -Force -Path "$stage/assets" | Out-Null
foreach ($name in 'app.css','app.js','manage.css','manage.js','backend.js','canvas.css','canvas.js','editor.css','editor.js','shell.js','theme.js','manual.html','assets/codemirror.js','assets/licenses.txt') {
  Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination (Join-Path $stage $name)
}
$html = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'index.html')).Replace('<html lang="zh-CN">','<html lang="zh-CN" data-runtime="desktop">')
[IO.File]::WriteAllText((Join-Path $stage 'index.html'),$html)
if ($StageOnly) { return }
$previous = $env:TAURI_CONFIG
Push-Location (Join-Path $repo 'ui/gpt/src-tauri')
try {
  $env:TAURI_CONFIG = @{ build = @{ frontendDist = $stage }; identifier = 'app.aris.design' } | ConvertTo-Json -Compress
  cargo build --release --locked --bin ArisUI --target-dir $target
  if ($LASTEXITCODE -ne 0) { throw 'Desktop build failed' }
  Copy-Item -LiteralPath "$target/release/ArisUI.exe" -Destination (Join-Path $PSScriptRoot 'ArisUI.exe')
} finally {
  Pop-Location
  $env:TAURI_CONFIG = $previous
}
