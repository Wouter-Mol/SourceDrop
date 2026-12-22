# Builds dist\SourceDrop.exe and a release zip with checksum. Run from the repo root.
$ErrorActionPreference = 'Stop'
$version = (Select-String -Path app.py -Pattern "APP_VERSION = '(.+)'").Matches[0].Groups[1].Value
if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements-lock.txt -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw 'pip install failed' }
.\.venv\Scripts\python.exe -m pytest tests -q
if ($LASTEXITCODE -ne 0) { throw 'tests failed' }
$deno = .\.venv\Scripts\python.exe -c "import deno; print(deno.find_deno_bin())"
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --onefile --windowed --icon icon.ico `
  --version-file version_info.txt --add-data "icon.ico;." --add-data "logo.png;." --add-data "LICENSE.txt;." --add-data "THIRD_PARTY_NOTICES.txt;." `
  --add-data "assets/platforms/*.png;assets/platforms" --add-binary "$deno;." `
  --collect-all yt_dlp --collect-all yt_dlp_ejs --collect-all curl_cffi --collect-all imageio_ffmpeg --collect-all customtkinter --collect-all tkinterdnd2 --name SourceDrop app.py
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed' }
$report = "$PWD\build\self-test.json"
Remove-Item $report -ErrorAction SilentlyContinue
$test = Start-Process dist\SourceDrop.exe -ArgumentList '--self-test', "`"$report`"" -Wait -PassThru
if ($test.ExitCode -ne 0) { throw "The built EXE failed its self-test, see $report" }
$out = "release\SourceDrop-v$version"
New-Item -ItemType Directory -Force $out | Out-Null
Copy-Item dist\SourceDrop.exe, LICENSE.txt, THIRD_PARTY_NOTICES.txt $out -Force
Compress-Archive "$out\*" "release\SourceDrop-v$version-win64.zip" -Force
$hash = (Get-FileHash "release\SourceDrop-v$version-win64.zip" -Algorithm SHA256).Hash.ToLower()
"$hash  SourceDrop-v$version-win64.zip" | Set-Content "release\SourceDrop-v$version-win64.zip.sha256" -Encoding ascii
# The setup is the same program: under a name with "Setup" in it, it installs itself.
$setup = "SourceDrop-v$version-Setup.exe"
Copy-Item dist\SourceDrop.exe "release\$setup" -Force
"$((Get-FileHash "release\$setup" -Algorithm SHA256).Hash.ToLower())  $setup" | Set-Content "release\$setup.sha256" -Encoding ascii
Write-Host "Done: release\SourceDrop-v$version-win64.zip`nSHA-256: $hash"

