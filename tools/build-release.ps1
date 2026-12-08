# Builds the MyDJ installer: app/src-tauri/target/release/bundle/nsis/MyDJ_<version>_x64-setup.exe
# Needs Node, Rust and uv (https://docs.astral.sh/uv/). The installer carries uv.exe, which sets the
# engine up on the user's PC at first launch.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$uv = (Get-Command uv -ErrorAction Stop).Source
New-Item -ItemType Directory -Force "$root\app\src-tauri\bin" | Out-Null
Copy-Item $uv "$root\app\src-tauri\bin\uv.exe" -Force
Push-Location "$root\app"
try {
    npm ci
    npx tauri build --config src-tauri/tauri.release.conf.json
} finally {
    Pop-Location
}
