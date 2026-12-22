<p align="center"><img src="docs/banner.png" alt="SourceDrop - Media Converter" width="100%"></p>

<p align="center"><img src="docs/screenshot.png" alt="SourceDrop screenshot" width="820"></p>

**SourceDrop** is a free Windows app that saves a video, audio track, playlist or album link to your PC, in the best quality the source offers. Everything runs locally: no account, no server, no tracking.

### Download
- Shows the source's highest resolution, frame rate, codecs and estimated size before you download
- **Source quality** mode keeps the original codecs (no re-encoding); or choose MP4 (H.264 + AAC, plays everywhere), or audio as MP3 / WAV / FLAC / M4A / original
- Playlists and albums download into their own folder, also from a video link that is part of a YouTube playlist; choose which items you want
- Trim a start and end time, pause / resume / cancel, MP3 bitrate choice and loudness normalization
- Embeds cover art, tags and chapters; optional subtitles in the language you choose, and YouTube SponsorBlock skipping
- Choose the file name style (`Title [id]`, `Artist - Title`, `Title only`)

### Convenience
- Up to three downloads at once
- Batch queue with per-item progress that is kept when you close the app; paste several links at once, drag links onto the window, or add more while downloading
- Library with search, open and download-again, and a warning before saving the same link twice
- Optional clipboard watcher, finish notification, proxy and speed limit
- Optional browser cookies or a cookies.txt file for sites that need a login (off by default). Firefox works best; Chrome, Edge and Brave often block access to their cookies
- English and Dutch interface
- Browser button that sends the page you are on to SourceDrop (Settings → *Add browser button*)
- Updates itself with one click, after checking the new version
- Updates yt-dlp by itself (hash-checked download from PyPI) so sites keep working
- FFmpeg and Deno are built in; nothing else to install

### Sites
Powered by [yt-dlp](https://github.com/yt-dlp/yt-dlp), so it works with the many sites yt-dlp supports. The app shows YouTube, Vimeo, Twitch, TikTok, SoundCloud, Bandcamp, Mixcloud, Facebook, Instagram, X, Reddit, Dailymotion, Rumble and Kick. Some sites (Instagram, X, Vimeo, private videos) may need the cookie option, and a site can break until yt-dlp ships a fix (Audiomack currently does not work in yt-dlp).

## Download

From the [Releases](https://github.com/Wouter-Mol/SourceDrop/releases) page, get one of these:

- `SourceDrop-vX.Y.Z-Setup.exe` installs SourceDrop for your Windows account, with a Start menu shortcut. No admin rights needed; remove it through Windows' list of apps.
- `SourceDrop-vX.Y.Z-win64.zip` is the portable version: unzip it and run `SourceDrop.exe`.

The EXE is **not code-signed**, so Windows SmartScreen may warn on first launch: click *More info* → *Run anyway*. Compare the file against its `.sha256` file on the release page if you want to verify it.

If a site stops working, get the newest version (Settings → *Check for updates* in the app). Sites change often and yt-dlp is updated to match.

## Run from source

Requires Python 3.11+ on Windows.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

## Test

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest tests
```

The tests generate their own media and serve it locally, so they need no internet.

## Build the EXE

```powershell
.\build.ps1
```

This runs the tests, builds the EXE, lets the EXE test itself and creates the zip and the setup in `release`, each with its SHA-256 checksum. Upload all four files to the GitHub release: the app needs the zip and its `.sha256` file to update itself. `requirements-lock.txt` holds the tested versions.

## Responsible use

SourceDrop does not bypass DRM, logins or paywalls. It does not use your browser cookies unless you switch that on yourself in Settings. You are responsible for only downloading content you own or are permitted to download, and for following the terms of the sites you use. Not affiliated with or endorsed by YouTube, Vimeo, Twitch, TikTok, SoundCloud, Bandcamp, Mixcloud, Instagram, X, Reddit, Dailymotion, Rumble, Kick, Meta or any other platform; their names and logos belong to their owners.

## License

Copyright (c) 2026 SourceDrop, made by Wouter Mol.
Licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE.txt): free for personal, educational, research and non-profit use. **Commercial use is not permitted** without a separate license from the author.

Third-party components keep their own licenses, see [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt). Contributions are welcome, see [CONTRIBUTING.md](CONTRIBUTING.md).
