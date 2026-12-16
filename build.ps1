$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) {
    Write-Error "Python was not found. Install Python 3.12 and add it to PATH."
    exit 1
}

& python -m PyInstaller --version *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Error "PyInstaller is missing. Run: python -m pip install -r requirements-dev.txt"
    exit 1
}

& python -m PyInstaller --noconfirm --clean EncodeHashTool.spec
if ($LASTEXITCODE -ne 0) {
    Write-Error "PyInstaller build failed."
    exit $LASTEXITCODE
}

$exe = Join-Path $PSScriptRoot "dist\EncodeHashTool.exe"
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) {
    Write-Error "Build finished but dist\EncodeHashTool.exe was not found."
    exit 1
}

$hash = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
$sums = Join-Path $PSScriptRoot "dist\SHA256SUMS.txt"
Set-Content -LiteralPath $sums -Value "$hash  EncodeHashTool.exe" -Encoding ASCII

Write-Host ""
Write-Host "Build complete: $exe"
Write-Host "SHA256: $hash"
