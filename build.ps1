# Builds dist\SourceDrop.exe and a release zip with checksum. Run from the repo root.
$ErrorActionPreference = 'Stop'
$version = (Select-String -Path app.py -Pattern "APP_VERSION = '(.+)'").Matches[0].Groups[1].Value
if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements-lock.txt -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw 'pip install failed' }
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --onefile --windowed --icon icon.ico `
  --version-file version_info.txt --add-data "icon.ico;." --add-data "logo.png;." `
  --add-data "assets/platforms/*.png;assets/platforms" `
  --collect-all yt_dlp --collect-all imageio_ffmpeg --collect-all customtkinter --collect-all tkinterdnd2 --name SourceDrop app.py
$out = "release\SourceDrop-v$version"
New-Item -ItemType Directory -Force $out | Out-Null
Copy-Item dist\SourceDrop.exe, LICENSE.txt, THIRD_PARTY_NOTICES.txt $out -Force
Compress-Archive "$out\*" "release\SourceDrop-v$version-win64.zip" -Force
$hash = (Get-FileHash "release\SourceDrop-v$version-win64.zip" -Algorithm SHA256).Hash.ToLower()
"$hash  SourceDrop-v$version-win64.zip" | Set-Content "release\SourceDrop-v$version-win64.zip.sha256" -Encoding ascii
Write-Host "Done: release\SourceDrop-v$version-win64.zip`nSHA-256: $hash"

