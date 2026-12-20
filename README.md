<p align="center"><img src="docs/banner.png" alt="SourceDrop - Media Converter" width="100%"></p>

<p align="center"><img src="docs/screenshot.png" alt="SourceDrop screenshot" width="820"></p>

**SourceDrop** is a free Windows app that saves a video, audio track, playlist or album link to your PC, in the best quality the source offers. Everything runs locally: no account, no server, no tracking.

### Download
- Shows the source's highest resolution, frame rate, codecs and estimated size before you download
- **Source quality** mode keeps the original codecs (no re-encoding); optional MP4 conversion, or audio as MP3 / WAV / FLAC / M4A / original
- Playlists and albums download into their own folder
- Trim a start and end time, pause / resume / cancel, MP3 bitrate choice and loudness normalization
- Embeds cover art, tags and chapters; optional English subtitles and YouTube SponsorBlock skipping
- Choose the file name style (`Title [id]`, `Artist - Title`, `Title only`)

### Convenience
- Batch queue with per-item progress; paste several links at once or drag links onto the window
- Library with search, open and download-again, and a warning before saving the same link twice
- Optional clipboard watcher, finish notification, proxy and speed limit
- Optional browser cookies for sites that need a login (off by default)
- English and Dutch interface
- Updates yt-dlp by itself (hash-checked download from PyPI) so sites keep working
- FFmpeg is built in; nothing else to install

### Sites
Powered by [yt-dlp](https://github.com/yt-dlp/yt-dlp), so it works with the many sites yt-dlp supports. The app shows YouTube, Vimeo, Twitch, TikTok, SoundCloud, Bandcamp, Mixcloud, Facebook, Instagram, X, Reddit, Dailymotion, Rumble and Kick. Some sites (Instagram, X, private videos) may need the cookie option, and a site can break until yt-dlp ships a fix (Audiomack currently does not work in yt-dlp).

## Download

Get the latest `SourceDrop-vX.Y.Z-win64.zip` from the [Releases](https://github.com/Wouter-Mol/SourceDrop/releases) page, unzip it, and run `SourceDrop.exe`.

The EXE is **not code-signed**, so Windows SmartScreen may warn on first launch: click *More info* → *Run anyway*. Compare the zip against the `.sha256` file on the release page if you want to verify it.

If a site stops working, download the newest release (Settings → *Check for updates* in the app). Sites change often and yt-dlp is updated to match.

## Run from source

Requires Python 3.11+ on Windows.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

## Build the EXE

```powershell
.\build.ps1
```

This creates `release\SourceDrop-vX.Y.Z-win64.zip` and its SHA-256 checksum. `requirements-lock.txt` holds the tested versions.

## Responsible use

SourceDrop does not bypass DRM, logins or paywalls. It does not use your browser cookies unless you switch that on yourself in Settings. You are responsible for only downloading content you own or are permitted to download, and for following the terms of the sites you use. Not affiliated with or endorsed by YouTube, Vimeo, Twitch, TikTok, SoundCloud, Bandcamp, Mixcloud, Instagram, X, Reddit, Dailymotion, Rumble, Kick, Meta or any other platform; their names and logos belong to their owners.

## License

Copyright (c) 2026 SourceDrop, made by Wouter Mol.
Licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE.txt): free for personal, educational, research and non-profit use. **Commercial use is not permitted** without a separate license from the author.

Third-party components keep their own licenses, see [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt). Contributions are welcome, see [CONTRIBUTING.md](CONTRIBUTING.md).
