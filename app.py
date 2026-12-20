"""SourceDrop - local media downloader and converter. No server or account required.

Copyright (c) 2026 SourceDrop, made by Wouter Mol.
Licensed under PolyForm Noncommercial 1.0.0; see LICENSE.txt.
"""
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from io import BytesIO
from pathlib import Path
from urllib.parse import urlparse
import tkinter as tk
from tkinter import filedialog, messagebox
import customtkinter as ctk
from PIL import Image, ImageDraw, ImageFont
import yt_dlp
import imageio_ffmpeg
try:
    from tkinterdnd2 import TkinterDnD, DND_TEXT
except Exception:
    TkinterDnD = DND_TEXT = None
import hashlib
import re

YTDLP_DIR = Path(os.environ.get('APPDATA', Path.home())) / 'SourceDrop' / 'yt-dlp'


def _wheel_version(path):
    return tuple(int(n) for n in re.findall(r'\d+', path.name.split('-')[1]))


def _load_downloaded_ytdlp():
    """Prefer a newer yt-dlp wheel saved by the in-app updater over the bundled copy."""
    global yt_dlp
    try:
        wheels = sorted(YTDLP_DIR.glob('yt_dlp-*.whl'), key=_wheel_version)
        if not wheels or _wheel_version(wheels[-1]) <= tuple(int(n) for n in re.findall(r'\d+', yt_dlp.version.__version__)):
            return
        sys.path.insert(0, str(wheels[-1]))
        try:
            for name in [m for m in sys.modules if m == 'yt_dlp' or m.startswith('yt_dlp.')]:
                del sys.modules[name]
            import yt_dlp as newer
            yt_dlp = newer
        except Exception:
            sys.path.remove(str(wheels[-1]))
            for name in [m for m in sys.modules if m == 'yt_dlp' or m.startswith('yt_dlp.')]:
                del sys.modules[name]
            import yt_dlp as original
            yt_dlp = original
    except Exception:
        pass


_load_downloaded_ytdlp()

try:  # FFmpeg is bundled and passed via ffmpeg_location, but yt-dlp only looks for it on PATH when checking partial downloads
    from yt_dlp.downloader.external import FFmpegFD
    FFmpegFD.available = classmethod(lambda cls, path=None: True)
except Exception:
    pass

APP_VERSION = '2.1.0'
GITHUB_REPO = 'Wouter-Mol/SourceDrop'
RELEASES_URL = f'https://github.com/{GITHUB_REPO}/releases'

# ---------------------------------------------------------------- palette
BG, SIDEBAR, CARD, FIELD = '#0c1420', '#0d1824', '#101b2a', '#15212f'
BORDER, BORDER_SOFT = '#1f2c3e', '#182435'
TEXT, MUTED, ACCENT, ACCENT_HOVER = '#eaf1fb', '#8d9db3', '#2ee0a4', '#56ebb9'
NAV_ACTIVE = '#15222f'
FONT = 'Segoe UI'
ICONS = 'Segoe Fluent Icons'
G = dict(download='\uE896', queue='\uE14C', library='\uE8B7', settings='\uE713', paste='\uE77F',
         clear='\uE711', folder='\uED25', check='\uE73E', trash='\uE74D', reveal='\uE8A7')

VIDEO_FORMATS = {'MKV · Source quality (keep original codecs)': 'Video · source quality',
                 'MP4 · Converted (H.264 + AAC, widest compatibility)': 'Video · MP4'}
AUDIO_FORMATS = {'Original audio (no conversion)': 'Audio · original',
                 'MP3 · 320 kbps': 'Audio · MP3', 'WAV · Uncompressed': 'Audio · WAV',
                 'FLAC · Lossless': 'Audio · FLAC', 'M4A · AAC': 'Audio · M4A'}
PLATFORMS = ['youtube', 'vimeo', 'twitch', 'tiktok', 'soundcloud', 'bandcamp', 'mixcloud', 'facebook',
             'instagram', 'x', 'reddit', 'dailymotion', 'rumble', 'kick']
TEMPLATES = {'Title [id]': '%(title).160s [%(id)s]', 'Artist - Title': '%(artist,uploader|Unknown)s - %(title).140s',
             'Title only': '%(title).160s'}
SPONSOR_CATEGORIES = ['sponsor', 'selfpromo', 'interaction', 'intro', 'outro']
DEFAULTS = dict(open_after=True, watch_clipboard=False, embed_meta=True, subtitles=False, sponsorblock=False,
                auto_update=True, template='Title [id]', mp3_bitrate='320', normalize=False, cookies='Off',
                proxy='', limit='', notify=True, language='English', last_mode='Video', last_format='', width=0, height=0)
NL = {
    'Downloader': 'Downloaden', 'Batch Queue': 'Wachtrij', 'Downloads & Library': 'Downloads & bibliotheek', 'Settings': 'Instellingen',
    'Media Converter': 'Mediaconverter', 'Save it your way.': 'Sla het op zoals jij wilt.',
    'Video or audio. Original quality, straight to your PC.': 'Video of audio. Originele kwaliteit, direct naar je pc.',
    'Original Quality  •  No Re-encoding': 'Originele kwaliteit  •  Geen hercodering',
    'MEDIA LINK': 'MEDIALINK', 'and 1000+ more': 'en 1000+ meer', 'Analyze Link': 'Link analyseren',
    'https://  —  paste a media link': 'https://  —  plak een medialink', 'Verified Source': 'Bron geverifieerd',
    'Analyze a link to see its quality': 'Analyseer een link om de kwaliteit te zien',
    'Video': 'Video', 'Audio Only': 'Alleen audio', 'OUTPUT FORMAT': 'UITVOERFORMAAT', 'VIDEO QUALITY': 'VIDEOKWALITEIT',
    'SAVE TO': 'OPSLAAN IN', 'Browse…': 'Bladeren…', 'Open Folder': 'Map openen', 'Download & Convert': 'Downloaden & converteren',
    'Add to queue': 'Aan wachtrij toevoegen', 'Open folder on completion': 'Map openen na afloop',
    'TRIM (OPTIONAL)': 'INKORTEN (OPTIONEEL)', 'Start (0:00)': 'Start (0:00)', 'End (1:30)': 'Einde (1:30)',
    'Resolution': 'Resolutie', 'Frame Rate': 'Framerate', 'Format': 'Formaat', 'Est. Size': 'Gesch. grootte',
    'Status: Paste a link, then analyze it.': 'Status: Plak een link en analyseer hem.',
    'Ready  •  Lossless conversion active': 'Klaar  •  Verliesvrije conversie actief',
    'Ready  •  Re-encoding enabled': 'Klaar  •  Hercoderen ingeschakeld',
    'Audio uses the best available source audio. WAV / FLAC do not restore lost quality.': 'Audio gebruikt de best beschikbare bronaudio. WAV / FLAC herstellen geen verloren kwaliteit.',
    'MP4 re-encodes to H.264 for broad compatibility. Conversion takes longer and can lose some quality.': 'MP4 codeert opnieuw naar H.264 voor brede compatibiliteit. Conversie duurt langer en kan wat kwaliteit kosten.',
    'Source mode preserves original codecs without re-encoding (Lossless).': 'Bronmodus behoudt de originele codecs zonder hercoderen (verliesvrij).',
    'Pause': 'Pauze', 'Resume': 'Hervatten', 'Cancel': 'Annuleren', 'Paste': 'Plakken',
    'Collect several links, then download them one after another.': 'Verzamel meerdere links en download ze na elkaar.',
    'Start queue': 'Wachtrij starten', 'Clear queue': 'Wachtrij legen', 'Remove': 'Verwijderen',
    'Everything you have saved with SourceDrop.': 'Alles wat je met SourceDrop hebt opgeslagen.',
    'Clear history': 'Geschiedenis wissen', 'Show in folder': 'In map tonen', 'Open': 'Openen', 'Download again': 'Opnieuw',
    'Search downloads…': 'Zoek in downloads…', 'No downloads yet.': 'Nog geen downloads.',
    'Preferences are stored on this PC only.': 'Voorkeuren worden alleen op deze pc bewaard.',
    'DEFAULT SAVE FOLDER': 'STANDAARD OPSLAGMAP', 'Open folder when a download completes': 'Map openen als een download klaar is',
    'DOWNLOAD OPTIONS': 'DOWNLOADOPTIES', 'FILE NAME': 'BESTANDSNAAM', 'UPDATES': 'UPDATES', 'ABOUT': 'OVER',
    'Check for updates': 'Controleren op updates', 'Open releases page': 'Releasepagina openen', 'Update yt-dlp': 'yt-dlp bijwerken',
    'Embed cover art, tags and chapters in the file': 'Albumhoes, tags en hoofdstukken in het bestand opnemen',
    'Download and embed English subtitles (video, when available)': 'Engelse ondertitels downloaden en insluiten (video, indien beschikbaar)',
    'Skip sponsor and self-promo segments on YouTube (SponsorBlock)': 'Sponsor- en reclamefragmenten op YouTube overslaan (SponsorBlock)',
    'Auto-fill the link box when I copy a link': 'Linkvak automatisch invullen als ik een link kopieer',
    'Show a notification when downloads finish': 'Melding tonen als downloads klaar zijn',
    'Update yt-dlp automatically on start (keeps sites working)': 'yt-dlp automatisch bijwerken bij het starten (houdt sites werkend)',
    'AUDIO & NETWORK': 'AUDIO & NETWERK', 'MP3 BITRATE (KBPS)': 'MP3-BITRATE (KBPS)',
    'Normalize loudness (audio conversions)': 'Volume normaliseren (audioconversies)',
    'COOKIES FROM BROWSER (OPT-IN)': 'COOKIES UIT BROWSER (OPTIONEEL)',
    'Lets SourceDrop use your browser login for sites that need one. Cookies are only read locally.': 'Laat SourceDrop je browserlogin gebruiken voor sites die dat vereisen. Cookies worden alleen lokaal gelezen.',
    'PROXY': 'PROXY', 'SPEED LIMIT (MB/S)': 'SNELHEIDSLIMIET (MB/S)', 'LANGUAGE (RESTART TO APPLY)': 'TAAL (HERSTART OM TOE TE PASSEN)',
}
CURRENT_LANG = 'English'


def tr(text):
    return NL.get(text, text) if CURRENT_LANG == 'Nederlands' else text


BROWSERS = ['Off', 'Chrome', 'Edge', 'Firefox', 'Brave']
BITRATES = ['128', '192', '256', '320']
LANGUAGES = ['English', 'Nederlands']
RED = '#ef4b4b'


def explain_error(raw):
    """Turn a yt-dlp error into (heading, message, hint)."""
    import re
    text = re.sub(r'\x1b\[[0-9;]*m', '', raw or '').strip()
    text = re.sub(r'^(ERROR:\s*)+', '', text)
    low = text.lower()
    if '403' in low:
        return ('Download Blocked', 'The site refused the download (HTTP 403).',
                'Try again in a moment. If it keeps failing, the site may have changed and need a newer SourceDrop.')
    if 'sign in' in low or 'log in' in low or 'login' in low or 'private' in low or 'members' in low:
        return ('Login Required', 'This video needs an account or is private.',
                'Sites like Instagram and X often need this. In Settings you can opt in to using your browser cookies.')
    if '429' in low or 'too many requests' in low or 'rate' in low and 'limit' in low:
        return ('Too Many Requests', 'The site is temporarily limiting requests from your connection.',
                'Wait a few minutes and try again, or set a speed limit in Settings.')
    if 'cookie' in low and ('could not' in low or 'failed' in low or 'decrypt' in low or 'copy' in low):
        return ('Browser Cookies Unavailable', 'SourceDrop could not read cookies from the selected browser.',
                'Close that browser completely and try again, or set cookies to Off in Settings.')
    if 'unable to extract' in low or 'failed to parse' in low or 'unexpected' in low and 'response' in low:
        return ('Site Changed', 'The site changed and this version of yt-dlp cannot read it yet.',
                'Use Settings → Update yt-dlp. If it still fails, the fix has to come from yt-dlp itself.')
    if '404' in low or 'not available' in low or 'unavailable' in low or 'removed' in low:
        return ('Video Unavailable', 'This video is not available.',
                'It may be private, deleted or blocked in your region.')
    if 'audiomack' in low and 'parse json' in low:
        return ('Site Not Supported Yet', 'Audiomack changed its site and yt-dlp cannot read it right now.',
                'This needs a fix in yt-dlp itself. SourceDrop updates yt-dlp automatically once one is released.')
    if 'unsupported url' in low:
        return ('Unsupported Link', 'SourceDrop cannot read this link.', 'Use a link that points to a single video or audio page.')
    if any(k in low for k in ('getaddrinfo', 'timed out', 'connection', 'network', 'resolve')):
        return ('No Connection', 'SourceDrop could not reach the site.', 'Check your internet connection and try again.')
    if 'drm' in low:
        return ('Protected Video', 'This video is DRM-protected and cannot be saved.', None)
    first = text.splitlines()[0] if text else 'Something went wrong.'
    return ('Download Failed', first[:220], 'Some sites require login or block downloads.')


class Dialog(ctk.CTkToplevel):
    """Dark, app-styled replacement for the native message box."""
    def __init__(self, parent, title, heading, message, detail=None, hint=None, buttons=None, kind='error'):
        super().__init__(parent, fg_color=BG)
        self.title(title)
        self.resizable(False, False)
        self.transient(parent)
        icon = resource('icon.ico')
        if icon.exists():
            self.after(250, lambda: self.iconbitmap(str(icon)))
        body = ctk.CTkFrame(self, fg_color='transparent')
        body.pack(fill='both', expand=True, padx=28, pady=(26, 18))
        circle = ctk.CTkFrame(body, width=58, height=58, corner_radius=29, fg_color=RED if kind == 'error' else ACCENT)
        circle.pack(side='left', anchor='n', padx=(0, 22), pady=(6, 0))
        circle.pack_propagate(False)
        ctk.CTkLabel(circle, text='\uE711' if kind == 'error' else '\uE73E', font=(ICONS, 24, 'bold'), text_color='white' if kind == 'error' else '#06241a').place(relx=.5, rely=.5, anchor='center')
        text = ctk.CTkFrame(body, fg_color='transparent')
        text.pack(side='left', fill='both', expand=True)
        ctk.CTkLabel(text, text=heading, font=(FONT, 22, 'bold'), text_color=TEXT, anchor='w').pack(anchor='w')
        ctk.CTkLabel(text, text=message, font=(FONT, 15), text_color=TEXT, anchor='w', justify='left',
                     wraplength=430).pack(anchor='w', pady=(8, 0))
        if detail:
            ctk.CTkLabel(text, text=detail, font=(FONT, 13), text_color=MUTED, anchor='w', justify='left',
                         wraplength=430).pack(anchor='w', pady=(8, 0))
        if hint:
            pill = ctk.CTkFrame(text, fg_color=FIELD, corner_radius=10)
            pill.pack(anchor='w', pady=(14, 0))
            ctk.CTkLabel(pill, text='\uE946', font=(ICONS, 15), text_color=MUTED).pack(side='left', padx=(12, 6), pady=8)
            ctk.CTkLabel(pill, text=hint, font=(FONT, 13), text_color=TEXT, justify='left', wraplength=380,
                         anchor='w').pack(side='left', padx=(0, 14), pady=8)
        ctk.CTkFrame(self, height=1, fg_color=BORDER, corner_radius=0).pack(fill='x')
        row = ctk.CTkFrame(self, fg_color='transparent')
        row.pack(fill='x', padx=28, pady=16)
        for label, command, accent in reversed(buttons or [('OK', None, True)]):
            def run(cmd=command):
                if cmd:
                    cmd()
                self.close()
            button(row, label, run, accent=accent, width=110 if accent else 0, height=42).pack(side='right', padx=(10, 0))
        self.bind('<Return>', lambda e: self.close())
        self.bind('<Escape>', lambda e: self.close())
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.update_idletasks()
        scale = self._get_window_scaling()
        w, h = max(self.winfo_reqwidth(), int(600 * scale)), self.winfo_reqheight()
        x = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - h) // 2
        self.geometry(f'{round(w / scale)}x{round(h / scale)}+{max(x, 0)}+{max(y, 0)}')
        self.after(50, self.grab_set)
        self.after(60, self.focus_force)

    def close(self):
        self.grab_release()
        self.destroy()


# ---------------------------------------------------------------- media logic
def video_formats(info):
    formats = [f for f in info.get('formats', [])
               if f.get('vcodec') not in ('none', None) and not f.get('has_drm')
               and f.get('height') and f.get('url')]
    if not formats and info.get('height') and info.get('url') and info.get('vcodec') != 'none':
        formats = [info]
    return formats


def best_video(info, cap=None):
    formats = [f for f in video_formats(info) if not cap or f['height'] <= cap]
    if not formats:
        return None
    return max(formats, key=lambda f: (f.get('height') or 0, f.get('width') or 0,
                                      f.get('fps') or 0, f.get('tbr') or 0))


def best_quality_summary(info):
    best = best_video(info)
    if not best:
        return 'Resolution not reported by this source', 'Best available (source)'
    height, width = int(best['height']), best.get('width')
    dimensions = f"{int(width)} × {height}" if width else f'{height}p'
    fps = f" • {best['fps']:g}fps" if best.get('fps') else ''
    return dimensions, f'Best available (Source: {height}p{fps})'


def format_choices(info):
    heights = sorted({int(f['height']) for f in video_formats(info)}, reverse=True)
    return [best_quality_summary(info)[1]] + [f'{h}p' for h in heights]


def resolution_label(best):
    h = int(best['height'])
    name = {2160: '4K UHD', 1440: '2K QHD', 1080: 'Full HD', 720: 'HD'}.get(h, f'{h}p')
    w = best.get('width')
    return f"{name} ({int(w)}×{h})" if w else f'{name} ({h}p)'


def codec_name(codec, video=True):
    c = (codec or '').lower()
    table = (('avc', 'H.264'), ('vp09', 'VP9'), ('vp9', 'VP9'), ('av01', 'AV1'), ('hev', 'HEVC'), ('hvc', 'HEVC')) if video \
        else (('mp4a', 'AAC'), ('opus', 'Opus'), ('vorbis', 'Vorbis'), ('mp3', 'MP3'), ('flac', 'FLAC'))
    for key, name in table:
        if c.startswith(key):
            return name
    return c.split('.')[0].upper() if c and c != 'none' else None


def estimate_size(info, quality):
    cap = None if quality.startswith('Best') else int(quality[:-1])
    video = best_video(info, cap)
    duration = info.get('duration') or 0
    def size(f):
        if not f:
            return 0
        return f.get('filesize') or f.get('filesize_approx') or ((f.get('tbr') or 0) * 125 * duration)
    audio = [f for f in info.get('formats', []) if f.get('vcodec') in ('none', None) and f.get('acodec') not in ('none', None)]
    best_audio = max(audio, key=lambda f: f.get('abr') or f.get('tbr') or 0) if audio else None
    total = size(video) + (size(best_audio) if video and video.get('acodec') in ('none', None) else 0)
    return total or None


def human_size(n):
    if not n:
        return '—'
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return f'~{n:.0f} {unit}' if unit in ('B', 'KB', 'MB') else f'~{n:.1f} {unit}'
        n /= 1024


def clock(seconds):
    if not seconds:
        return ''
    s = int(seconds)
    h, m, s = s // 3600, s % 3600 // 60, s % 60
    return f'{h}:{m:02d}:{s:02d}' if h else f'{m}:{s:02d}'


def parse_time(text):
    """'1:23', '90' or '1:02:03' -> seconds. Empty -> None. Raises ValueError."""
    text = (text or '').strip()
    if not text:
        return None
    secs = 0.0
    for part in text.split(':'):
        secs = secs * 60 + float(part)
    if secs < 0:
        raise ValueError(text)
    return secs


def parse_limit(text):
    text = (text or '').strip()
    return int(float(text) * 1024 * 1024) if text else None


def extract_urls(text):
    seen = []
    for url in re.findall(r'https?://[^\s<>"\']+', text or ''):
        if url not in seen:
            seen.append(url)
    return seen


def notify(title, message):
    """Windows balloon notification; text goes through the environment, never into the command line."""
    script = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
              "$n=New-Object System.Windows.Forms.NotifyIcon;$n.Icon=[System.Drawing.SystemIcons]::Information;"
              "$n.Visible=$true;$n.ShowBalloonTip(6000,$env:SD_TITLE,$env:SD_MSG,[System.Windows.Forms.ToolTipIcon]::None);"
              "Start-Sleep 7;$n.Dispose()")
    try:
        subprocess.Popen(['powershell', '-NoProfile', '-WindowStyle', 'Hidden', '-Command', script],
                         env={**os.environ, 'SD_TITLE': title[:60], 'SD_MSG': message[:200]},
                         creationflags=0x08000000)
    except OSError:
        pass


CHAPTERS_PP = {'key': 'ModifyChapters', 'remove_chapters_patterns': [], 'remove_sponsor_segments': SPONSOR_CATEGORIES,
               'remove_ranges': [], 'sponsorblock_chapter_title': '[SponsorBlock]: %(category_names)l',
               'force_keyframes': False}


def download_options(kind, quality, folder, ffmpeg, prefs=None, url='', playlist=False, trim=None):
    prefs = {**DEFAULTS, **(prefs or {})}
    name = TEMPLATES.get(prefs['template'], TEMPLATES['Title [id]'])
    if playlist:
        name = '%(playlist_title,album|Playlist).80s/%(playlist_index|)02d - ' + name
    opts = {'noplaylist': not playlist, 'ffmpeg_location': ffmpeg,
            'outtmpl': str(Path(folder) / (name + '.%(ext)s')),
            'windowsfilenames': True, 'socket_timeout': 30, 'retries': 3,
            'overwrites': False, 'ignoreerrors': 'only_download' if playlist else False}
    post = []
    video = kind.startswith('Video')
    if video:
        cap = '' if quality.startswith('Best') else f'[height<={int(quality[:-1])}]'
        opts['format'] = f'bv*{cap}+ba/b{cap}'
        opts['merge_output_format'] = 'mkv' if 'source' in kind else 'mp4'
        if 'MP4' in kind:
            # Re-encode for broad Windows compatibility, even for VP9/AV1 sources.
            post.append({'key': 'FFmpegVideoConvertor', 'preferedformat': 'mp4'})
            opts['postprocessor_args'] = {'VideoConvertor+ffmpeg_o': ['-c:v', 'libx264', '-crf', '18', '-preset', 'medium', '-c:a', 'aac', '-b:a', '192k']}
    else:
        opts['format'] = 'bestaudio/best'
        if 'original' not in kind:
            codec = {'Audio · MP3': 'mp3', 'Audio · WAV': 'wav', 'Audio · FLAC': 'flac', 'Audio · M4A': 'm4a'}[kind]
            post.append({'key': 'FFmpegExtractAudio', 'preferredcodec': codec,
                         'preferredquality': str(prefs['mp3_bitrate']) if codec == 'mp3' else '0'})
            if prefs['normalize']:
                opts['postprocessor_args'] = {'ExtractAudio+ffmpeg_o': ['-af', 'loudnorm=I=-16:TP=-1.5:LRA=11']}
    if prefs['cookies'] in ('Chrome', 'Edge', 'Firefox', 'Brave'):
        opts['cookiesfrombrowser'] = (prefs['cookies'].lower(),)
    if str(prefs['proxy']).strip():
        opts['proxy'] = str(prefs['proxy']).strip()
    try:
        limit = parse_limit(str(prefs['limit']))
    except ValueError:
        limit = None
    if limit:
        opts['ratelimit'] = limit
    if trim and not playlist and (trim[0] is not None or trim[1] is not None):
        opts['download_ranges'] = yt_dlp.utils.download_range_func(None, [(trim[0] or 0, trim[1] if trim[1] is not None else float('inf'))])
        opts['force_keyframes_at_cuts'] = True
    host = (urlparse(url).hostname or '').lower()
    skip = prefs['sponsorblock'] and video and ('youtube.com' in host or 'youtu.be' in host)
    if skip:
        post.insert(0, {'key': 'SponsorBlock', 'categories': SPONSOR_CATEGORIES, 'when': 'after_filter'})
    if prefs['subtitles'] and video:
        opts.update(writesubtitles=True, subtitleslangs=['en.*'])
    if prefs['embed_meta']:
        thumb = 'WAV' not in kind and 'original' not in kind
        if thumb:
            opts['writethumbnail'] = True
            post.append({'key': 'FFmpegThumbnailsConvertor', 'format': 'jpg', 'when': 'before_dl'})
        post.append({'key': 'FFmpegMetadata', 'add_chapters': True, 'add_metadata': True})
        if skip:
            post.append(CHAPTERS_PP)
        if prefs['subtitles'] and video:
            post.append({'key': 'FFmpegEmbedSubtitle'})
        if thumb:
            post.append({'key': 'EmbedThumbnail', 'already_have_thumbnail': False})
    elif skip:
        post.append(CHAPTERS_PP)
    if post:
        opts['postprocessors'] = post
    return opts


def update_ytdlp():
    """Download the newest yt-dlp wheel from PyPI (sha256-verified). Returns (status, version)."""
    req = urllib.request.Request('https://pypi.org/pypi/yt-dlp/json', headers={'User-Agent': 'SourceDrop'})
    data = json.loads(urllib.request.urlopen(req, timeout=20).read())
    latest = data['info']['version']
    if tuple(int(n) for n in re.findall(r'\d+', latest)) <= tuple(int(n) for n in re.findall(r'\d+', yt_dlp.version.__version__)):
        return 'current', latest
    wheel = next(f for f in data['urls'] if f['packagetype'] == 'bdist_wheel' and f['filename'].endswith('py3-none-any.whl'))
    blob = urllib.request.urlopen(urllib.request.Request(wheel['url'], headers={'User-Agent': 'SourceDrop'}), timeout=90).read()
    if hashlib.sha256(blob).hexdigest() != wheel['digests']['sha256']:
        raise ValueError('The downloaded yt-dlp update failed its integrity check.')
    YTDLP_DIR.mkdir(parents=True, exist_ok=True)
    target = YTDLP_DIR / wheel['filename'].replace('yt_dlp', 'yt_dlp', 1)
    tmp = target.with_suffix('.part')
    tmp.write_bytes(blob)
    tmp.replace(target)
    for old in YTDLP_DIR.glob('yt_dlp-*.whl'):
        if old != target:
            try:
                old.unlink()
            except OSError:
                pass
    return 'updated', latest


def version_tuple(text):
    import re
    return tuple(int(n) for n in re.findall(r'\d+', text.split('-')[0])[:4])


def fetch_latest_release():
    req = urllib.request.Request(f'https://api.github.com/repos/{GITHUB_REPO}/releases/latest',
                                 headers={'User-Agent': 'SourceDrop', 'Accept': 'application/vnd.github+json'})
    try:
        data = json.loads(urllib.request.urlopen(req, timeout=15).read())
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    return data['tag_name'], data.get('html_url') or RELEASES_URL


# ---------------------------------------------------------------- images
def resource(name):
    return Path(getattr(sys, '_MEIPASS', Path(__file__).parent)) / name


def pil_font(size, bold=True):
    try:
        return ImageFont.truetype('segoeuib.ttf' if bold else 'segoeui.ttf', size)
    except OSError:
        return ImageFont.load_default()


def logo_image():
    path = resource('logo.png')
    if path.exists():
        im = Image.open(path).convert('RGBA')
        im = im.crop(im.getbbox())
        side = max(im.size)
        canvas = Image.new('RGBA', (side, side), (0, 0, 0, 0))
        canvas.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
        return canvas.resize((192, 192), Image.LANCZOS)
    s = 4 * 96
    im = Image.new('RGBA', (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx, cy, r, tip = s / 2, s * 0.64, s * 0.31, s * 0.06
    # tangent points of the teardrop
    import math
    theta = math.acos(r / (cy - tip))
    dx, dy = r * math.sin(theta), r * math.cos(theta)
    d.polygon([(cx, tip), (cx - dx, cy - dy), (cx + dx, cy - dy)], fill=ACCENT)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=ACCENT)
    r2 = r * 0.62
    d.ellipse((cx - r2, cy - r2 + 6, cx + r2, cy + r2 + 6), fill=SIDEBAR)
    r3 = r * 0.34
    d.ellipse((cx - r3, cy - r3 + 6, cx + r3, cy + r3 + 6), fill=ACCENT)
    return im.resize((96, 96), Image.LANCZOS)


def thumbnail_image(data, duration):
    W, H = 680, 384
    if data:
        src = Image.open(BytesIO(data)).convert('RGB')
        scale = max(W / src.width, H / src.height)
        src = src.resize((round(src.width * scale), round(src.height * scale)), Image.LANCZOS)
        left, top = (src.width - W) // 2, (src.height - H) // 2
        img = src.crop((left, top, left + W, top + H)).convert('RGBA')
    else:
        img = Image.new('RGBA', (W, H), '#17283a')
    over = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    cx, cy = W // 2, H // 2
    d.ellipse((cx - 64, cy - 64, cx + 64, cy + 64), fill=(18, 26, 38, 185))
    d.polygon([(cx - 18, cy - 30), (cx - 18, cy + 30), (cx + 34, cy)], fill='white')
    if duration:
        font = pil_font(30)
        box = d.textbbox((0, 0), duration, font=font)
        tw, th = box[2] - box[0], box[3] - box[1]
        x1, y1 = W - 22, H - 20
        d.rounded_rectangle((x1 - tw - 36, y1 - th - 28, x1, y1), radius=14, fill=(10, 14, 22, 205))
        d.text((x1 - tw - 18, y1 - th - 20 - box[1]), duration, font=font, fill='white')
    img = Image.alpha_composite(img, over)
    mask = Image.new('L', (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, W, H), radius=26, fill=255)
    img.putalpha(mask)
    return img


# ---------------------------------------------------------------- storage
def data_dir():
    folder = Path(os.environ.get('APPDATA', Path.home())) / 'SourceDrop'
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def load_json(name, default):
    try:
        return json.loads((data_dir() / name).read_text(encoding='utf-8'))
    except Exception:
        return default


def save_json(name, value):
    try:
        (data_dir() / name).write_text(json.dumps(value, indent=1), encoding='utf-8')
    except OSError:
        pass


# ---------------------------------------------------------------- widgets
def card(parent, **kw):
    return ctk.CTkFrame(parent, fg_color=CARD, border_color=BORDER, border_width=1, corner_radius=16, **kw)


def caption(parent, text, **kw):
    return ctk.CTkLabel(parent, text=text, font=(FONT, 12, 'bold'), text_color=MUTED, anchor='w', **kw)


def button(parent, text, command, accent=False, width=0, height=40, **kw):
    if accent:
        return ctk.CTkButton(parent, text=text, command=command, width=width, height=height, corner_radius=10,
                             fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color='#06241a',
                             font=(FONT, 14, 'bold'), **kw)
    return ctk.CTkButton(parent, text=text, command=command, width=width, height=height, corner_radius=10,
                         fg_color=FIELD, hover_color='#1f3045', border_width=1, border_color=BORDER,
                         text_color=TEXT, font=(FONT, 13), **kw)


def add_placeholder(entry, var, text, size=14):
    """CTkEntry ignores placeholder_text when a textvariable is used, so draw our own."""
    label = ctk.CTkLabel(entry.master, text=text, font=(FONT, size), text_color='#5d6d84', fg_color=FIELD, height=20)
    def sync(*_):
        if var.get():
            label.place_forget()
        else:
            label.place(in_=entry, x=12, rely=0.5, anchor='w')
            label.lift()
    label.bind('<Button-1>', lambda e: entry.focus_set())
    var.trace_add('write', sync)
    entry.after(50, sync)


class SmoothScrollFrame(ctk.CTkScrollableFrame):
    """Scrollable frame that also reacts to the small wheel steps of laptop touchpads."""
    _wheel_rest = 0.0

    def _mouse_wheel_all(self, event):
        if not self._check_if_valid_scroll(event.widget) or sys.platform != 'win32':
            return super()._mouse_wheel_all(event)
        if self._parent_canvas.yview() == (0.0, 1.0):
            return None
        self._wheel_rest += -event.delta / 6
        steps = int(self._wheel_rest)
        if steps:
            self._wheel_rest -= steps
            self._parent_canvas.yview('scroll', steps, 'units')
        return None


class Chip(ctk.CTkFrame):
    def __init__(self, parent, label):
        super().__init__(parent, fg_color=FIELD, border_color=BORDER, border_width=1, corner_radius=8)
        ctk.CTkLabel(self, text=tr(label) + ': ', font=(FONT, 12), text_color=MUTED).pack(side='left', padx=(8, 2), pady=4)
        self.value = ctk.CTkLabel(self, text='—', font=(FONT, 12), text_color=TEXT)
        self.value.pack(side='left', padx=(0, 8), pady=4)

    def set(self, text):
        self.value.configure(text=text)


class NavItem(ctk.CTkFrame):
    def __init__(self, parent, glyph, text, command):
        super().__init__(parent, fg_color='transparent', corner_radius=10, height=48)
        self.command, self.active = command, False
        self.bar = ctk.CTkFrame(self, width=4, height=28, corner_radius=2, fg_color='transparent')
        self.bar.place(x=-2, rely=0.5, anchor='w')
        self.icon = ctk.CTkLabel(self, text=glyph, font=(ICONS, 18), text_color=MUTED, width=28)
        self.icon.pack(side='left', padx=(16, 10))
        self.text = ctk.CTkLabel(self, text=text, font=(FONT, 15), text_color=MUTED, anchor='w')
        self.text.pack(side='left')
        self.badge = ctk.CTkLabel(self, text='', font=(FONT, 12, 'bold'), text_color=MUTED, fg_color=FIELD,
                                  corner_radius=7, width=26, height=24)
        self.pack_propagate(False)
        for w in (self, self.icon, self.text, self.badge):
            w.bind('<Button-1>', lambda e: self.command())
            w.configure(cursor='hand2')

    def set_active(self, on):
        self.active = on
        self.configure(fg_color=NAV_ACTIVE if on else 'transparent')
        self.bar.configure(fg_color=ACCENT if on else 'transparent')
        colour = TEXT if on else MUTED
        self.icon.configure(text_color=ACCENT if on else MUTED)
        self.text.configure(text_color=colour)

    def set_badge(self, n):
        if n:
            self.badge.configure(text=str(n))
            self.badge.pack(side='right', padx=14)
        else:
            self.badge.pack_forget()


if TkinterDnD:
    class AppWindow(ctk.CTk, TkinterDnD.DnDWrapper):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.TkdndVersion = TkinterDnD._require(self)
else:
    AppWindow = ctk.CTk


# ---------------------------------------------------------------- app
class App:
    def __init__(self, root):
        self.root = root
        root.title(f'SourceDrop — Media Converter v{APP_VERSION.rsplit(".", 1)[0]}')
        scale = root._get_window_scaling()
        global CURRENT_LANG
        saved = load_json('settings.json', {})
        CURRENT_LANG = saved.get('language') if saved.get('language') in LANGUAGES else 'English'
        w, h = saved.get('width') or 1120, saved.get('height') or 900
        root.geometry(f'{max(1060, int(w))}x{max(680, min(int(h), int(root.winfo_screenheight() / scale) - 40))}')
        root.minsize(1060, 680)
        root.configure(fg_color=BG)
        icon = resource('icon.ico')
        if icon.exists():
            root.after(300, lambda: root.iconbitmap(str(icon)))
        self.settings = {**DEFAULTS, **load_json('settings.json', {})}
        self.library = load_json('library.json', [])
        self.jobs = []
        self.events = queue.Queue()
        self.busy = False
        self.info = None
        self.inspected_url = None
        self.thumb_ref = None
        self.url = tk.StringVar()
        self.folder = tk.StringVar(value=self.settings.get('folder') or str(Path.home() / 'Downloads'))
        self.mode = 'Video'
        self.format_label = tk.StringVar()
        self.quality = tk.StringVar(value='Best available (source)')
        self.open_after = tk.BooleanVar(value=self.settings['open_after'])
        self.pref_vars = {k: tk.BooleanVar(value=self.settings[k]) for k in ('watch_clipboard', 'embed_meta', 'subtitles', 'sponsorblock', 'auto_update', 'normalize', 'notify')}
        self.str_vars = {k: tk.StringVar(value=str(self.settings[k])) for k in ('mp3_bitrate', 'cookies', 'proxy', 'limit', 'language')}
        self.trim_start, self.trim_end = tk.StringVar(), tk.StringVar()
        self.search = tk.StringVar()
        self.cancel, self.paused = threading.Event(), threading.Event()
        self.downloading = False
        self.queue_widgets = {}
        self.current_page = 'Downloader'
        self.template = tk.StringVar(value=self.settings['template'] if self.settings['template'] in TEMPLATES else 'Title [id]')
        self.last_clip = ''
        self.add_to_queue = tk.BooleanVar(value=False)
        self.status = tk.StringVar(value=tr('Status: Paste a link, then analyze it.'))
        self.footer_info = tk.StringVar()
        self.build_sidebar()
        self.content = ctk.CTkFrame(root, fg_color='transparent', corner_radius=0)
        self.content.pack(side='left', fill='both', expand=True)
        self.pages = {'Downloader': self.build_downloader(), 'Batch Queue': self.build_queue(),
                      'Downloads & Library': self.build_library(), 'Settings': self.build_settings()}
        self.show('Downloader')
        self.set_mode(self.settings['last_mode'] if self.settings['last_mode'] in ('Video', 'Audio Only') else 'Video')
        if self.settings['last_format'] in self.format_box.cget('values'):
            self.format_label.set(self.settings['last_format'])
            self.format_changed()
        self.url.trace_add('write', self.source_changed)
        self.search.trace_add('write', lambda *_: self.refresh_library())
        root.protocol('WM_DELETE_WINDOW', self.on_close)
        if TkinterDnD:
            try:
                root.drop_target_register(DND_TEXT)
                root.dnd_bind('<<Drop>>', lambda e: self.handle_text(e.data))
            except Exception:
                pass
        self.folder.trace_add('write', lambda *_: self.refresh_storage())
        self.refresh_storage()
        root.after(100, self.poll)
        root.after(1000, self.watch_clipboard)
        if self.settings['auto_update']:
            root.after(4000, lambda: self.update_ytdlp_now(silent=True))

    # ------------------------------------------------------------ layout
    def build_sidebar(self):
        side = ctk.CTkFrame(self.root, width=264, fg_color=SIDEBAR, corner_radius=0, border_width=0)
        side.pack(side='left', fill='y')
        side.pack_propagate(False)
        ctk.CTkFrame(self.root, width=1, fg_color=BORDER, corner_radius=0).pack(side='left', fill='y')
        head = ctk.CTkFrame(side, fg_color='transparent')
        head.pack(fill='x', padx=24, pady=(26, 22))
        self.logo = ctk.CTkImage(logo_image(), size=(46, 46))
        ctk.CTkLabel(head, text='', image=self.logo).pack(side='left')
        names = ctk.CTkFrame(head, fg_color='transparent')
        names.pack(side='left', padx=(12, 0))
        row = ctk.CTkFrame(names, fg_color='transparent')
        row.pack(anchor='w')
        ctk.CTkLabel(row, text='Source', font=(FONT, 22, 'bold'), text_color=TEXT).pack(side='left')
        ctk.CTkLabel(row, text='Drop', font=(FONT, 22, 'bold'), text_color=ACCENT).pack(side='left')
        ctk.CTkLabel(names, text=tr('Media Converter'), font=(FONT, 13), text_color=MUTED).pack(anchor='w')
        ctk.CTkFrame(side, height=1, fg_color=BORDER, corner_radius=0).pack(fill='x')
        nav = ctk.CTkFrame(side, fg_color='transparent')
        nav.pack(fill='x', padx=16, pady=(20, 0))
        self.nav = {}
        for glyph, name in ((G['download'], 'Downloader'), (G['queue'], 'Batch Queue'),
                            (G['library'], 'Downloads & Library'), (G['settings'], 'Settings')):
            item = NavItem(nav, glyph, tr(name), lambda n=name: self.show(n))
            item.pack(fill='x', pady=3)
            self.nav[name] = item
        bottom = ctk.CTkFrame(side, fg_color='transparent')
        bottom.pack(side='bottom', fill='x')
        ctk.CTkFrame(bottom, height=1, fg_color=BORDER, corner_radius=0).pack(fill='x')
        self.storage_label = ctk.CTkLabel(bottom, text='Storage', font=(FONT, 13), text_color=MUTED, anchor='w')
        self.storage_label.pack(fill='x', padx=24, pady=(18, 8))
        self.storage_bar = ctk.CTkProgressBar(bottom, height=7, corner_radius=4, fg_color=FIELD, progress_color=ACCENT)
        self.storage_bar.pack(fill='x', padx=24)
        ver = ctk.CTkFrame(bottom, fg_color='transparent', border_color=BORDER, border_width=1, corner_radius=8)
        ver.pack(anchor='w', padx=24, pady=(16, 22))
        ctk.CTkLabel(ver, text=f'v{APP_VERSION}  •  yt-dlp {yt_dlp.version.__version__}', font=(FONT, 12),
                     text_color=MUTED).pack(padx=12, pady=5)

    def page(self):
        return ctk.CTkFrame(self.content, fg_color='transparent', corner_radius=0)

    def heading(self, parent, title, sub, badge=None):
        row = ctk.CTkFrame(parent, fg_color='transparent')
        row.pack(fill='x', padx=36, pady=(8, 4))
        text = ctk.CTkFrame(row, fg_color='transparent')
        text.pack(side='left')
        ctk.CTkLabel(text, text=title, font=(FONT, 28, 'bold'), text_color=TEXT, anchor='w').pack(anchor='w')
        ctk.CTkLabel(text, text=sub, font=(FONT, 14), text_color=MUTED, anchor='w').pack(anchor='w', pady=(0, 0))
        if badge:
            pill = ctk.CTkFrame(row, fg_color=CARD, border_color=BORDER, border_width=1, corner_radius=10)
            pill.pack(side='right', anchor='n', pady=(6, 0))
            ctk.CTkLabel(pill, text=badge, font=(FONT, 13), text_color=TEXT).pack(padx=16, pady=9)

    def build_downloader(self):
        page = self.page()
        # pinned action area
        foot = ctk.CTkFrame(page, fg_color='transparent')
        foot.pack(side='bottom', fill='x', padx=36, pady=(2, 8))
        bar = ctk.CTkFrame(foot, fg_color='transparent')
        bar.pack(fill='x')
        self.download_button = ctk.CTkButton(bar, text=f'{G["download"]}   ' + tr('Download & Convert'), command=self.download, height=46,
                                             corner_radius=12, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                             text_color='#06241a', font=(FONT, 17, 'bold'))
        self.download_button.pack(side='left', fill='x', expand=True)
        self.cancel_button = button(bar, tr('Cancel'), self.cancel_download, width=100, height=46)
        self.pause_button = button(bar, tr('Pause'), self.toggle_pause, width=100, height=46)
        self.progress = ctk.CTkProgressBar(foot, height=4, corner_radius=2, fg_color=FIELD, progress_color=ACCENT)
        self.progress.set(0)
        self.progress.pack(fill='x', pady=(8, 4))
        line = ctk.CTkFrame(foot, fg_color='transparent')
        line.pack(fill='x')
        ctk.CTkLabel(line, textvariable=self.status, font=(FONT, 13), text_color=MUTED, anchor='w').pack(side='left')
        ctk.CTkCheckBox(line, text=tr('Add to queue'), variable=self.add_to_queue, font=(FONT, 13), text_color=TEXT,
                        fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER, checkmark_color='#06241a',
                        checkbox_width=20, checkbox_height=20, corner_radius=5).pack(side='right')
        ctk.CTkCheckBox(line, text=tr('Open folder on completion'), variable=self.open_after, font=(FONT, 13),
                        text_color=TEXT, fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER,
                        checkmark_color='#06241a', checkbox_width=20, checkbox_height=20, corner_radius=5,
                        command=self.save_settings).pack(side='right', padx=(0, 24))
        ctk.CTkLabel(foot, textvariable=self.footer_info, font=(FONT, 12), text_color=MUTED, anchor='w').pack(fill='x', pady=(2, 0))

        body = ctk.CTkFrame(page, fg_color='transparent', corner_radius=0)
        body.pack(fill='both', expand=True)
        self.heading(body, tr('Save it your way.'), tr('Video or audio. Original quality, straight to your PC.'),
                     tr('Original Quality  •  No Re-encoding'))
        # link card
        link = card(body)
        link.pack(fill='x', padx=36, pady=(0, 6))
        top = ctk.CTkFrame(link, fg_color='transparent')
        top.pack(fill='x', padx=20, pady=(10, 4))
        caption(top, tr('MEDIA LINK')).pack(side='left')
        ctk.CTkLabel(top, text=tr('and 1000+ more'), font=(FONT, 12), text_color=MUTED).pack(side='right', padx=(8, 0))
        self.platform_images = []
        for name in reversed(PLATFORMS):
            icon = Image.open(resource(f'assets/platforms/{name}.png'))
            fit = min(30 / icon.width, 20 / icon.height)
            image = ctk.CTkImage(icon, size=(max(1, round(icon.width * fit)), max(1, round(icon.height * fit))))
            self.platform_images.append(image)
            ctk.CTkLabel(top, text='', image=image).pack(side='right', padx=3)
        row = ctk.CTkFrame(link, fg_color='transparent')
        row.pack(fill='x', padx=20, pady=(0, 14))
        self.analyze_button = button(row, tr('Analyze Link'), self.inspect, accent=True, width=150, height=44)
        self.analyze_button.pack(side='right', padx=(12, 0))
        field = ctk.CTkFrame(row, fg_color=FIELD, border_color=BORDER, border_width=1, corner_radius=10, height=44)
        field.pack(side='left', fill='x', expand=True)
        ctk.CTkButton(field, text=G['clear'], command=self.clear_url, width=30, height=30, corner_radius=15,
                      fg_color='transparent', hover_color='#25394f', text_color=MUTED,
                      font=(ICONS, 13)).pack(side='right', padx=(0, 8), pady=6)
        ctk.CTkButton(field, text=f'{G["paste"]}  ' + tr('Paste'), command=self.paste_url, width=84, height=30, corner_radius=15,
                      fg_color='#1d2f43', hover_color='#2a4260', text_color=TEXT,
                      font=(FONT, 13)).pack(side='right', padx=4, pady=6)
        self.verified = ctk.CTkLabel(field, text=f'{G["check"]}  ' + tr('Verified Source'), font=(FONT, 13), text_color=ACCENT)
        self.entry = ctk.CTkEntry(field, textvariable=self.url, border_width=0, fg_color='transparent', height=40,
                                  font=(FONT, 14), text_color=TEXT, placeholder_text=tr('https://  —  paste a media link'),
                                  placeholder_text_color='#5d6d84')
        self.entry.pack(side='left', fill='x', expand=True, padx=(10, 0))
        add_placeholder(self.entry, self.url, tr('https://  —  paste a media link'))
        # info card
        info = card(body)
        info.pack(fill='x', padx=36, pady=(0, 6))
        self.thumb = ctk.CTkLabel(info, text='')
        self.thumb.pack(side='left', padx=12, pady=12)
        self.set_thumbnail(None, '')
        meta = ctk.CTkFrame(info, fg_color='transparent')
        meta.pack(side='left', fill='both', expand=True, padx=(0, 14), pady=12)
        self.title_label = ctk.CTkLabel(meta, text=tr('Analyze a link to see its quality'), font=(FONT, 18, 'bold'),
                                        text_color=TEXT, anchor='w', justify='left', wraplength=560)
        self.title_label.pack(anchor='w')
        self.sub_label = ctk.CTkLabel(meta, text='Resolution, frame rate and source details will appear here.',
                                      font=(FONT, 13), text_color=MUTED, anchor='w')
        self.sub_label.pack(anchor='w', pady=(0, 8))
        chips1 = ctk.CTkFrame(meta, fg_color='transparent')
        chips1.pack(anchor='w')
        chips2 = chips1
        self.chips = {}
        for parent, name in ((chips1, 'Resolution'), (chips1, 'Frame Rate'), (chips2, 'Format'), (chips2, 'Est. Size')):
            chip = Chip(parent, name)
            if name != 'Frame Rate':  # frame rate is shown inside the Resolution chip
                chip.pack(side='left', padx=(0, 8))
            self.chips[name] = chip
        # options
        opts = ctk.CTkFrame(body, fg_color='transparent')
        opts.pack(fill='both', expand=True, padx=36, pady=(0, 6))
        opts.grid_columnconfigure(0, weight=11, uniform='o')
        opts.grid_columnconfigure(1, weight=10, uniform='o')
        opts.grid_rowconfigure(0, weight=1)
        left = card(opts)
        left.grid(row=0, column=0, sticky='nsew', padx=(0, 7))
        seg = ctk.CTkFrame(left, fg_color=FIELD, corner_radius=10, height=38)
        seg.pack(fill='x', padx=16, pady=(14, 6))
        seg.grid_columnconfigure((0, 1), weight=1, uniform='s')
        self.seg_buttons = {}
        for col, name in enumerate(('Video', 'Audio Only')):
            b = ctk.CTkButton(seg, text=tr(name), height=28, corner_radius=8, font=(FONT, 14, 'bold'), border_width=0,
                              command=lambda n=name: self.set_mode(n))
            b.grid(row=0, column=col, sticky='ew', padx=5, pady=5)
            self.seg_buttons[name] = b
        caption(left, tr('OUTPUT FORMAT')).pack(anchor='w', padx=16, pady=(0, 2))
        self.format_box = self.combo(left, self.format_label, self.format_changed)
        self.format_box.pack(fill='x', padx=16)
        caption(left, tr('VIDEO QUALITY')).pack(anchor='w', padx=16, pady=(6, 2))
        self.quality_box = self.combo(left, self.quality, None)
        self.quality_box.pack(fill='x', padx=16)
        right = card(opts)
        right.grid(row=0, column=1, sticky='nsew', padx=(7, 0))
        caption(right, tr('SAVE TO')).pack(anchor='w', padx=16, pady=(14, 4))
        dest = ctk.CTkFrame(right, fg_color=FIELD, border_color=BORDER, border_width=1, corner_radius=10, height=40)
        dest.pack(fill='x', padx=16)
        button(dest, tr('Browse…'), self.browse, width=76, height=28).pack(side='right', padx=(4, 6), pady=5)
        ctk.CTkButton(dest, text=G['reveal'], command=self.open_folder, width=32, height=28, corner_radius=8,
                      fg_color='transparent', hover_color='#25394f', text_color=MUTED,
                      font=(ICONS, 15)).pack(side='right', padx=0, pady=5)
        ctk.CTkEntry(dest, textvariable=self.folder, border_width=0, fg_color='transparent', height=36,
                     font=(FONT, 14), text_color=TEXT).pack(side='left', fill='x', expand=True, padx=(10, 6))
        caption(right, tr('TRIM (OPTIONAL)')).pack(anchor='w', padx=16, pady=(10, 2))
        trim = ctk.CTkFrame(right, fg_color='transparent')
        trim.pack(anchor='w', padx=16)
        for var, hold in ((self.trim_start, tr('Start (0:00)')), (self.trim_end, tr('End (1:30)'))):
            entry = ctk.CTkEntry(trim, textvariable=var, width=120, height=32, corner_radius=8, fg_color=FIELD,
                                 border_color=BORDER, font=(FONT, 13), text_color=TEXT)
            entry.pack(side='left', padx=(0, 8))
            add_placeholder(entry, var, hold, 13)
        self.hint = ctk.CTkLabel(right, text='', font=(FONT, 12), text_color=MUTED, anchor='w', justify='left', wraplength=300)
        self.hint.pack(anchor='w', padx=16, pady=(8, 0))
        return page

    def combo(self, parent, variable, command):
        return ctk.CTkComboBox(parent, variable=variable, values=[''], command=command, state='readonly', height=34,
                               corner_radius=10, fg_color=FIELD, border_color=BORDER, border_width=1,
                               button_color=FIELD, button_hover_color='#1f3045', dropdown_fg_color=FIELD,
                               dropdown_hover_color='#25394f', dropdown_text_color=TEXT, text_color=TEXT,
                               font=(FONT, 14), dropdown_font=(FONT, 13))

    def build_queue(self):
        page = self.page()
        self.heading(page, tr('Batch Queue'), tr('Collect several links, then download them one after another.'))
        bar = ctk.CTkFrame(page, fg_color='transparent')
        bar.pack(fill='x', padx=36, pady=(0, 10))
        self.start_queue_button = button(bar, tr('Start queue'), self.start_queue, accent=True, width=150, height=44)
        self.start_queue_button.pack(side='left')
        button(bar, tr('Clear queue'), self.clear_queue, width=130, height=44).pack(side='left', padx=10)
        self.queue_list = SmoothScrollFrame(page, fg_color=CARD, border_color=BORDER, border_width=1, corner_radius=16)
        self.queue_list.pack(fill='both', expand=True, padx=36, pady=(0, 24))
        self.refresh_queue()
        return page

    def build_library(self):
        page = self.page()
        self.heading(page, tr('Downloads & Library'), tr('Everything you have saved with SourceDrop.'))
        bar = ctk.CTkFrame(page, fg_color='transparent')
        bar.pack(fill='x', padx=36, pady=(0, 10))
        button(bar, tr('Clear history'), self.clear_library, width=140, height=44).pack(side='left')
        search = ctk.CTkEntry(bar, textvariable=self.search, height=44, corner_radius=10,
                              fg_color=FIELD, border_color=BORDER, font=(FONT, 14), text_color=TEXT)
        search.pack(side='left', fill='x', expand=True, padx=(10, 0))
        add_placeholder(search, self.search, tr('Search downloads…'))
        self.library_list = SmoothScrollFrame(page, fg_color=CARD, border_color=BORDER, border_width=1, corner_radius=16)
        self.library_list.pack(fill='both', expand=True, padx=36, pady=(0, 24))
        self.refresh_library()
        return page

    def build_settings(self):
        page = SmoothScrollFrame(self.content, fg_color='transparent', corner_radius=0)
        self.heading(page, tr('Settings'), tr('Preferences are stored on this PC only.'))
        box = card(page)
        box.pack(fill='x', padx=36)
        caption(box, tr('DEFAULT SAVE FOLDER')).pack(anchor='w', padx=22, pady=(18, 6))
        row = ctk.CTkFrame(box, fg_color='transparent')
        row.pack(fill='x', padx=22)
        ctk.CTkEntry(row, textvariable=self.folder, height=44, corner_radius=10, fg_color=FIELD, border_color=BORDER,
                     font=(FONT, 14), text_color=TEXT).pack(side='left', fill='x', expand=True)
        button(row, tr('Browse…'), self.browse, width=100, height=44).pack(side='left', padx=(10, 0))
        ctk.CTkCheckBox(box, text=tr('Open folder when a download completes'), variable=self.open_after, font=(FONT, 14),
                        text_color=TEXT, fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER,
                        checkmark_color='#06241a', command=self.save_settings).pack(anchor='w', padx=22, pady=18)
        opts = card(page)
        opts.pack(fill='x', padx=36, pady=(14, 0))
        caption(opts, tr('DOWNLOAD OPTIONS')).pack(anchor='w', padx=22, pady=(18, 4))
        for key, text in (('embed_meta', 'Embed cover art, tags and chapters in the file'),
                          ('subtitles', 'Download and embed English subtitles (video, when available)'),
                          ('sponsorblock', 'Skip sponsor and self-promo segments on YouTube (SponsorBlock)'),
                          ('watch_clipboard', 'Auto-fill the link box when I copy a link'),
                          ('notify', 'Show a notification when downloads finish')):
            ctk.CTkCheckBox(opts, text=tr(text), variable=self.pref_vars[key], font=(FONT, 14), text_color=TEXT,
                            fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER, checkmark_color='#06241a',
                            command=self.save_settings).pack(anchor='w', padx=22, pady=5)
        caption(opts, tr('FILE NAME')).pack(anchor='w', padx=22, pady=(12, 4))
        template_box = self.combo(opts, self.template, lambda *_: self.save_settings())
        template_box.configure(values=list(TEMPLATES), width=260)
        template_box.pack(anchor='w', padx=22, pady=(0, 18))
        net = card(page)
        net.pack(fill='x', padx=36, pady=(14, 0))
        caption(net, tr('AUDIO & NETWORK')).pack(anchor='w', padx=22, pady=(18, 4))
        row1 = ctk.CTkFrame(net, fg_color='transparent')
        row1.pack(anchor='w', padx=22, fill='x')
        for label, key, values in ((tr('MP3 BITRATE (KBPS)'), 'mp3_bitrate', BITRATES), (tr('LANGUAGE (RESTART TO APPLY)'), 'language', LANGUAGES)):
            col = ctk.CTkFrame(row1, fg_color='transparent')
            col.pack(side='left', padx=(0, 24))
            caption(col, label).pack(anchor='w', pady=(4, 2))
            box = self.combo(col, self.str_vars[key], lambda *_: self.save_settings())
            box.configure(values=values, width=190)
            box.pack(anchor='w')
        ctk.CTkCheckBox(net, text=tr('Normalize loudness (audio conversions)'), variable=self.pref_vars['normalize'], font=(FONT, 14),
                        text_color=TEXT, fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER,
                        checkmark_color='#06241a', command=self.save_settings).pack(anchor='w', padx=22, pady=(12, 4))
        caption(net, tr('COOKIES FROM BROWSER (OPT-IN)')).pack(anchor='w', padx=22, pady=(10, 2))
        cookie_box = self.combo(net, self.str_vars['cookies'], lambda *_: self.save_settings())
        cookie_box.configure(values=BROWSERS, width=190)
        cookie_box.pack(anchor='w', padx=22)
        ctk.CTkLabel(net, text=tr('Lets SourceDrop use your browser login for sites that need one. Cookies are only read locally.'),
                     font=(FONT, 12), text_color=MUTED, anchor='w', justify='left', wraplength=560).pack(anchor='w', padx=22, pady=(4, 0))
        row2 = ctk.CTkFrame(net, fg_color='transparent')
        row2.pack(anchor='w', padx=22, pady=(10, 18))
        for label, key, hold in ((tr('PROXY'), 'proxy', 'http://host:port'), (tr('SPEED LIMIT (MB/S)'), 'limit', '0 = unlimited')):
            col = ctk.CTkFrame(row2, fg_color='transparent')
            col.pack(side='left', padx=(0, 24))
            caption(col, label).pack(anchor='w', pady=(0, 2))
            entry = ctk.CTkEntry(col, textvariable=self.str_vars[key], width=250, height=38, corner_radius=10,
                                 fg_color=FIELD, border_color=BORDER, font=(FONT, 14), text_color=TEXT)
            entry.pack(anchor='w')
            add_placeholder(entry, self.str_vars[key], hold)
            entry.bind('<FocusOut>', lambda e: self.save_settings())
            entry.bind('<Return>', lambda e: self.save_settings())
        upd = card(page)
        upd.pack(fill='x', padx=36, pady=(14, 0))
        caption(upd, tr('UPDATES')).pack(anchor='w', padx=22, pady=(18, 6))
        self.update_label = ctk.CTkLabel(upd, text=f'You are running v{APP_VERSION}. If a site stops working, a newer release usually fixes it.',
                                         font=(FONT, 13), text_color=MUTED, anchor='w', justify='left', wraplength=560)
        self.update_label.pack(anchor='w', padx=22)
        urow = ctk.CTkFrame(upd, fg_color='transparent')
        urow.pack(anchor='w', padx=22, pady=(12, 12))
        self.update_button = button(urow, tr('Check for updates'), self.check_updates, accent=True, width=170, height=40)
        self.update_button.pack(side='left')
        button(urow, tr('Open releases page'), lambda: webbrowser.open(RELEASES_URL), width=170, height=40).pack(side='left', padx=10)
        self.ytdlp_button = button(urow, tr('Update yt-dlp'), lambda: self.update_ytdlp_now(), width=140, height=40)
        self.ytdlp_button.pack(side='left')
        ctk.CTkCheckBox(upd, text=tr('Update yt-dlp automatically on start (keeps sites working)'), variable=self.pref_vars['auto_update'],
                        font=(FONT, 14), text_color=TEXT, fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER,
                        checkmark_color='#06241a', command=self.save_settings).pack(anchor='w', padx=22, pady=(0, 18))
        about = card(page)
        about.pack(fill='x', padx=36, pady=14)
        caption(about, tr('ABOUT')).pack(anchor='w', padx=22, pady=(18, 6))
        ctk.CTkLabel(about, text=f'SourceDrop {APP_VERSION}\nyt-dlp {yt_dlp.version.__version__}  •  FFmpeg bundled\n'
                                 '© 2026 SourceDrop, made by Wouter Mol.\nPolyForm Noncommercial 1.0.0: free for non-commercial use; see LICENSE.txt.\nAll downloading and conversion runs on your PC. Only download content you own or are permitted to download.',
                     font=(FONT, 13), text_color=MUTED, justify='left', anchor='w', wraplength=560).pack(anchor='w', padx=22, pady=(0, 18))
        return page

    # ------------------------------------------------------------ navigation / state
    def show(self, name):
        self.current_page = name
        for key, frame in self.pages.items():
            frame.pack_forget()
        self.pages[name].pack(fill='both', expand=True)
        for key, item in self.nav.items():
            item.set_active(key == name)
        if name == 'Batch Queue':
            self.refresh_queue()
        elif name == 'Downloads & Library':
            self.refresh_library()

    def on_close(self):
        scale = self.root._get_window_scaling()
        self.settings.update(width=round(self.root.winfo_width() / scale), height=round(self.root.winfo_height() / scale),
                             last_mode=self.mode, last_format=self.format_label.get())
        self.save_settings()
        self.root.destroy()

    def save_settings(self):
        self.settings.update(folder=self.folder.get(), open_after=self.open_after.get(), template=self.template.get(),
                             **{k: v.get() for k, v in self.pref_vars.items()}, **{k: v.get() for k, v in self.str_vars.items()})
        save_json('settings.json', self.settings)

    def set_mode(self, mode):
        self.mode = mode
        for name, b in self.seg_buttons.items():
            on = name == mode
            b.configure(fg_color=ACCENT if on else 'transparent', hover_color=ACCENT_HOVER if on else '#1f3045', text_color='#06241a' if on else MUTED)
        labels = list(VIDEO_FORMATS if mode == 'Video' else AUDIO_FORMATS)
        self.format_box.configure(values=labels)
        self.format_label.set(labels[0])
        self.format_changed()

    def kind(self):
        return {**VIDEO_FORMATS, **AUDIO_FORMATS}[self.format_label.get()]

    def format_changed(self, *_):
        kind = self.kind()
        audio = kind.startswith('Audio')
        self.quality_box.configure(state='disabled' if audio else 'readonly')
        if audio:
            hint = tr('Audio uses the best available source audio. WAV / FLAC do not restore lost quality.')
        elif 'MP4' in kind:
            hint = tr('MP4 re-encodes to H.264 for broad compatibility. Conversion takes longer and can lose some quality.')
        else:
            hint = tr('Source mode preserves original codecs without re-encoding (Lossless).')
        self.hint.configure(text=hint)
        lossless = 'source' in kind or 'original' in kind
        self.footer_info.set(tr('Ready  •  Lossless conversion active' if lossless else 'Ready  •  Re-encoding enabled'))
        if self.info:
            self.chips['Est. Size'].set(human_size(estimate_size(self.info, self.quality.get())) if not audio else '—')

    def source_changed(self, *_):
        self.inspected_url = None
        self.info = None
        self.verified.pack_forget()
        self.quality.set('Best available (source)')
        self.quality_box.configure(values=[self.quality.get()])
        self.title_label.configure(text=tr('Analyze a link to see its quality'))
        self.sub_label.configure(text='Source details need to be checked for this link.')
        for chip in self.chips.values():
            chip.set('—')
        self.set_thumbnail(None, '')

    def set_thumbnail(self, data, duration):
        self.thumb_ref = ctk.CTkImage(thumbnail_image(data, duration), size=(168, 95))
        self.thumb.configure(image=self.thumb_ref)

    def refresh_storage(self):
        try:
            path = Path(self.folder.get())
            while not path.exists() and path != path.parent:
                path = path.parent
            usage = shutil.disk_usage(path)
            self.storage_label.configure(text=f'Storage: {usage.free / 1024 ** 3:.1f} GB free')
            self.storage_bar.set(usage.used / usage.total)
        except OSError:
            self.storage_label.configure(text='Storage')

    def paste_url(self):
        try:
            self.handle_text(self.root.clipboard_get())
        except tk.TclError:
            pass

    def handle_text(self, text):
        urls = extract_urls(text)
        if len(urls) > 1:
            self.queue_urls(urls)
        elif urls:
            self.url.set(urls[0])
        elif (text or '').strip():
            self.url.set(text.strip())

    def queue_urls(self, urls):
        for url in urls:
            self.jobs.append(dict(url=url, kind=self.kind(), quality='Best available (source)', folder=self.folder.get(),
                                  title=url, playlist=False, state='Waiting'))
        self.nav['Batch Queue'].set_badge(len(self.jobs))
        self.status.set(f'Status: {len(urls)} links added to the queue')
        self.show('Batch Queue')

    def watch_clipboard(self):
        try:
            if self.pref_vars['watch_clipboard'].get() and not self.busy:
                text = self.root.clipboard_get().strip()
                if text != self.last_clip:
                    self.last_clip = text
                    parsed = urlparse(text)
                    urls = extract_urls(text)
                    if len(urls) == 1 and urls[0] == text and parsed.hostname and not self.url.get().strip():
                        self.url.set(text)
        except tk.TclError:
            pass
        self.root.after(1000, self.watch_clipboard)

    def update_ytdlp_now(self, silent=False):
        if getattr(self, 'updating_ytdlp', False):
            return
        self.updating_ytdlp = True
        if not silent:
            self.update_label.configure(text='Checking for a newer yt-dlp…')
        def run():
            try:
                self.events.put(('ytdlp', (update_ytdlp(), silent)))
            except Exception as exc:
                self.events.put(('ytdlp_error', (str(exc), silent)))
        threading.Thread(target=run, daemon=True).start()

    def clear_url(self):
        self.url.set('')

    def browse(self):
        folder = filedialog.askdirectory(initialdir=self.folder.get())
        if folder:
            self.folder.set(folder)
            self.save_settings()

    def open_folder(self, folder=None):
        folder = folder or self.folder.get()
        Path(folder).mkdir(parents=True, exist_ok=True)
        os.startfile(folder)

    def reveal(self, path):
        if path and Path(path).exists():
            subprocess.Popen(['explorer', '/select,', str(Path(path))])
        else:
            self.open_folder(str(Path(path).parent) if path else None)

    def check_updates(self):
        if getattr(self, 'checking', False):
            return
        self.checking = True
        self.update_button.configure(state='disabled')
        self.update_label.configure(text='Checking GitHub for the latest release…')
        def run():
            try:
                self.events.put(('update', fetch_latest_release()))
            except Exception as exc:
                self.events.put(('update_error', str(exc)))
        threading.Thread(target=run, daemon=True).start()

    def valid_url(self):
        url = self.url.get().strip()
        parsed = urlparse(url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname:
            Dialog(self.root, 'Invalid Link', 'Invalid Media Link', 'Please paste a complete https:// media URL.',
                   detail='The URL must include “https://” and point directly to a supported video or audio source '
                          '(YouTube, Vimeo, Twitch, SoundCloud, etc.).',
                   hint='Check that the link was copied fully.',
                   buttons=[('\uE77F  Paste from Clipboard', self.paste_url, False), ('OK', None, True)])
            return None
        return url

    # ------------------------------------------------------------ work
    def set_busy(self, busy):
        self.busy = busy
        state = 'disabled' if busy else 'normal'
        for b in (self.analyze_button, self.download_button, self.start_queue_button):
            b.configure(state=state)
        if not busy:
            self.downloading = False
        self.show_controls(busy and self.downloading)

    def show_controls(self, on):
        self.cancel_button.pack_forget()
        self.pause_button.pack_forget()
        if on:
            self.cancel_button.pack(side='right', padx=(8, 0))
            self.pause_button.pack(side='right', padx=(8, 0))

    def cancel_download(self):
        self.cancel.set()
        self.paused.clear()
        self.status.set('Status: Cancelling…')

    def toggle_pause(self):
        if self.paused.is_set():
            self.paused.clear()
            self.pause_button.configure(text=tr('Pause'))
        else:
            self.paused.set()
            self.pause_button.configure(text=tr('Resume'))
            self.status.set('Status: Paused')

    def start(self, action):
        if self.busy:
            return
        self.set_busy(True)
        self.progress.set(0)
        def run():
            try:
                action()
            except yt_dlp.utils.DownloadCancelled:
                self.events.put(('cancelled', None))
            except Exception as exc:
                self.events.put(('error', str(exc)))
            finally:
                self.events.put(('idle', None))
        threading.Thread(target=run, daemon=True).start()

    def inspect(self):
        url = self.valid_url()
        if not url:
            return
        self.status.set('Status: Reading source details…')
        def action():
            with yt_dlp.YoutubeDL({'quiet': True, 'noplaylist': True, 'socket_timeout': 30,
                                   'extract_flat': 'in_playlist'}) as ydl:
                info = ydl.extract_info(url, download=False)
            if not info:
                raise ValueError('No media found at this link.')
            if info.get('_type') in ('playlist', 'multi_video'):
                info['entries'] = [e for e in (info.get('entries') or []) if e]
                if not info['entries']:
                    raise ValueError('This playlist is empty or not available.')
            data = None
            try:
                if info.get('thumbnail'):
                    req = urllib.request.Request(info['thumbnail'], headers={'User-Agent': 'Mozilla/5.0'})
                    data = urllib.request.urlopen(req, timeout=15).read()
            except Exception:
                pass
            self.events.put(('info', (url, info, data)))
        self.start(action)

    def current_job(self):
        url = self.valid_url()
        if not url:
            return None
        try:
            start, end = parse_time(self.trim_start.get()), parse_time(self.trim_end.get())
            if start is not None and end is not None and end <= start:
                raise ValueError
        except ValueError:
            Dialog(self.root, 'Invalid Time', 'Invalid Trim Time', 'Use a time like 1:23 or 0:01:23 (seconds also work).',
                   detail='The end time must be later than the start time.')
            return None
        known = self.info and url == self.inspected_url
        quality = self.quality.get() if known else 'Best available (source)'
        title = self.info.get('title') if known else url
        playlist = bool(known and self.info.get('_type') in ('playlist', 'multi_video'))
        return dict(url=url, kind=self.kind(), quality=quality, folder=self.folder.get(), title=title, playlist=playlist,
                    start=start, end=end, state='Waiting')

    def download(self):
        job = self.current_job()
        if not job:
            return
        if not job['playlist'] and not self.add_to_queue.get():
            for item in self.library:
                if item.get('url') == job['url'] and item.get('path') and Path(item['path']).exists():
                    Dialog(self.root, 'Already Downloaded', 'Already Downloaded', 'You already saved this link with SourceDrop.',
                           detail=Path(item['path']).name, hint='Download it again to get a second copy.', kind='info',
                           buttons=[('Cancel', None, False), ('Download anyway', lambda j=job: self.go(j), True)])
                    return
        self.go(job)

    def go(self, job):
        self.save_settings()
        if self.add_to_queue.get():
            self.jobs.append(job)
            self.nav['Batch Queue'].set_badge(len(self.jobs))
            self.status.set(f'Status: Added to queue  •  {len(self.jobs)} waiting')
            return
        self.run_jobs([job])

    def start_queue(self):
        if self.jobs:
            self.run_jobs(list(self.jobs), from_queue=True)

    def run_jobs(self, jobs, from_queue=False):
        self.status.set('Status: Starting download…')
        self.cancel.clear()
        self.paused.clear()
        self.pause_button.configure(text=tr('Pause'))
        self.downloading = True
        self.show_controls(True)
        def action():
            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
            ok = failed = 0
            for n, job in enumerate(jobs, 1):
                if self.cancel.is_set():
                    raise yt_dlp.utils.DownloadCancelled()
                Path(job['folder']).mkdir(parents=True, exist_ok=True)
                label = f' ({n}/{len(jobs)})' if len(jobs) > 1 else ''
                opts = download_options(job['kind'], job['quality'], job['folder'], ffmpeg, self.settings, job['url'],
                                        job.get('playlist', False), (job.get('start'), job.get('end')))
                def hook(d, label=label, job=job):
                    if self.cancel.is_set():
                        raise yt_dlp.utils.DownloadCancelled()
                    while self.paused.is_set() and not self.cancel.is_set():
                        time.sleep(0.3)
                    meta = d.get('info_dict') or {}
                    item_label = label
                    if job.get('playlist') and meta.get('playlist_index'):
                        item_label = f" ({meta['playlist_index']}/{meta.get('n_entries') or '?'})"
                    if d['status'] == 'downloading':
                        total = d.get('total_bytes') or d.get('total_bytes_estimate')
                        pct = min(100, d.get('downloaded_bytes', 0) * 100 / total) if total else 0
                        self.events.put(('progress', (pct, d.get('speed'), item_label, job)))
                    elif d['status'] == 'finished':
                        self.events.put(('status', f'Status: Download complete{item_label}. Processing media…'))
                opts['progress_hooks'] = [hook]
                job['state'] = 'Downloading'
                try:
                    with yt_dlp.YoutubeDL(opts) as ydl:
                        result = ydl.extract_info(job['url'], download=True) or {}
                except yt_dlp.utils.DownloadCancelled:
                    raise
                except Exception as exc:
                    if len(jobs) == 1:
                        raise
                    failed += 1
                    self.events.put(('job_failed', (job, str(exc))))
                    continue
                path = None
                try:
                    if job.get('playlist'):
                        first = next(e for e in result['entries'] if e and e.get('requested_downloads'))
                        path = str(Path(first['requested_downloads'][0]['filepath']).parent)
                    else:
                        path = result['requested_downloads'][0]['filepath']
                except (KeyError, IndexError, TypeError, StopIteration):
                    pass
                ok += 1
                self.events.put(('done', (job, result.get('title') or job['title'], path, from_queue)))
            self.events.put(('finished', (ok, failed)))
        self.start(action)

    def poll(self):
        try:
            while True:
                event, value = self.events.get_nowait()
                if event == 'idle':
                    self.set_busy(False)
                elif event == 'info':
                    url, info, data = value
                    if url != self.url.get().strip():
                        continue
                    self.inspected_url, self.info = url, info
                    if info.get('_type') in ('playlist', 'multi_video'):
                        count = len(info['entries'])
                        self.quality_box.configure(values=['Best available (source)'])
                        self.quality.set('Best available (source)')
                        self.title_label.configure(text=info.get('title') or 'Playlist')
                        who = info.get('uploader') or info.get('channel') or ''
                        self.sub_label.configure(text='  •  '.join(x for x in (info.get('extractor_key') or '', who, f'Playlist / album') if x))
                        for k, v in (('Resolution', 'Best per item'), ('Frame Rate', '—'), ('Format', f'{count} items'), ('Est. Size', '—')):
                            self.chips[k].set(v)
                        self.set_thumbnail(data, '')
                        self.verified.pack(side='right', padx=(0, 10), before=self.entry)
                        self.status.set(f'Status: Playlist found with {count} items. Download saves all of them to a new folder.')
                        continue
                    best = best_video(info)
                    choices = format_choices(info)
                    self.quality_box.configure(values=choices)
                    self.quality.set(choices[0])
                    self.title_label.configure(text=info.get('title', 'Media source'))
                    who = info.get('uploader') or info.get('channel') or ''
                    site = info.get('extractor_key') or ''
                    self.sub_label.configure(text='  •  '.join(x for x in (site, who, clock(info.get('duration'))) if x))
                    fps = f" • {best['fps']:g} fps" if best and best.get('fps') else ''
                    self.chips['Resolution'].set(resolution_label(best) + fps if best else 'Not reported')
                    v = codec_name(best.get('vcodec')) if best else None
                    audio = [f for f in info.get('formats', []) if f.get('vcodec') in ('none', None) and f.get('acodec') not in ('none', None)]
                    a = codec_name(max(audio, key=lambda f: f.get('abr') or 0).get('acodec'), False) if audio else codec_name(info.get('acodec'), False)
                    fmt = ' + '.join(x for x in (v, a) if x)
                    self.chips['Format'].set(fmt or '—')
                    self.chips['Est. Size'].set(human_size(estimate_size(info, choices[0])))
                    self.set_thumbnail(data, clock(info.get('duration')))
                    self.verified.pack(side='right', padx=(0, 10), before=self.entry)
                    self.status.set('Status: Source checked. Best quality selected by default.')
                elif event == 'progress':
                    pct, speed, label, job = value
                    job['state'], job['pct'] = f'Downloading {pct:.0f}%', pct
                    self.update_queue_row(job)
                    self.progress.set(pct / 100)
                    self.status.set(f'Status: Downloading{label}… {pct:.0f}%')
                    if speed:
                        self.footer_info.set(f'Downloading  •  Network speed: {speed * 8 / 1e6:.0f} Mbps')
                elif event == 'job_failed':
                    job, raw = value
                    job['state'], job['pct'] = 'Failed: ' + explain_error(raw)[1], 0
                    self.update_queue_row(job)
                elif event == 'cancelled':
                    self.status.set('Status: Download cancelled.')
                    self.progress.set(0)
                    for job in self.jobs:
                        job['state'], job['pct'] = 'Waiting', 0
                    if self.current_page == 'Batch Queue':
                        self.refresh_queue()
                elif event == 'finished':
                    ok, failed = value
                    if failed:
                        self.status.set(f'Status: Finished  •  {ok} saved, {failed} failed (see the queue)')
                    if self.pref_vars['notify'].get() and self.root.focus_displayof() is None:
                        notify('SourceDrop', f'{ok} download{"s" if ok != 1 else ""} finished' + (f', {failed} failed' if failed else ''))
                elif event == 'status':
                    self.status.set(value)
                elif event == 'done':
                    job, title, path, from_queue = value
                    self.progress.set(1)
                    self.status.set(f'Status: Saved to {job["folder"]}')
                    self.format_changed()
                    self.library.insert(0, dict(title=title, path=path or '', folder=job['folder'], kind=job['kind'], url=job['url']))
                    self.library = self.library[:200]
                    save_json('library.json', self.library)
                    job['state'] = 'Done'
                    if from_queue and job in self.jobs:
                        self.jobs.remove(job)
                        self.nav['Batch Queue'].set_badge(len(self.jobs))
                        if self.current_page == 'Batch Queue':
                            self.refresh_queue()
                    if self.open_after.get() and not from_queue:
                        self.reveal(path) if path else self.open_folder(job['folder'])
                    self.refresh_storage()
                elif event in ('update', 'update_error'):
                    self.checking = False
                    self.update_button.configure(state='normal')
                    if event == 'update_error':
                        self.update_label.configure(text='Could not check for updates. Check your internet connection, or open the releases page.')
                    elif value is None:
                        self.update_label.configure(text=f'No published release found yet. You are running v{APP_VERSION}.')
                    else:
                        tag, url = value
                        if version_tuple(tag) > version_tuple(APP_VERSION):
                            self.update_label.configure(text=f'A new version is available: {tag} (you have v{APP_VERSION}).')
                            Dialog(self.root, 'Update available', 'Update Available', f'SourceDrop {tag} is available. You are running v{APP_VERSION}.',
                                   hint='Newer releases fix sites that stopped working.', kind='info',
                                   buttons=[('Later', None, False), ('Get the update', lambda u=url: webbrowser.open(u), True)])
                        else:
                            self.update_label.configure(text=f'You are up to date (v{APP_VERSION}).')
                elif event in ('ytdlp', 'ytdlp_error'):
                    self.updating_ytdlp = False
                    if event == 'ytdlp_error':
                        if not value[1]:
                            self.update_label.configure(text='Could not update yt-dlp. Check your internet connection and try again.')
                    else:
                        (state, latest), silent = value
                        if state == 'updated':
                            self.update_label.configure(text=f'yt-dlp {latest} downloaded. Restart SourceDrop to use it.')
                            self.status.set(f'Status: yt-dlp {latest} downloaded. Restart SourceDrop to apply.')
                        elif not silent:
                            self.update_label.configure(text=f'yt-dlp is up to date ({latest}).')
                elif event == 'error':
                    self.status.set('Status: Could not complete the request.')
                    heading, message, hint = explain_error(value)
                    def copy_details(text=value):
                        self.root.clipboard_clear()
                        self.root.clipboard_append(text)
                    Dialog(self.root, heading, heading, message, hint=hint,
                           buttons=[('Copy details', copy_details, False), ('Check for updates', lambda: (self.show('Settings'), self.check_updates()), False), ('OK', None, True)])
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    # ------------------------------------------------------------ lists
    def list_row(self, parent, title, sub, actions, bar=False):
        row = ctk.CTkFrame(parent, fg_color=FIELD, corner_radius=10)
        row.pack(fill='x', padx=10, pady=5)
        for label, cmd in reversed(actions):
            button(row, label, cmd, width=110, height=34).pack(side='right', padx=(0, 10), pady=10)
        text = ctk.CTkFrame(row, fg_color='transparent')
        text.pack(side='left', fill='x', expand=True, padx=14, pady=10)
        short = lambda t, n: t if len(t) <= n else t[:n - 1] + '…'
        ctk.CTkLabel(text, text=short(title, 60), font=(FONT, 14, 'bold'), text_color=TEXT, anchor='w').pack(anchor='w')
        sub_label = ctk.CTkLabel(text, text=short(sub, 80), font=(FONT, 12), text_color=MUTED, anchor='w')
        sub_label.pack(anchor='w')
        progress = None
        if bar:
            progress = ctk.CTkProgressBar(text, height=4, corner_radius=2, fg_color=BG, progress_color=ACCENT)
            progress.set(0)
        return sub_label, progress

    def update_queue_row(self, job):
        widgets = self.queue_widgets.get(id(job))
        if widgets and self.current_page == 'Batch Queue':
            try:
                widgets[0].configure(text=self.job_line(job), text_color=RED if str(job.get('state', '')).startswith('Failed') else MUTED)
                widgets[1].set(job.get('pct', 0) / 100)
                if job.get('pct') and not widgets[1].winfo_manager():
                    widgets[1].pack(fill='x', pady=(6, 0))
            except tk.TclError:
                pass

    def job_line(self, job):
        return f"{job['kind']}  •  {job['quality']}  •  {job.get('state', 'Waiting')}"

    def empty(self, parent, text):
        ctk.CTkLabel(parent, text=text, font=(FONT, 14), text_color=MUTED).pack(pady=40)

    def refresh_queue(self):
        for w in self.queue_list.winfo_children():
            w.destroy()
        self.queue_widgets = {}
        if not self.jobs:
            self.empty(self.queue_list, 'The queue is empty. Tick “Add to queue” on the Downloader page, or paste several links at once.')
        for job in self.jobs:
            sub, bar = self.list_row(self.queue_list, job['title'] or job['url'], self.job_line(job),
                                     [(tr('Remove'), lambda j=job: self.remove_job(j))], bar=True)
            bar.set(job.get('pct', 0) / 100)
            if str(job.get('state', '')).startswith('Failed'):
                sub.configure(text_color=RED)
            if job.get('pct'):
                bar.pack(fill='x', pady=(6, 0))
            self.queue_widgets[id(job)] = (sub, bar)

    def remove_job(self, job):
        if job in self.jobs:
            self.jobs.remove(job)
        self.nav['Batch Queue'].set_badge(len(self.jobs))
        self.refresh_queue()

    def clear_queue(self):
        self.jobs.clear()
        self.nav['Batch Queue'].set_badge(0)
        self.refresh_queue()

    def refresh_library(self):
        for w in self.library_list.winfo_children():
            w.destroy()
        query = self.search.get().strip().lower()
        shown = [i for i in self.library if query in i['title'].lower()] if query else self.library
        if not shown:
            self.empty(self.library_list, tr('No downloads yet.'))
        for item in shown:
            path = item.get('path') or ''
            name = Path(path).name if path else item['folder']
            actions = [(tr('Show in folder'), lambda i=item: self.reveal(i.get('path') or i['folder']))]
            if path and Path(path).is_file():
                actions.insert(0, (tr('Open'), lambda p=path: os.startfile(p)))
            if item.get('url'):
                actions.append((tr('Download again'), lambda i=item: (self.url.set(i['url']), self.show('Downloader'))))
            self.list_row(self.library_list, item['title'], name, actions)

    def clear_library(self):
        self.library = []
        save_json('library.json', [])
        self.refresh_library()


if __name__ == '__main__':
    ctk.set_appearance_mode('dark')
    root = AppWindow()
    App(root)
    root.mainloop()





