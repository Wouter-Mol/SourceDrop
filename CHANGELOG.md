# Changelog

## 2.2.0 - 2026-12-22
Fixed
- **Video downloads in source quality (MKV) failed with "ffprobe not found"** when cover art was on, which is the default. Subtitles and SponsorBlock failed for the same reason.
- MP4 downloads could contain VP9/AV1 video with Opus audio, which many devices cannot play. They are now always H.264 + AAC. Sources that already are H.264 are copied without re-encoding.
- Trimming the same video twice, or choosing "Download anyway", silently returned the first file. New copies get their own name.
- Converting to MP3 and other formats could delete an earlier download of the same video in its original format.
- Analyzing a link now uses your cookies and proxy, as downloading already did.
- Playlist downloads no longer leave a loose cover image in the folder.
- Unreadable browser cookies no longer block public videos; SourceDrop continues without them.
- Links removed from a running queue are skipped, and a single failed queue item is marked as failed.
- Playlist links added to the queue without analyzing get their own folder, and unavailable items are reported.
- "Original audio" saved a video file on sites without a separate audio track. It now always saves only the sound, still without converting it.
- Loudness normalization now also works when the source already has the chosen format.
- Cancel works during conversion and trimming, and cleans up temporary files.
- Updating yt-dlp no longer breaks downloads until the restart, and the matching YouTube scripts are updated too.

Added
- **Two or three downloads at once** (Settings, two by default). The speed limit is shared between them.
- **Choose items** from a playlist or album instead of downloading all of it.
- **Update SourceDrop from inside the app.** The new version is checked and tried out before it replaces the old one.
- **Setup file**, or "Install on this PC" in Settings: adds SourceDrop to the Start menu, without admin rights. Remove it through Windows' list of apps.
- **Browser button** that sends the page you are on to SourceDrop.
- Deno (the JavaScript runtime yt-dlp needs for YouTube) and browser impersonation (needed by some sites) are built in.
- Add links while a download is running; the queue is kept when you close the app.
- Pause and cancel on the queue page, conversion progress, and time left.
- "Load whole playlist" for a YouTube video that is part of a playlist.
- Subtitle language choice, and a cookies.txt file as an alternative to browser cookies.
- Remove single items from the library; missing files are shown as such.
- Notice in the sidebar when a new SourceDrop version is available (checked at most twice a day; can be switched off).
- Right-click menu in text fields, and Enter to analyze.
- Complete Dutch translation, chosen automatically on a Dutch Windows.
- Automated tests, and a self-test of the finished EXE during the build.

## 2.1.0 - 2026-12-21
- Bandcamp, Mixcloud, Instagram, X, Reddit, Dailymotion, Rumble and Kick added to the platform strip.
- Playlist and album links are now supported (saved into their own folder).
- Cover art, tags and chapters embedded by default; optional English subtitles and SponsorBlock (YouTube).
- File name templates, clipboard watcher and automatic yt-dlp updates (Settings).
- Pause, resume and cancel downloads; per-item queue progress; failed queue items no longer stop the rest.
- Trim by start/end time; MP3 bitrate choice and loudness normalization.
- Drag-and-drop links, multi-link paste into the queue, library search / open / download again, duplicate warning.
- Opt-in browser cookies, proxy and speed limit; finish notification; remembers window size and last format.
- Dutch translation of the main interface (restart to apply).

## 2.0.4 - 2026-12-19
- Complete UI redesign: sidebar, link card with platform icons, source details with thumbnail, format and quality pickers.
- Batch queue, download library and settings pages.
- Plain-language error dialogs (replaces raw error pop-ups).
- Standalone Windows EXE with app icon and version info; no Python install needed.
- In-app *Check for updates* (Settings) that looks for new GitHub releases.
- Licensed under PolyForm Noncommercial 1.0.0.

