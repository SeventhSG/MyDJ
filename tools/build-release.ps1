# Builds the MyDJ installer: app/src-tauri/target/release/bundle/nsis/MyDJ_<version>_x64-setup.exe
# and its checksum file MyDJ_<version>_x64-setup.exe.sha256. Attach both to the GitHub release:
# installed copies update themselves only to an installer whose checksum is published with it.
# Needs Node, Rust and uv (https://docs.astral.sh/uv/). The installer carries uv.exe, which sets the
# engine up on the user's PC at first launch.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$uv = (Get-Command uv -ErrorAction Stop).Source
New-Item -ItemType Directory -Force "$root\app\src-tauri\bin" | Out-Null
Copy-Item $uv "$root\app\src-tauri\bin\uv.exe" -Force
# Keeps the builder's Windows user folder out of the paths compiled into the binary.
$env:CARGO_ENCODED_RUSTFLAGS = "--remap-path-prefix=$env:USERPROFILE=~"
Push-Location "$root\app"
try {
    npm ci
    npx tauri build --config src-tauri/tauri.release.conf.json
} finally {
    Pop-Location
}
$version = (Get-Content "$root\app\src-tauri\tauri.conf.json" -Raw | ConvertFrom-Json).version
$exe = "$root\app\src-tauri\target\release\bundle\nsis\MyDJ_${version}_x64-setup.exe"
$hash = (Get-FileHash $exe -Algorithm SHA256).Hash.ToLower()
# sha256sum format; written without a BOM so any tool reads it.
[System.IO.File]::WriteAllText("$exe.sha256", "$hash  MyDJ_${version}_x64-setup.exe`n")
Write-Host "Built $exe"
Write-Host "SHA-256 $hash"
