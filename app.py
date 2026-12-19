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

APP_VERSION = '2.0.4'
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
PLATFORMS = ['youtube', 'vimeo', 'twitch', 'tiktok', 'soundcloud', 'facebook']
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
                'SourceDrop does not use your logins or cookies.')
    if '404' in low or 'not available' in low or 'unavailable' in low or 'removed' in low:
        return ('Video Unavailable', 'This video is not available.',
                'It may be private, deleted or blocked in your region.')
    if 'unsupported url' in low:
        return ('Unsupported Link', 'SourceDrop cannot read this link.', 'Use a link that points to a single video or audio page.')
    if 'playlist' in low:
        return ('Playlist Link', 'Please use a link to one video, rather than a playlist.', None)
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
    return f"{name} ({int(w)} × {h})" if w else f'{name} ({h}p)'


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


def download_options(kind, quality, folder, ffmpeg):
    opts = {'noplaylist': True, 'ffmpeg_location': ffmpeg,
            'outtmpl': str(Path(folder) / '%(title).160s [%(id)s].%(ext)s'),
            'windowsfilenames': True, 'socket_timeout': 30, 'retries': 3,
            'overwrites': False}
    if kind.startswith('Video'):
        cap = '' if quality.startswith('Best') else f'[height<={int(quality[:-1])}]'
        opts['format'] = f'bv*{cap}+ba/b{cap}'
        opts['merge_output_format'] = 'mkv' if 'source' in kind else 'mp4'
        if 'MP4' in kind:
            # Re-encode for broad Windows compatibility, even for VP9/AV1 sources.
            opts['postprocessors'] = [{'key': 'FFmpegVideoConvertor', 'preferedformat': 'mp4'}]
            opts['postprocessor_args'] = {'VideoConvertor+ffmpeg_o': ['-c:v', 'libx264', '-crf', '18', '-preset', 'medium', '-c:a', 'aac', '-b:a', '192k']}
    else:
        opts['format'] = 'bestaudio/best'
        if 'original' not in kind:
            codec = {'Audio · MP3': 'mp3', 'Audio · WAV': 'wav', 'Audio · FLAC': 'flac', 'Audio · M4A': 'm4a'}[kind]
            opts['postprocessors'] = [{'key': 'FFmpegExtractAudio', 'preferredcodec': codec, 'preferredquality': '320' if codec == 'mp3' else '0'}]
    return opts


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


class Chip(ctk.CTkFrame):
    def __init__(self, parent, label):
        super().__init__(parent, fg_color=FIELD, border_color=BORDER, border_width=1, corner_radius=8)
        ctk.CTkLabel(self, text=label + ': ', font=(FONT, 12), text_color=MUTED).pack(side='left', padx=(10, 3), pady=4)
        self.value = ctk.CTkLabel(self, text='—', font=(FONT, 12), text_color=TEXT)
        self.value.pack(side='left', padx=(0, 10), pady=4)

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


# ---------------------------------------------------------------- app
class App:
    def __init__(self, root):
        self.root = root
        root.title(f'SourceDrop — Media Converter v{APP_VERSION.rsplit(".", 1)[0]}')
        scale = root._get_window_scaling()
        root.geometry(f'1120x{min(900, int(root.winfo_screenheight() / scale) - 40)}')
        root.minsize(1000, 640)
        root.configure(fg_color=BG)
        icon = resource('icon.ico')
        if icon.exists():
            root.after(300, lambda: root.iconbitmap(str(icon)))
        self.settings = load_json('settings.json', {})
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
        self.open_after = tk.BooleanVar(value=self.settings.get('open_after', True))
        self.add_to_queue = tk.BooleanVar(value=False)
        self.status = tk.StringVar(value='Status: Paste a link, then analyze it.')
        self.footer_info = tk.StringVar()
        self.build_sidebar()
        self.content = ctk.CTkFrame(root, fg_color='transparent', corner_radius=0)
        self.content.pack(side='left', fill='both', expand=True)
        self.pages = {'Downloader': self.build_downloader(), 'Batch Queue': self.build_queue(),
                      'Downloads & Library': self.build_library(), 'Settings': self.build_settings()}
        self.show('Downloader')
        self.set_mode('Video')
        self.url.trace_add('write', self.source_changed)
        self.folder.trace_add('write', lambda *_: self.refresh_storage())
        self.refresh_storage()
        root.after(100, self.poll)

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
        ctk.CTkLabel(names, text='Media Converter', font=(FONT, 13), text_color=MUTED).pack(anchor='w')
        ctk.CTkFrame(side, height=1, fg_color=BORDER, corner_radius=0).pack(fill='x')
        nav = ctk.CTkFrame(side, fg_color='transparent')
        nav.pack(fill='x', padx=16, pady=(20, 0))
        self.nav = {}
        for glyph, name in ((G['download'], 'Downloader'), (G['queue'], 'Batch Queue'),
                            (G['library'], 'Downloads & Library'), (G['settings'], 'Settings')):
            item = NavItem(nav, glyph, name, lambda n=name: self.show(n))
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
        row.pack(fill='x', padx=36, pady=(12, 6))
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
        self.download_button = ctk.CTkButton(foot, text=f'{G["download"]}   Download & Convert', command=self.download, height=46,
                                             corner_radius=12, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                             text_color='#06241a', font=(FONT, 17, 'bold'))
        self.download_button.pack(fill='x')
        self.progress = ctk.CTkProgressBar(foot, height=4, corner_radius=2, fg_color=FIELD, progress_color=ACCENT)
        self.progress.set(0)
        self.progress.pack(fill='x', pady=(8, 4))
        line = ctk.CTkFrame(foot, fg_color='transparent')
        line.pack(fill='x')
        ctk.CTkLabel(line, textvariable=self.status, font=(FONT, 13), text_color=MUTED, anchor='w').pack(side='left')
        ctk.CTkCheckBox(line, text='Add to queue', variable=self.add_to_queue, font=(FONT, 13), text_color=TEXT,
                        fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER, checkmark_color='#06241a',
                        checkbox_width=20, checkbox_height=20, corner_radius=5).pack(side='right')
        ctk.CTkCheckBox(line, text='Open folder on completion', variable=self.open_after, font=(FONT, 13),
                        text_color=TEXT, fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER,
                        checkmark_color='#06241a', checkbox_width=20, checkbox_height=20, corner_radius=5,
                        command=self.save_settings).pack(side='right', padx=(0, 24))
        ctk.CTkLabel(foot, textvariable=self.footer_info, font=(FONT, 12), text_color=MUTED, anchor='w').pack(fill='x', pady=(2, 0))

        body = ctk.CTkFrame(page, fg_color='transparent', corner_radius=0)
        body.pack(fill='both', expand=True)
        self.heading(body, 'Save it your way.', 'Video or audio. Original quality, straight to your PC.',
                     'Original Quality  •  No Re-encoding')
        # link card
        link = card(body)
        link.pack(fill='x', padx=36, pady=(0, 6))
        top = ctk.CTkFrame(link, fg_color='transparent')
        top.pack(fill='x', padx=20, pady=(10, 4))
        caption(top, 'MEDIA LINK').pack(side='left')
        ctk.CTkLabel(top, text='and 1000+ more', font=(FONT, 12), text_color=MUTED).pack(side='right', padx=(8, 0))
        self.platform_images = []
        for name in reversed(PLATFORMS):
            image = ctk.CTkImage(Image.open(resource(f'assets/platforms/{name}.png')), size=(20, 20))
            self.platform_images.append(image)
            ctk.CTkLabel(top, text='', image=image).pack(side='right', padx=4)
        ctk.CTkLabel(top, text='Supported platforms', font=(FONT, 12), text_color=MUTED).pack(side='right', padx=(0, 8))
        row = ctk.CTkFrame(link, fg_color='transparent')
        row.pack(fill='x', padx=20, pady=(0, 14))
        self.analyze_button = button(row, 'Analyze Link', self.inspect, accent=True, width=150, height=44)
        self.analyze_button.pack(side='right', padx=(12, 0))
        field = ctk.CTkFrame(row, fg_color=FIELD, border_color=BORDER, border_width=1, corner_radius=10, height=44)
        field.pack(side='left', fill='x', expand=True)
        button(field, 'Clear', self.clear_url, width=64, height=30).pack(side='right', padx=(4, 8), pady=6)
        button(field, 'Paste', self.paste_url, width=64, height=30).pack(side='right', padx=4, pady=6)
        self.verified = ctk.CTkLabel(field, text=f'{G["check"]}  Verified Source', font=(FONT, 13), text_color=ACCENT)
        self.entry = ctk.CTkEntry(field, textvariable=self.url, border_width=0, fg_color='transparent', height=40,
                                  font=(FONT, 14), text_color=TEXT, placeholder_text='https://  —  paste a media link',
                                  placeholder_text_color='#5d6d84')
        self.entry.pack(side='left', fill='x', expand=True, padx=(10, 0))
        # info card
        info = card(body)
        info.pack(fill='x', padx=36, pady=(0, 6))
        self.thumb = ctk.CTkLabel(info, text='')
        self.thumb.pack(side='left', padx=12, pady=12)
        self.set_thumbnail(None, '')
        meta = ctk.CTkFrame(info, fg_color='transparent')
        meta.pack(side='left', fill='both', expand=True, padx=(0, 14), pady=12)
        self.title_label = ctk.CTkLabel(meta, text='Analyze a link to see its quality', font=(FONT, 18, 'bold'),
                                        text_color=TEXT, anchor='w', justify='left', wraplength=560)
        self.title_label.pack(anchor='w')
        self.sub_label = ctk.CTkLabel(meta, text='Resolution, frame rate and source details will appear here.',
                                      font=(FONT, 13), text_color=MUTED, anchor='w')
        self.sub_label.pack(anchor='w', pady=(0, 8))
        chips1 = ctk.CTkFrame(meta, fg_color='transparent')
        chips1.pack(anchor='w')
        chips2 = chips1
        self.chips = {}
        for parent, name in ((chips1, 'Resolution'), (chips1, 'Frame Rate'), (chips2, 'Format'), (chips2, 'Estimated Size')):
            chip = Chip(parent, name)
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
        seg = ctk.CTkFrame(left, fg_color=FIELD, corner_radius=10, height=42)
        seg.pack(fill='x', padx=16, pady=(14, 6))
        seg.grid_columnconfigure((0, 1), weight=1, uniform='s')
        self.seg_buttons = {}
        for col, name in enumerate(('Video', 'Audio Only')):
            b = ctk.CTkButton(seg, text=name, height=32, corner_radius=8, font=(FONT, 14, 'bold'), border_width=0,
                              command=lambda n=name: self.set_mode(n))
            b.grid(row=0, column=col, sticky='ew', padx=5, pady=5)
            self.seg_buttons[name] = b
        caption(left, 'OUTPUT FORMAT').pack(anchor='w', padx=16, pady=(0, 2))
        self.format_box = self.combo(left, self.format_label, self.format_changed)
        self.format_box.pack(fill='x', padx=16)
        caption(left, 'VIDEO QUALITY').pack(anchor='w', padx=16, pady=(6, 2))
        self.quality_box = self.combo(left, self.quality, None)
        self.quality_box.pack(fill='x', padx=16)
        right = card(opts)
        right.grid(row=0, column=1, sticky='nsew', padx=(7, 0))
        caption(right, 'SAVE TO').pack(anchor='w', padx=16, pady=(14, 4))
        dest = ctk.CTkFrame(right, fg_color=FIELD, border_color=BORDER, border_width=1, corner_radius=10, height=40)
        dest.pack(fill='x', padx=16)
        ctk.CTkLabel(dest, text=G['folder'], font=(ICONS, 16), text_color=MUTED).pack(side='left', padx=(12, 0))
        ctk.CTkEntry(dest, textvariable=self.folder, border_width=0, fg_color='transparent', height=36,
                     font=(FONT, 14), text_color=TEXT).pack(side='left', fill='x', expand=True, padx=(4, 6))
        btns = ctk.CTkFrame(right, fg_color='transparent')
        btns.pack(anchor='w', padx=16, pady=8)
        button(btns, 'Browse…', self.browse, width=100, height=36).pack(side='left')
        button(btns, f'{G["reveal"]}  Open Folder', self.open_folder, width=140, height=36).pack(side='left', padx=10)
        self.hint = ctk.CTkLabel(right, text='', font=(FONT, 12), text_color=MUTED, anchor='w', justify='left', wraplength=330)
        self.hint.pack(anchor='w', padx=16, pady=(4, 0))
        return page

    def combo(self, parent, variable, command):
        return ctk.CTkComboBox(parent, variable=variable, values=[''], command=command, state='readonly', height=38,
                               corner_radius=10, fg_color=FIELD, border_color=BORDER, border_width=1,
                               button_color=FIELD, button_hover_color='#1f3045', dropdown_fg_color=FIELD,
                               dropdown_hover_color='#25394f', dropdown_text_color=TEXT, text_color=TEXT,
                               font=(FONT, 14), dropdown_font=(FONT, 13))

    def build_queue(self):
        page = self.page()
        self.heading(page, 'Batch Queue', 'Collect several links, then download them one after another.')
        bar = ctk.CTkFrame(page, fg_color='transparent')
        bar.pack(fill='x', padx=36, pady=(0, 10))
        self.start_queue_button = button(bar, 'Start queue', self.start_queue, accent=True, width=150, height=44)
        self.start_queue_button.pack(side='left')
        button(bar, 'Clear queue', self.clear_queue, width=130, height=44).pack(side='left', padx=10)
        self.queue_list = ctk.CTkScrollableFrame(page, fg_color=CARD, border_color=BORDER, border_width=1, corner_radius=16)
        self.queue_list.pack(fill='both', expand=True, padx=36, pady=(0, 24))
        self.refresh_queue()
        return page

    def build_library(self):
        page = self.page()
        self.heading(page, 'Downloads & Library', 'Everything you have saved with SourceDrop.')
        bar = ctk.CTkFrame(page, fg_color='transparent')
        bar.pack(fill='x', padx=36, pady=(0, 10))
        button(bar, 'Clear history', self.clear_library, width=140, height=44).pack(side='left')
        self.library_list = ctk.CTkScrollableFrame(page, fg_color=CARD, border_color=BORDER, border_width=1, corner_radius=16)
        self.library_list.pack(fill='both', expand=True, padx=36, pady=(0, 24))
        self.refresh_library()
        return page

    def build_settings(self):
        page = self.page()
        self.heading(page, 'Settings', 'Preferences are stored on this PC only.')
        box = card(page)
        box.pack(fill='x', padx=36)
        caption(box, 'DEFAULT SAVE FOLDER').pack(anchor='w', padx=22, pady=(18, 6))
        row = ctk.CTkFrame(box, fg_color='transparent')
        row.pack(fill='x', padx=22)
        ctk.CTkEntry(row, textvariable=self.folder, height=44, corner_radius=10, fg_color=FIELD, border_color=BORDER,
                     font=(FONT, 14), text_color=TEXT).pack(side='left', fill='x', expand=True)
        button(row, 'Browse…', self.browse, width=100, height=44).pack(side='left', padx=(10, 0))
        ctk.CTkCheckBox(box, text='Open folder when a download completes', variable=self.open_after, font=(FONT, 14),
                        text_color=TEXT, fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER,
                        checkmark_color='#06241a', command=self.save_settings).pack(anchor='w', padx=22, pady=18)
        upd = card(page)
        upd.pack(fill='x', padx=36, pady=(14, 0))
        caption(upd, 'UPDATES').pack(anchor='w', padx=22, pady=(18, 6))
        self.update_label = ctk.CTkLabel(upd, text=f'You are running v{APP_VERSION}. If a site stops working, a newer release usually fixes it.',
                                         font=(FONT, 13), text_color=MUTED, anchor='w', justify='left', wraplength=700)
        self.update_label.pack(anchor='w', padx=22)
        urow = ctk.CTkFrame(upd, fg_color='transparent')
        urow.pack(anchor='w', padx=22, pady=(12, 18))
        self.update_button = button(urow, 'Check for updates', self.check_updates, accent=True, width=170, height=40)
        self.update_button.pack(side='left')
        button(urow, 'Open releases page', lambda: webbrowser.open(RELEASES_URL), width=170, height=40).pack(side='left', padx=10)
        about = card(page)
        about.pack(fill='x', padx=36, pady=14)
        caption(about, 'ABOUT').pack(anchor='w', padx=22, pady=(18, 6))
        ctk.CTkLabel(about, text=f'SourceDrop {APP_VERSION}\nyt-dlp {yt_dlp.version.__version__}  •  FFmpeg bundled\n'
                                 '© 2026 SourceDrop, made by Wouter Mol.\nPolyForm Noncommercial 1.0.0: free for non-commercial use; see LICENSE.txt.\nAll downloading and conversion runs on your PC. Only download content you own or are permitted to download.',
                     font=(FONT, 13), text_color=MUTED, justify='left', anchor='w', wraplength=700).pack(anchor='w', padx=22, pady=(0, 18))
        return page

    # ------------------------------------------------------------ navigation / state
    def show(self, name):
        for key, frame in self.pages.items():
            frame.pack_forget()
        self.pages[name].pack(fill='both', expand=True)
        for key, item in self.nav.items():
            item.set_active(key == name)
        if name == 'Batch Queue':
            self.refresh_queue()
        elif name == 'Downloads & Library':
            self.refresh_library()

    def save_settings(self):
        self.settings.update(folder=self.folder.get(), open_after=self.open_after.get())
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
            hint = 'Audio uses the best available source audio. WAV / FLAC do not restore lost quality.'
        elif 'MP4' in kind:
            hint = 'MP4 re-encodes to H.264 for broad compatibility. Conversion takes longer and can lose some quality.'
        else:
            hint = 'Source mode preserves original codecs without re-encoding (Lossless).'
        self.hint.configure(text=hint)
        lossless = 'source' in kind or 'original' in kind
        self.footer_info.set('Ready  •  Lossless conversion active' if lossless else 'Ready  •  Re-encoding enabled')
        if self.info:
            self.chips['Estimated Size'].set(human_size(estimate_size(self.info, self.quality.get())) if not audio else '—')

    def source_changed(self, *_):
        self.inspected_url = None
        self.info = None
        self.verified.pack_forget()
        self.quality.set('Best available (source)')
        self.quality_box.configure(values=[self.quality.get()])
        self.title_label.configure(text='Analyze a link to see its quality')
        self.sub_label.configure(text='Source details need to be checked for this link.')
        for chip in self.chips.values():
            chip.set('—')
        self.set_thumbnail(None, '')

    def set_thumbnail(self, data, duration):
        self.thumb_ref = ctk.CTkImage(thumbnail_image(data, duration), size=(184, 104))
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
            self.url.set(self.root.clipboard_get().strip())
        except tk.TclError:
            pass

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

    def start(self, action):
        if self.busy:
            return
        self.set_busy(True)
        self.progress.set(0)
        def run():
            try:
                action()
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
            with yt_dlp.YoutubeDL({'quiet': True, 'noplaylist': True, 'socket_timeout': 30}) as ydl:
                info = ydl.extract_info(url, download=False)
            if info.get('_type') in ('playlist', 'multi_video'):
                raise ValueError('Please use a link to one video, rather than a playlist.')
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
        quality = self.quality.get() if url == self.inspected_url else 'Best available (source)'
        title = self.info.get('title') if self.info and url == self.inspected_url else url
        return dict(url=url, kind=self.kind(), quality=quality, folder=self.folder.get(), title=title)

    def download(self):
        job = self.current_job()
        if not job:
            return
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
        def action():
            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
            for n, job in enumerate(jobs, 1):
                Path(job['folder']).mkdir(parents=True, exist_ok=True)
                label = f' ({n}/{len(jobs)})' if len(jobs) > 1 else ''
                opts = download_options(job['kind'], job['quality'], job['folder'], ffmpeg)
                def hook(d, label=label):
                    if d['status'] == 'downloading':
                        total = d.get('total_bytes') or d.get('total_bytes_estimate')
                        pct = min(100, d.get('downloaded_bytes', 0) * 100 / total) if total else 0
                        self.events.put(('progress', (pct, d.get('speed'), label)))
                    elif d['status'] == 'finished':
                        self.events.put(('status', f'Status: Download complete{label}. Processing media…'))
                opts['progress_hooks'] = [hook]
                with yt_dlp.YoutubeDL(opts) as ydl:
                    result = ydl.extract_info(job['url'], download=True)
                path = None
                try:
                    path = result['requested_downloads'][0]['filepath']
                except (KeyError, IndexError, TypeError):
                    pass
                self.events.put(('done', (job, result.get('title') or job['title'], path, from_queue)))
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
                    best = best_video(info)
                    choices = format_choices(info)
                    self.quality_box.configure(values=choices)
                    self.quality.set(choices[0])
                    self.title_label.configure(text=info.get('title', 'Media source'))
                    who = info.get('uploader') or info.get('channel') or ''
                    site = info.get('extractor_key') or ''
                    self.sub_label.configure(text='  •  '.join(x for x in (site, who, clock(info.get('duration'))) if x))
                    self.chips['Resolution'].set(resolution_label(best) if best else 'Not reported')
                    self.chips['Frame Rate'].set(f"{best['fps']:g} fps" if best and best.get('fps') else '—')
                    v = codec_name(best.get('vcodec')) if best else None
                    audio = [f for f in info.get('formats', []) if f.get('vcodec') in ('none', None) and f.get('acodec') not in ('none', None)]
                    a = codec_name(max(audio, key=lambda f: f.get('abr') or 0).get('acodec'), False) if audio else codec_name(info.get('acodec'), False)
                    fmt = ' / '.join(x for x in (f'{v} Video' if v else None, f'{a} Audio' if a else None) if x)
                    self.chips['Format'].set(fmt or '—')
                    self.chips['Estimated Size'].set(human_size(estimate_size(info, choices[0])))
                    self.set_thumbnail(data, clock(info.get('duration')))
                    self.verified.pack(side='right', padx=(0, 10), before=self.entry)
                    self.status.set('Status: Source checked. Best quality selected by default.')
                elif event == 'progress':
                    pct, speed, label = value
                    self.progress.set(pct / 100)
                    self.status.set(f'Status: Downloading{label}… {pct:.0f}%')
                    if speed:
                        self.footer_info.set(f'Downloading  •  Network speed: {speed * 8 / 1e6:.0f} Mbps')
                elif event == 'status':
                    self.status.set(value)
                elif event == 'done':
                    job, title, path, from_queue = value
                    self.progress.set(1)
                    self.status.set(f'Status: Saved to {job["folder"]}')
                    self.format_changed()
                    self.library.insert(0, dict(title=title, path=path or '', folder=job['folder'], kind=job['kind']))
                    self.library = self.library[:200]
                    save_json('library.json', self.library)
                    if from_queue and job in self.jobs:
                        self.jobs.remove(job)
                        self.nav['Batch Queue'].set_badge(len(self.jobs))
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
    def list_row(self, parent, title, sub, actions):
        row = ctk.CTkFrame(parent, fg_color=FIELD, corner_radius=10)
        row.pack(fill='x', padx=10, pady=5)
        text = ctk.CTkFrame(row, fg_color='transparent')
        text.pack(side='left', fill='x', expand=True, padx=14, pady=10)
        ctk.CTkLabel(text, text=title, font=(FONT, 14, 'bold'), text_color=TEXT, anchor='w').pack(anchor='w')
        ctk.CTkLabel(text, text=sub, font=(FONT, 12), text_color=MUTED, anchor='w').pack(anchor='w')
        for label, cmd in actions:
            button(row, label, cmd, width=110, height=34).pack(side='right', padx=(0, 10), pady=10)

    def empty(self, parent, text):
        ctk.CTkLabel(parent, text=text, font=(FONT, 14), text_color=MUTED).pack(pady=40)

    def refresh_queue(self):
        for w in self.queue_list.winfo_children():
            w.destroy()
        if not self.jobs:
            self.empty(self.queue_list, 'The queue is empty. Tick “Add to queue” on the Downloader page.')
        for job in self.jobs:
            self.list_row(self.queue_list, job['title'] or job['url'], f"{job['kind']}  •  {job['quality']}",
                          [('Remove', lambda j=job: self.remove_job(j))])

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
        if not self.library:
            self.empty(self.library_list, 'No downloads yet.')
        for item in self.library:
            name = Path(item['path']).name if item.get('path') else item['folder']
            self.list_row(self.library_list, item['title'], name,
                          [('Show in folder', lambda i=item: self.reveal(i.get('path') or i['folder']))])

    def clear_library(self):
        self.library = []
        save_json('library.json', [])
        self.refresh_library()


if __name__ == '__main__':
    ctk.set_appearance_mode('dark')
    root = ctk.CTk()
    App(root)
    root.mainloop()





