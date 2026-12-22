"""SourceDrop - local media downloader and converter. No server or account required.

Copyright (c) 2026 SourceDrop, made by Wouter Mol.
Licensed under PolyForm Noncommercial 1.0.0; see LICENSE.txt.
"""
import ctypes
import hashlib
import io
import json
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
import weakref
import webbrowser
import winreg
import zipfile
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
import tkinter as tk
from tkinter import filedialog
import customtkinter as ctk
from PIL import Image, ImageDraw, ImageFont
import yt_dlp
import imageio_ffmpeg
try:
    from tkinterdnd2 import TkinterDnD, DND_TEXT
except Exception:
    TkinterDnD = DND_TEXT = None

YTDLP_DIR = Path(os.environ.get('APPDATA', Path.home())) / 'SourceDrop' / 'yt-dlp'
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def numbers(text):
    return tuple(int(n) for n in re.findall(r'\d+', text))


def _wheel_version(path):
    return numbers(path.name.split('-')[1])


def _forget_ytdlp():
    for name in [m for m in sys.modules if m.split('.')[0] in ('yt_dlp', 'yt_dlp_ejs')]:
        del sys.modules[name]


def _load_downloaded_ytdlp():
    """Prefer a newer yt-dlp wheel saved by the in-app updater over the bundled copy."""
    global yt_dlp
    try:
        wheels = sorted(YTDLP_DIR.glob('yt_dlp-*.whl'), key=_wheel_version)
        used = []
        if wheels and _wheel_version(wheels[-1]) > numbers(yt_dlp.version.__version__):
            # yt-dlp-ejs holds the YouTube scripts and has to match the yt-dlp version.
            used = [wheels[-1], *sorted(YTDLP_DIR.glob('yt_dlp_ejs-*.whl'), key=_wheel_version)[-1:]]
            sys.path[:0] = [str(w) for w in used]
            _forget_ytdlp()
            try:
                import yt_dlp as newer
                newer.YoutubeDL({'quiet': True}).close()
                yt_dlp = newer
            except Exception:
                for w in used:
                    sys.path.remove(str(w))
                _forget_ytdlp()
                import yt_dlp as original
                yt_dlp = original
        # Old wheels are only removed here: yt-dlp keeps importing from the wheel in use while the app runs.
        for old in YTDLP_DIR.glob('*.whl'):
            if old not in used:
                old.unlink(missing_ok=True)
    except Exception:
        pass


_load_downloaded_ytdlp()
from yt_dlp.postprocessor import FFmpegPostProcessor, get_postprocessor  # noqa: E402  (must follow the wheel check)
from yt_dlp.postprocessor.common import PostProcessor  # noqa: E402
from yt_dlp.utils import DownloadCancelled, PostProcessingError  # noqa: E402

try:  # FFmpeg is bundled and passed via ffmpeg_location, but yt-dlp only looks for it on PATH when checking partial downloads
    from yt_dlp.downloader.external import FFmpegFD
    FFmpegFD.available = classmethod(lambda cls, path=None: True)
except Exception:
    pass



def read_media(self, path, opts=()):
    """Stands in for ffprobe, which is not bundled: the same basic facts, read from FFmpeg's own output."""
    text = subprocess.run([self.executable, '-hide_banner', '-i', str(path)], capture_output=True,
                          stdin=subprocess.DEVNULL, creationflags=NO_WINDOW).stderr.decode('utf-8', 'replace')
    found = re.search(r'Duration: (\d+):(\d+):([\d.]+)', text)
    duration = int(found[1]) * 3600 + int(found[2]) * 60 + float(found[3]) if found else None
    streams = []
    for part in re.split(r'\n\s*Stream #', text.split('\nAt least one output')[0])[1:]:
        kind = re.search(r'(Video|Audio|Subtitle|Attachment|Data): (\w+)', part)
        tags = {k.lower(): v.strip() for k, v in re.findall(r'\n\s+(\w+)\s*: (.*)', part)}
        streams.append(dict(index=len(streams), codec_type=kind[1].lower() if kind else None, codec_name=kind[2] if kind else None, tags=tags))
    return {'format': {'duration': duration}, 'streams': streams}


_with_ffprobe = FFmpegPostProcessor.get_metadata_object
FFmpegPostProcessor.get_metadata_object = lambda self, path, opts=[]: (
    _with_ffprobe(self, path, opts) if self.probe_basename == 'ffprobe' else read_media(self, path))

CHILDREN = weakref.WeakSet()  # running helper processes, so Cancel can stop them at once
_popen_init = yt_dlp.utils.Popen.__init__


def _tracked_init(self, *args, **kwargs):
    _popen_init(self, *args, **kwargs)
    self.sd_thread = threading.get_ident()
    CHILDREN.add(self)


yt_dlp.utils.Popen.__init__ = _tracked_init


def stop_ffmpeg(thread=None):
    """Stop every running FFmpeg, or only the one that belongs to one download thread."""
    for proc in list(CHILDREN):
        try:
            if thread and proc.sd_thread != thread:
                continue
            name = proc.args if isinstance(proc.args, str) else str(proc.args[0])
            if 'ffmpeg' in name.lower() and proc.poll() is None:
                subprocess.Popen.kill(proc)
        except Exception:
            pass


APP_VERSION = '2.2.0'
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
                 'MP4 · H.264 + AAC (plays everywhere)': 'Video · MP4'}
AUDIO_FORMATS = {'Original audio (no conversion)': 'Audio · original',
                 'MP3 · Plays everywhere': 'Audio · MP3', 'WAV · Uncompressed': 'Audio · WAV',
                 'FLAC · Lossless': 'Audio · FLAC', 'M4A · AAC': 'Audio · M4A'}
PLATFORMS = ['youtube', 'vimeo', 'twitch', 'tiktok', 'soundcloud', 'bandcamp', 'mixcloud', 'facebook',
             'instagram', 'x', 'reddit', 'dailymotion', 'rumble', 'kick']
TEMPLATES = {'Title [id]': '%(title).160s [%(id)s]', 'Artist - Title': '%(artist,uploader|Unknown)s - %(title).140s',
             'Title only': '%(title).160s'}
SPONSOR_CATEGORIES = ['sponsor', 'selfpromo']
SUB_LANGS = {'English': ['en.*'], 'Nederlands': ['nl.*'], 'Deutsch': ['de.*'], 'Français': ['fr.*'],
             'Español': ['es.*'], 'Italiano': ['it.*'], 'Português': ['pt.*'], 'All': ['all', '-live_chat']}
BEST = 'Best'
DEFAULTS = dict(open_after=True, watch_clipboard=False, embed_meta=True, subtitles=False, sponsorblock=False,
                auto_update=True, template='Title [id]', mp3_bitrate='320', normalize=False, cookies='Off',
                proxy='', limit='', notify=True, language='', sub_lang='English', cookie_file='',
                last_mode='Video', last_format='', width=0, height=0, maximized=False, checked=0, parallel='2')
NL = {
    'Downloader': 'Downloaden',
    'Batch Queue': 'Wachtrij',
    'Downloads & Library': 'Downloads & bibliotheek',
    'Settings': 'Instellingen',
    'Media Converter': 'Mediaconverter',
    'Save it your way.': 'Sla het op zoals jij wilt.',
    'Video or audio. Original quality, straight to your PC.': 'Video of audio. Originele kwaliteit, direct naar je pc.',
    'MEDIA LINK': 'MEDIALINK',
    'and 1000+ more': 'en 1000+ meer',
    'Analyze Link': 'Link analyseren',
    'https://  —  paste a media link': 'https://  —  plak een medialink',
    'Verified Source': 'Bron geverifieerd',
    'Analyze a link to see its quality': 'Analyseer een link om de kwaliteit te zien',
    'Video': 'Video',
    'Audio Only': 'Alleen audio',
    'OUTPUT FORMAT': 'UITVOERFORMAAT',
    'VIDEO QUALITY': 'VIDEOKWALITEIT',
    'SAVE TO': 'OPSLAAN IN',
    'Browse…': 'Bladeren…',
    'Open Folder': 'Map openen',
    'Download & Convert': 'Downloaden & converteren',
    'Add to queue': 'Aan wachtrij toevoegen',
    'Open folder on completion': 'Map openen na afloop',
    'TRIM (OPTIONAL)': 'INKORTEN (OPTIONEEL)',
    'Start (0:00)': 'Start (0:00)',
    'End (1:30)': 'Einde (1:30)',
    'Resolution': 'Resolutie',
    'Format': 'Formaat',
    'Est. Size': 'Gesch. grootte',
    'Status: Paste a link, then analyze it.': 'Status: Plak een link en analyseer hem.',
    'Audio uses the best available source audio. WAV / FLAC do not restore lost quality.': 'Audio gebruikt de best beschikbare bronaudio. WAV / FLAC herstellen geen verloren kwaliteit.',
    'Pause': 'Pauze',
    'Resume': 'Hervatten',
    'Cancel': 'Annuleren',
    'Paste': 'Plakken',
    'Collect several links, then download them one after another.': 'Verzamel meerdere links en download ze na elkaar.',
    'Start queue': 'Wachtrij starten',
    'Clear queue': 'Wachtrij legen',
    'Remove': 'Verwijderen',
    'Everything you have saved with SourceDrop.': 'Alles wat je met SourceDrop hebt opgeslagen.',
    'Clear history': 'Geschiedenis wissen',
    'Show in folder': 'In map tonen',
    'Open': 'Openen',
    'Download again': 'Opnieuw',
    'Search downloads…': 'Zoek in downloads…',
    'No downloads yet.': 'Nog geen downloads.',
    'Preferences are stored on this PC only.': 'Voorkeuren worden alleen op deze pc bewaard.',
    'DEFAULT SAVE FOLDER': 'STANDAARD OPSLAGMAP',
    'Open folder when a download completes': 'Map openen als een download klaar is',
    'DOWNLOAD OPTIONS': 'DOWNLOADOPTIES',
    'FILE NAME': 'BESTANDSNAAM',
    'UPDATES': 'UPDATES',
    'ABOUT': 'OVER',
    'Check for updates': 'Controleren op updates',
    'Open releases page': 'Releasepagina openen',
    'Update yt-dlp': 'yt-dlp bijwerken',
    'Embed cover art, tags and chapters in the file': 'Albumhoes, tags en hoofdstukken in het bestand opnemen',
    'Skip sponsor and self-promo segments on YouTube (SponsorBlock)': 'Sponsor- en reclamefragmenten op YouTube overslaan (SponsorBlock)',
    'Auto-fill the link box when I copy a link': 'Linkvak automatisch invullen als ik een link kopieer',
    'Show a notification when downloads finish': 'Melding tonen als downloads klaar zijn',
    'AUDIO & NETWORK': 'AUDIO & NETWERK',
    'MP3 BITRATE (KBPS)': 'MP3-BITRATE (KBPS)',
    'Normalize loudness (audio conversions)': 'Volume normaliseren (audioconversies)',
    'COOKIES FROM BROWSER (OPT-IN)': 'COOKIES UIT BROWSER (OPTIONEEL)',
    'Lets SourceDrop use your browser login for sites that need one. Cookies are only read locally.': 'Laat SourceDrop je browserlogin gebruiken voor sites die dat vereisen. Cookies worden alleen lokaal gelezen.',
    'PROXY': 'PROXY',
    'SPEED LIMIT (MB/S)': 'SNELHEIDSLIMIET (MB/S)',
    'LANGUAGE (RESTART TO APPLY)': 'TAAL (HERSTART OM TOE TE PASSEN)',
    'MKV · Source quality (keep original codecs)': 'MKV · Bronkwaliteit (originele codecs behouden)',
    'MP4 · H.264 + AAC (plays everywhere)': 'MP4 · H.264 + AAC (speelt overal af)',
    'Original audio (no conversion)': 'Originele audio (geen conversie)',
    'MP3 · Plays everywhere': 'MP3 · Speelt overal af',
    'WAV · Uncompressed': 'WAV · Ongecomprimeerd',
    'FLAC · Lossless': 'FLAC · Verliesvrij',
    'M4A · AAC': 'M4A · AAC',
    'Not reported': 'Niet opgegeven',
    'Best available (source)': 'Beste beschikbaar (bron)',
    'Best available (Source: {source})': 'Beste beschikbaar (bron: {source})',
    'Best quality': 'Beste kwaliteit',
    'Audio only': 'Alleen audio',
    'Off': 'Uit',
    'All': 'Alle',
    'Title [id]': 'Titel [id]',
    'Artist - Title': 'Artiest - Titel',
    'Title only': 'Alleen titel',
    'SUBTITLE LANGUAGE': 'TAAL VAN ONDERTITELS',
    'Download and embed subtitles (video, when available)': 'Ondertitels downloaden en insluiten (video, indien beschikbaar)',
    '0 = unlimited': '0 = onbeperkt',
    'Load whole playlist': 'Hele playlist laden',
    'Playlist / album': 'Playlist / album',
    'Best per item': 'Beste per item',
    '{n} items': '{n} items',
    'Media source': 'Mediabron',
    'Resolution, frame rate and source details will appear here.': 'Resolutie, framerate en brongegevens verschijnen hier.',
    'Source details need to be checked for this link.': 'De brongegevens van deze link moeten nog worden gecontroleerd.',
    'Reading source details…': 'Brongegevens lezen…',
    'Status: Reading source details…': 'Status: Brongegevens lezen…',
    'Storage: {size} GB free': 'Opslag: {size} GB vrij',
    'Lets SourceDrop use your browser login for sites that need one. Cookies are only read locally. Firefox or a cookies.txt file works best; Chrome, Edge and Brave often block it.': 'Laat SourceDrop je browserlogin gebruiken voor sites die dat vereisen. Cookies worden alleen lokaal gelezen. Firefox of een cookies.txt-bestand werkt het best; Chrome, Edge en Brave blokkeren dit vaak.',
    'You are running v{version}. If a site stops working, a newer release usually fixes it.': 'Je gebruikt v{version}. Als een site niet meer werkt, lost een nieuwere versie dat meestal op.',
    'Check for updates on start; yt-dlp updates itself (keeps sites working)': 'Bij het starten op updates controleren; yt-dlp werkt zichzelf bij (houdt sites werkend)',
    'PolyForm Noncommercial 1.0.0: free for non-commercial use; see LICENSE.txt.': 'PolyForm Noncommercial 1.0.0: gratis voor niet-commercieel gebruik; zie LICENSE.txt.',
    'All downloading and conversion runs on your PC. Only download content you own or are permitted to download.': 'Alles wordt op je eigen pc gedownload en geconverteerd. Download alleen materiaal dat van jou is of dat je mag downloaden.',
    'Plays on any device. H.264 sources are copied without quality loss; other codecs (often 1440p and 4K) are converted, which takes longer.': 'Speelt af op elk apparaat. H.264-bronnen worden zonder kwaliteitsverlies gekopieerd; andere codecs (vaak 1440p en 4K) worden geconverteerd, wat langer duurt.',
    'Keeps the original codecs without re-encoding. Trimmed parts are re-encoded for an exact cut.': 'Behoudt de originele codecs zonder hercoderen. Ingekorte delen worden hercodeerd voor een exacte knip.',
    'Ready  •  Original quality': 'Klaar  •  Originele kwaliteit',
    'Ready  •  Converts when needed': 'Klaar  •  Converteert indien nodig',
    'Status: {n} links added to the queue': 'Status: {n} links aan de wachtrij toegevoegd',
    'Status: Added to queue  •  {n} waiting': 'Status: Aan wachtrij toegevoegd  •  {n} wachtend',
    'Added to the queue. It starts after the current download.': 'Aan de wachtrij toegevoegd. Start na de huidige download.',
    'Status: Starting download…': 'Status: Download starten…',
    'Status: Cancelling…': 'Status: Annuleren…',
    'Status: Paused': 'Status: Gepauzeerd',
    'Status: Downloading{label}…': 'Status: Downloaden{label}…',
    'Status: Downloading{label}… {pct}%': 'Status: Downloaden{label}… {pct}%',
    'Status: Downloading the selected part…': 'Status: Het gekozen deel downloaden…',
    'Status: Processing media{label}…': 'Status: Media verwerken{label}…',
    'Status: Converting{label}… {pct}%': 'Status: Converteren{label}… {pct}%',
    '{time} left': 'nog {time}',
    'Status: Saved to {folder}': 'Status: Opgeslagen in {folder}',
    'Status: {ok} saved, {failed} not available': 'Status: {ok} opgeslagen, {failed} niet beschikbaar',
    'Status: Finished  •  {ok} saved, {failed} failed': 'Status: Klaar  •  {ok} opgeslagen, {failed} mislukt',
    'Finished: {ok} saved, {failed} failed': 'Klaar: {ok} opgeslagen, {failed} mislukt',
    'Status: Download cancelled.': 'Status: Download geannuleerd.',
    'Status: Could not complete the request.': 'Status: De opdracht kon niet worden voltooid.',
    'Status: Playlist found with {n} items. They are saved in their own folder.': 'Status: Playlist gevonden met {n} items. Ze krijgen een eigen map.',
    'Status: Source checked. Best quality selected by default.': 'Status: Bron gecontroleerd. De beste kwaliteit is gekozen.',
    'Status: This is a live stream. It can be saved after it has ended.': 'Status: Dit is een livestream. Opslaan kan zodra die is afgelopen.',
    'Browser cookies could not be read, so SourceDrop continues without them.': 'Browsercookies konden niet worden gelezen; SourceDrop gaat verder zonder.',
    'Waiting': 'Wachtend',
    'Failed': 'Mislukt',
    'Done': 'Klaar',
    'Downloading': 'Downloaden',
    'The queue is empty. Tick “Add to queue” on the Downloader page, or paste several links at once.': 'De wachtrij is leeg. Vink “Aan wachtrij toevoegen” aan op de downloadpagina, of plak meerdere links tegelijk.',
    'Nothing found.': 'Niets gevonden.',
    'File moved or deleted': 'Bestand verplaatst of verwijderd',
    'Show more': 'Meer tonen',
    'Remove all entries from the library?': 'Alle items uit de bibliotheek verwijderen?',
    'Your downloaded files stay where they are.': 'Je gedownloade bestanden blijven gewoon staan.',
    'Cut': 'Knippen',
    'Copy': 'Kopiëren',
    'Select all': 'Alles selecteren',
    'Later': 'Later',
    'Copy details': 'Details kopiëren',
    'Download in progress': 'Download bezig',
    'Closing SourceDrop stops the current downloads.': 'Als je SourceDrop sluit, stoppen de huidige downloads.',
    'Links in the queue are kept for next time.': 'Links in de wachtrij blijven bewaard.',
    'Close anyway': 'Toch sluiten',
    'Keep downloading': 'Doorgaan met downloaden',
    'Choose a cookies.txt file': 'Kies een cookies.txt-bestand',
    'Cannot Open Folder': 'Map kan niet worden geopend',
    'This folder cannot be opened or created.': 'Deze map kan niet worden geopend of gemaakt.',
    'Choose another folder, such as Downloads.': 'Kies een andere map, zoals Downloads.',
    'Invalid Link': 'Ongeldige link',
    'Invalid Media Link': 'Ongeldige medialink',
    'Please paste a complete https:// media URL.': 'Plak een volledige https://-link naar een video of audiotrack.',
    'Check that the link was copied fully.': 'Controleer of de link volledig is gekopieerd.',
    'Invalid Time': 'Ongeldige tijd',
    'Invalid Trim Time': 'Ongeldige tijd voor inkorten',
    'The end time must be later than the start time.': 'De eindtijd moet later zijn dan de starttijd.',
    'The start time is past the end of this video ({length}).': 'De starttijd ligt na het einde van deze video ({length}).',
    'Trimming works for a single video, not for a whole playlist.': 'Inkorten werkt voor één video, niet voor een hele playlist.',
    'Use a time like 1:23 or 0:01:23 (seconds also work).': 'Gebruik een tijd zoals 1:23 of 0:01:23 (seconden mag ook).',
    'Already Downloaded': 'Al gedownload',
    'You already saved this link with SourceDrop.': 'Je hebt deze link al opgeslagen met SourceDrop.',
    'Download it again to get a second copy.': 'Download opnieuw voor een tweede exemplaar.',
    'Download anyway': 'Toch downloaden',
    'Checking for a newer yt-dlp…': 'Zoeken naar een nieuwere yt-dlp…',
    'Checking GitHub for the latest release…': 'Op GitHub zoeken naar de nieuwste versie…',
    'No published release found yet. You are running v{version}.': 'Nog geen uitgebrachte versie gevonden. Je gebruikt v{version}.',
    'Update Available': 'Update beschikbaar',
    'Update available: {new}': 'Update beschikbaar: {new}',
    'SourceDrop {new} is available. You are running v{version}.': 'SourceDrop {new} is beschikbaar. Je gebruikt v{version}.',
    'Newer releases fix sites that stopped working.': 'Nieuwere versies herstellen sites die niet meer werkten.',
    'You are up to date (v{version}).': 'Je hebt de nieuwste versie (v{version}).',
    'Could not check for updates. Check your internet connection, or open the releases page.': 'Controleren op updates is mislukt. Controleer je internetverbinding of open de releasepagina.',
    'yt-dlp {version} downloaded. Restart SourceDrop to use it.': 'yt-dlp {version} gedownload. Herstart SourceDrop om het te gebruiken.',
    'yt-dlp is up to date ({version}).': 'yt-dlp is bijgewerkt ({version}).',
    'Could not update yt-dlp. Check your internet connection and try again.': 'yt-dlp bijwerken is mislukt. Controleer je internetverbinding en probeer het opnieuw.',
    'Browser Cookies Unavailable': 'Browsercookies niet beschikbaar',
    'SourceDrop could not read cookies from the selected browser.': 'SourceDrop kon de cookies van de gekozen browser niet lezen.',
    'Chrome, Edge and Brave often block this. Firefox or a cookies.txt file works best, or set cookies to Off in Settings.': 'Chrome, Edge en Brave blokkeren dit vaak. Firefox of een cookies.txt-bestand werkt het best, of zet cookies uit bij Instellingen.',
    'Live Stream': 'Livestream',
    'This stream is still live.': 'Deze stream is nog live.',
    'Try again when the broadcast has ended.': 'Probeer het opnieuw als de uitzending is afgelopen.',
    'Disk Full': 'Schijf vol',
    'There is not enough free space to save this file.': 'Er is niet genoeg vrije ruimte om dit bestand op te slaan.',
    'Free up space or choose another folder.': 'Maak ruimte vrij of kies een andere map.',
    'Cannot Save Here': 'Opslaan lukt hier niet',
    'Windows does not allow saving in this folder.': 'Windows staat opslaan in deze map niet toe.',
    'Protected Video': 'Beveiligde video',
    'This video is DRM-protected and cannot be saved.': 'Deze video is met DRM beveiligd en kan niet worden opgeslagen.',
    'Download Blocked': 'Download geblokkeerd',
    'The site refused the download (HTTP 403).': 'De site weigerde de download (HTTP 403).',
    'Try again in a moment. If it keeps failing, use Settings → Update yt-dlp.': 'Probeer het zo opnieuw. Blijft het misgaan, gebruik dan Instellingen → yt-dlp bijwerken.',
    'Too Many Requests': 'Te veel verzoeken',
    'The site is temporarily limiting requests from your connection.': 'De site beperkt tijdelijk het aantal verzoeken vanaf jouw verbinding.',
    'Wait a few minutes and try again, or set a speed limit in Settings.': 'Wacht een paar minuten en probeer het opnieuw, of stel een snelheidslimiet in.',
    'Login Required': 'Inloggen vereist',
    'This video needs an account or is private.': 'Voor deze video is een account nodig, of hij is privé.',
    'Sites like Instagram and X often need this. In Settings you can opt in to using your browser cookies.': 'Sites als Instagram en X vragen dit vaak. Bij Instellingen kun je het gebruik van je browsercookies inschakelen.',
    'Unsupported Link': 'Link niet ondersteund',
    'SourceDrop cannot read this link.': 'SourceDrop kan deze link niet lezen.',
    'Use a link that points to a single video or audio page.': 'Gebruik een link naar één video- of audiopagina.',
    'Video Unavailable': 'Video niet beschikbaar',
    'This video is not available.': 'Deze video is niet beschikbaar.',
    'It may be private, deleted or blocked in your region.': 'Hij is misschien privé, verwijderd of geblokkeerd in jouw regio.',
    'Site Changed': 'Site gewijzigd',
    'The site changed and this version of yt-dlp cannot read it yet.': 'De site is gewijzigd en deze versie van yt-dlp kan hem nog niet lezen.',
    'Use Settings → Update yt-dlp. If it still fails, the fix has to come from yt-dlp itself.': 'Gebruik Instellingen → yt-dlp bijwerken. Helpt dat niet, dan moet de oplossing van yt-dlp zelf komen.',
    'No Connection': 'Geen verbinding',
    'SourceDrop could not reach the site.': 'SourceDrop kon de site niet bereiken.',
    'Check your internet connection and try again.': 'Controleer je internetverbinding en probeer het opnieuw.',
    'Download Failed': 'Download mislukt',
    'Something went wrong.': 'Er ging iets mis.',
    'Some sites require login or block downloads.': 'Sommige sites vereisen een login of blokkeren downloads.',
    'DOWNLOADS AT ONCE': 'DOWNLOADS TEGELIJK',
    'Added. It downloads at the same time.': 'Toegevoegd. Wordt tegelijk gedownload.',
    'Status: {n} downloads running… {pct}%': 'Status: {n} downloads bezig… {pct}%',
    'Choose items': 'Items kiezen',
    'Select none': 'Niets selecteren',
    'Use these items': 'Deze items gebruiken',
    '{n} of {total} items': '{n} van {total} items',
    'Update now': 'Nu bijwerken',
    'Downloading the update… {pct}%': 'Update downloaden… {pct}%',
    'Checking the update…': 'Update controleren…',
    'Update ready': 'Update klaar',
    'Update ready. Restart to use it.': 'Update klaar. Start opnieuw om hem te gebruiken.',
    'SourceDrop {new} is downloaded and checked.': 'SourceDrop {new} is gedownload en gecontroleerd.',
    'Choose Later and it is used the next time you open SourceDrop.': 'Kies Later en hij wordt gebruikt als je SourceDrop de volgende keer opent.',
    'Restart now': 'Nu opnieuw starten',
    'Update failed': 'Bijwerken mislukt',
    'The update could not be installed. Your current version still works.': 'De update kon niet worden geïnstalleerd. Je huidige versie werkt nog.',
    'You can also download it from the releases page.': 'Je kunt hem ook downloaden van de releasepagina.',
    'Installing…': 'Installeren…',
    'Installed': 'Geïnstalleerd',
    'Install on this PC': 'Op deze pc installeren',
    'SourceDrop is now in your Start menu.': 'SourceDrop staat nu in je Startmenu.',
    'You can delete the file you downloaded after closing this window.': 'Na het sluiten van dit venster kun je het gedownloade bestand verwijderen.',
    'START MENU & BROWSER': 'STARTMENU & BROWSER',
    'Install SourceDrop in your Start menu, and add a button to your browser that sends the page you are on to SourceDrop.': 'Zet SourceDrop in je Startmenu en voeg een knop aan je browser toe die de geopende pagina naar SourceDrop stuurt.',
    'Add browser button': 'Browserknop toevoegen',
    'Add the browser button': 'De browserknop toevoegen',
    'Drag this button to your bookmarks bar (Ctrl+Shift+B shows the bar):': 'Sleep deze knop naar je bladwijzerbalk (Ctrl+Shift+B toont de balk):',
    'On a page with a video or song, click it. SourceDrop opens with the link filled in. The first time, your browser asks for permission.': 'Klik erop bij een video of nummer. SourceDrop opent met de link ingevuld. De eerste keer vraagt je browser om toestemming.',
    'Remove SourceDrop from this PC? Your downloads and settings stay.': 'SourceDrop van deze pc verwijderen? Je downloads en instellingen blijven bewaard.',
    'Install SourceDrop {version} for your Windows account?': 'SourceDrop {version} installeren voor je Windows-account?',
    'SourceDrop is still open. Close it and try again.': 'SourceDrop is nog open. Sluit het en probeer het opnieuw.',
    'SourceDrop has been removed.': 'SourceDrop is verwijderd.',
}
NL_KINDS = {'Video · source quality': 'Video · bronkwaliteit', 'Audio · original': 'Audio · origineel'}
CURRENT_LANG = 'English'


def tr(text, **values):
    text = NL.get(text, text) if CURRENT_LANG == 'Nederlands' else text
    return text.format(**values) if values else text


COOKIE_FILE = 'cookies.txt'
BROWSERS = ['Off', 'Firefox', 'Chrome', 'Edge', 'Brave', COOKIE_FILE]
BITRATES = ['128', '192', '256', '320']
LANGUAGES = ['English', 'Nederlands']
PARALLEL = ['1', '2', '3']
CHOICES = dict(template=list(TEMPLATES), mp3_bitrate=BITRATES, language=LANGUAGES, sub_lang=list(SUB_LANGS), cookies=BROWSERS, parallel=PARALLEL)
RED = '#ef4b4b'
LIBRARY_PAGE = 40
WINDOW_TITLE = f'SourceDrop — Media Converter v{APP_VERSION.rsplit(".", 1)[0]}'


def shorten(text, length):
    text = str(text)
    return text if len(text) <= length else text[:length - 1] + '…'


def clean_error(raw):
    text = re.sub(r'\x1b\[[0-9;]*m', '', str(raw or '')).strip()
    return re.sub(r'^(ERROR:\s*)+', '', text)


def is_cookie_error(raw):
    low = clean_error(raw).lower()
    return 'dpapi' in low or 'cookie' in low and any(k in low for k in ('could not', 'failed', 'decrypt', 'copy', 'netscape'))


def explain_error(raw):
    """Turn a yt-dlp error into (heading, message, hint)."""
    text = clean_error(raw)
    low = text.lower()
    has = lambda *words: any(w in low for w in words)
    if is_cookie_error(text):
        found = ('Browser Cookies Unavailable', 'SourceDrop could not read cookies from the selected browser.',
                 'Chrome, Edge and Brave often block this. Firefox or a cookies.txt file works best, or set cookies to Off in Settings.')
    elif has('live stream'):
        found = ('Live Stream', 'This stream is still live.', 'Try again when the broadcast has ended.')
    elif has('no space left', 'disk full', 'not enough space'):
        found = ('Disk Full', 'There is not enough free space to save this file.', 'Free up space or choose another folder.')
    elif has('permission denied', 'access is denied', 'winerror 5]', 'read-only'):
        found = ('Cannot Save Here', 'Windows does not allow saving in this folder.', 'Choose another folder, such as Downloads.')
    elif re.search(r'\bdrm\b', low):
        found = ('Protected Video', 'This video is DRM-protected and cannot be saved.', None)
    elif re.search(r'http error 403|403:? forbidden|3436169992', low):
        found = ('Download Blocked', 'The site refused the download (HTTP 403).',
                 'Try again in a moment. If it keeps failing, use Settings → Update yt-dlp.')
    elif re.search(r'http error 429|too many requests|rate.?limit', low):
        found = ('Too Many Requests', 'The site is temporarily limiting requests from your connection.',
                 'Wait a few minutes and try again, or set a speed limit in Settings.')
    elif re.search(r'sign in|log.?in\b|logged.?in|\bprivate\b|\bmembers\b|registered users', low):
        found = ('Login Required', 'This video needs an account or is private.',
                 'Sites like Instagram and X often need this. In Settings you can opt in to using your browser cookies.')
    elif has('unsupported url'):
        found = ('Unsupported Link', 'SourceDrop cannot read this link.', 'Use a link that points to a single video or audio page.')
    elif re.search(r'http error 404|not available|unavailable|removed|does not exist', low):
        found = ('Video Unavailable', 'This video is not available.', 'It may be private, deleted or blocked in your region.')
    elif has('unable to extract', 'failed to parse', 'unexpected response'):
        found = ('Site Changed', 'The site changed and this version of yt-dlp cannot read it yet.',
                 'Use Settings → Update yt-dlp. If it still fails, the fix has to come from yt-dlp itself.')
    elif has('getaddrinfo', 'timed out', 'connection', 'network', 'resolve'):
        found = ('No Connection', 'SourceDrop could not reach the site.', 'Check your internet connection and try again.')
    else:
        first = text.splitlines()[0] if text else 'Something went wrong.'
        found = ('Download Failed', first[:220], 'Some sites require login or block downloads.')
    return tuple(tr(part) if part else part for part in found)


class Dialog(ctk.CTkToplevel):
    """Dark, app-styled replacement for the native message box."""
    def __init__(self, parent, title, heading, message, detail=None, hint=None, buttons=None, kind='error'):
        super().__init__(parent, fg_color=BG)
        self.title(title)
        self.resizable(False, False)
        self.transient(parent)
        icon = resource('icon.ico')
        if icon.exists():
            self.after(250, lambda: self.winfo_exists() and self.iconbitmap(str(icon)))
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
                self.close()
                if cmd:
                    cmd()
            if accent:
                self.bind('<Return>', lambda e, r=run: r())
            button(row, label, run, accent=accent, width=110 if accent else 0, height=42).pack(side='right', padx=(10, 0))
        self.bind('<Escape>', lambda e: self.close())
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.update_idletasks()
        scale = self._get_window_scaling()
        w, h = max(self.winfo_reqwidth(), int(600 * scale)), self.winfo_reqheight()
        x = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - h) // 2
        self.geometry(f'{round(w / scale)}x{round(h / scale)}+{max(x, 0)}+{max(y, 0)}')
        self.after(50, lambda: self.winfo_exists() and (self.grab_set(), self.focus_force()))

    def close(self):
        self.grab_release()
        self.destroy()


# ---------------------------------------------------------------- media logic
class PlaylistPicker(ctk.CTkToplevel):
    """Tick the items to download. A plain list box stays fast with thousands of items."""
    def __init__(self, parent, entries, chosen, done):
        super().__init__(parent, fg_color=BG)
        self.title(tr('Choose items'))
        self.transient(parent)
        self.entries, self.done = entries, done
        self.on = [chosen is None or e['sd_index'] in chosen for e in entries]
        icon = resource('icon.ico')
        if icon.exists():
            self.after(250, lambda: self.winfo_exists() and self.iconbitmap(str(icon)))
        top = ctk.CTkFrame(self, fg_color='transparent')
        top.pack(fill='x', padx=24, pady=(20, 10))
        self.count = ctk.CTkLabel(top, text='', font=(FONT, 16, 'bold'), text_color=TEXT)
        self.count.pack(side='left')
        button(top, tr('Select none'), lambda: self.set_all(False), width=110, height=34).pack(side='right')
        button(top, tr('Select all'), lambda: self.set_all(True), width=110, height=34).pack(side='right', padx=8)
        row = ctk.CTkFrame(self, fg_color='transparent')
        row.pack(side='bottom', fill='x', padx=24, pady=(12, 20))
        self.ok = button(row, tr('Use these items'), self.apply, accent=True, width=160, height=42)
        self.ok.pack(side='right')
        button(row, tr('Cancel'), self.close, width=100, height=42).pack(side='right', padx=10)
        frame = ctk.CTkFrame(self, fg_color=FIELD, corner_radius=10)
        frame.pack(fill='both', expand=True, padx=24)
        scale = self._get_window_scaling()
        self.list = tk.Listbox(frame, bg=FIELD, fg=TEXT, font=(FONT, -round(15 * scale)), bd=0, highlightthickness=0,
                               activestyle='dotbox', selectbackground=FIELD, selectforeground=TEXT, exportselection=False)
        bar = ctk.CTkScrollbar(frame, command=self.list.yview)
        bar.pack(side='right', fill='y', padx=(0, 4), pady=8)
        self.list.pack(side='left', fill='both', expand=True, padx=12, pady=10)
        self.list.configure(yscrollcommand=bar.set)
        for i in range(len(entries)):
            self.list.insert('end', '')
            self.draw(i)
        self.list.bind('<Button-1>', self.click)
        self.list.bind('<Double-Button-1>', self.click)
        self.list.bind('<space>', lambda e: self.toggle(self.list.index('active')))
        self.bind('<Return>', lambda e: self.apply())
        self.bind('<Escape>', lambda e: self.close())
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.update_count()
        x = parent.winfo_rootx() + (parent.winfo_width() - 680 * scale) // 2
        self.geometry(f'680x560+{int(max(x, 0))}+{max(parent.winfo_rooty() + 60, 0)}')
        self.minsize(480, 360)
        self.after(50, lambda: self.winfo_exists() and (self.grab_set(), self.list.focus_force()))

    def draw(self, i):
        e, color = self.entries[i], TEXT if self.on[i] else MUTED
        text = f"{'☑' if self.on[i] else '☐'}  {e['sd_index']}.  {shorten(e.get('title') or e.get('url') or '?', 70)}"
        self.list.delete(i)
        self.list.insert(i, text + (f"   {clock(e['duration'])}" if e.get('duration') else ''))
        self.list.itemconfigure(i, foreground=color, selectforeground=color)

    def update_count(self):
        n = sum(self.on)
        self.count.configure(text=tr('{n} of {total} items', n=n, total=len(self.on)))
        self.ok.configure(state='normal' if n else 'disabled', fg_color=ACCENT if n else FIELD)

    def click(self, event):
        i = self.list.nearest(event.y)
        box = self.list.bbox(i)
        if box and box[1] <= event.y <= box[1] + box[3]:
            self.toggle(i)
        self.list.focus_set()
        return 'break'

    def toggle(self, i):
        self.on[i] = not self.on[i]
        self.draw(i)
        self.list.activate(i)
        self.update_count()
        return 'break'

    def set_all(self, on):
        top = self.list.yview()[0]
        self.on = [on] * len(self.on)
        for i in range(len(self.on)):
            self.draw(i)
        self.list.yview_moveto(top)
        self.update_count()

    def apply(self):
        if any(self.on):
            self.close()
            self.done(None if all(self.on) else [e['sd_index'] for e, on in zip(self.entries, self.on) if on])

    def close(self):
        self.grab_release()
        self.destroy()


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
        return tr('Not reported'), tr('Best available (source)')
    height, width = int(best['height']), best.get('width')
    dimensions = f"{int(width)} × {height}" if width else f'{height}p'
    fps = f" • {best['fps']:g}fps" if best.get('fps') else ''
    return dimensions, tr('Best available (Source: {source})', source=f'{height}p{fps}')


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


def best_audio(info):
    audio = [f for f in info.get('formats') or [] if f.get('vcodec') in ('none', None) and f.get('acodec') not in ('none', None)]
    return max(audio, key=lambda f: f.get('abr') or f.get('tbr') or 0) if audio else None


def estimate_size(info, quality, kind='Video', bitrate=320):
    duration = info.get('duration') or 0
    def size(f):
        if not f:
            return 0
        return f.get('filesize') or f.get('filesize_approx') or ((f.get('tbr') or 0) * 125 * duration)
    if kind.startswith('Audio'):
        fixed = {'Audio · MP3': int(bitrate) * 125, 'Audio · WAV': 192000}.get(kind)
        if fixed:
            return fixed * duration or None
        return None if 'FLAC' in kind else size(best_audio(info)) or None
    video = best_video(info, None if quality.startswith(BEST) else int(quality[:-1]))
    total = size(video) + (size(best_audio(info)) if video and video.get('acodec') in ('none', None) else 0)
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
    text = (text or '').strip().replace(',', '.')
    if not text:
        return None
    if not re.fullmatch(r'(\d+:){0,2}\d+(\.\d+)?', text):
        raise ValueError(text)
    secs = 0.0
    for part in text.split(':'):
        secs = secs * 60 + float(part)
    return secs


def parse_limit(text):
    """MB/s as text -> bytes per second. Empty or 0 -> None. Raises ValueError."""
    text = (text or '').strip().replace(',', '.')
    if not text:
        return None
    if not re.fullmatch(r'\d*\.?\d+', text):
        raise ValueError(text)
    return int(float(text) * 1024 * 1024) or None


def playlist_link(url):
    """The full playlist behind a YouTube 'watch?v=…&list=…' link, or None. Endless mixes (RD…) are skipped."""
    parsed = urlparse(url)
    host, query = (parsed.hostname or '').lower(), parse_qs(parsed.query)
    if not (host == 'youtu.be' or host == 'youtube.com' or host.endswith('.youtube.com')):
        return None
    name = (query.get('list') or [''])[0]
    if not name or name.startswith(('RD', 'WL', 'LL')) or not ('v' in query or host == 'youtu.be'):
        return None
    return f'https://www.youtube.com/playlist?list={name}'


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
TEMP_PREFIX = '.sourcedrop-'


def deno_path():
    """yt-dlp needs a JavaScript runtime for YouTube; Deno is bundled with the app."""
    bundled = resource('deno.exe')
    if bundled.exists():
        return str(bundled)
    try:
        import deno
        return deno.find_deno_bin()
    except Exception:
        return shutil.which('deno')


def network_options(prefs):
    """Options shared by analyzing and downloading: login, proxy and JavaScript runtime."""
    runtimes = {'node': {}}
    path = deno_path()
    if path:
        runtimes['deno'] = {'path': path}
    opts = {'ffmpeg_location': imageio_ffmpeg.get_ffmpeg_exe(), 'socket_timeout': 30, 'retries': 5, 'js_runtimes': runtimes, 'quiet': True, 'noprogress': True}
    if prefs['cookies'] == COOKIE_FILE:
        if prefs['cookie_file']:
            try:  # handed over as text, because yt-dlp would write back to the user's file
                opts['cookiefile'] = io.StringIO(Path(prefs['cookie_file']).read_text(encoding='utf-8-sig'))
            except (OSError, UnicodeError) as exc:
                raise ValueError('could not read the cookies.txt file') from exc
    elif prefs['cookies'] in BROWSERS[1:]:
        opts['cookiesfrombrowser'] = (prefs['cookies'].lower(),)
    if str(prefs['proxy']).strip():
        opts['proxy'] = str(prefs['proxy']).strip()
    return opts


def with_cookies(prefs, action, skipped=lambda: None):
    """Run action(prefs); if the browser cookies cannot be read, go on without them."""
    try:
        return action(prefs)
    except DownloadCancelled:
        raise
    except Exception as exc:
        if prefs['cookies'] == 'Off' or not is_cookie_error(exc):
            raise
        skipped()
        return action({**prefs, 'cookies': 'Off'})


def is_playlist(info):
    return info.get('_type') in ('playlist', 'multi_video')


def read_source(url, prefs):
    with yt_dlp.YoutubeDL({**network_options(prefs), 'noplaylist': True, 'extract_flat': 'in_playlist'}) as ydl:
        info = ydl.extract_info(url, download=False)
    if not info:
        raise ValueError('No media found at this link.')
    if is_playlist(info):
        info['entries'] = [{**e, 'sd_index': n} for n, e in enumerate(info.get('entries') or [], 1) if e]
        if not info['entries']:
            raise ValueError('This playlist is empty or not available.')
    return info


def final_ext(kind):
    return {'Video · MP4': 'mp4', 'Audio · MP3': 'mp3', 'Audio · WAV': 'wav', 'Audio · FLAC': 'flac',
            'Audio · M4A': 'm4a'}.get(kind)


def download_options(kind, quality, folder, ffmpeg, prefs=None, url='', playlist=False, trim=None):
    prefs = {**DEFAULTS, **(prefs or {})}
    name = TEMPLATES.get(prefs['template'], TEMPLATES['Title [id]'])
    if playlist:
        name = '%(playlist_title,album|Playlist).80s/%(playlist_index|)02d - ' + name
    opts = {**network_options(prefs), 'noplaylist': not playlist, 'ffmpeg_location': ffmpeg,
            'outtmpl': {'default': name + '%(sd_suffix|)s.%(ext)s', 'pl_thumbnail': ''}, 'paths': {'home': str(folder)},
            'windowsfilenames': True, 'overwrites': False, 'concurrent_fragment_downloads': 4,
            'ignoreerrors': 'only_download' if playlist else False}
    if final_ext(kind):
        opts['final_ext'] = final_ext(kind)
    post = []
    video = kind.startswith('Video')
    trimmed = bool(trim and not playlist and (trim[0] or trim[1] is not None))
    if video:
        cap = '' if quality.startswith(BEST) else f'[height<={int(quality[:-1])}]'
        opts['format'] = f'bv*{cap}+ba/b{cap}/bv*+ba/b'
        opts['merge_output_format'] = 'mkv'
        if 'MP4' in kind:
            # Same resolution in H.264 + AAC wins, so most videos need no re-encoding at all.
            opts['format_sort'] = ['res', 'fps', 'vcodec:h264', 'acodec:aac']
            post.append({'key': 'SourceDropMP4'})
    else:
        opts['format'] = 'bestaudio[ext=m4a]/bestaudio/best' if 'M4A' in kind else 'bestaudio/best'
        if 'original' in kind:  # copies the sound out of its container, without converting it
            post.append({'key': 'FFmpegExtractAudio', 'preferredcodec': 'best'})
        else:
            codec = final_ext(kind)
            if prefs['normalize']:
                post.append({'key': 'SourceDropNormalize', 'codec': codec, 'bitrate': prefs['mp3_bitrate']})
            else:
                post.append({'key': 'FFmpegExtractAudio', 'preferredcodec': codec,
                             'preferredquality': str(prefs['mp3_bitrate']) if codec == 'mp3' else '0'})
    try:
        limit = parse_limit(str(prefs['limit']))
    except ValueError:
        limit = None
    if limit:
        opts['ratelimit'] = limit
    if trimmed:
        end = trim[1] if trim[1] is not None else float('inf')
        opts['download_ranges'] = yt_dlp.utils.download_range_func(None, [(trim[0] or 0, end)])
        opts['force_keyframes_at_cuts'] = True
    host = (urlparse(url).hostname or '').lower()
    # SponsorBlock times refer to the full video, so they cannot be used on a trimmed part.
    skip = prefs['sponsorblock'] and video and not trimmed and (host == 'youtu.be' or host.endswith('youtube.com'))
    if skip:
        post.insert(0, {'key': 'SponsorBlock', 'categories': SPONSOR_CATEGORIES, 'when': 'after_filter'})
    if prefs['subtitles'] and video:
        opts.update(writesubtitles=True, subtitleslangs=SUB_LANGS.get(prefs['sub_lang'], SUB_LANGS['English']))
        post.append({'key': 'FFmpegEmbedSubtitle'})
    if skip:  # must run after the subtitles and before the metadata, or the chapters no longer match
        post.append(CHAPTERS_PP)
    if prefs['embed_meta']:
        post.append({'key': 'FFmpegMetadata', 'add_chapters': not trimmed, 'add_metadata': True})
        if 'WAV' not in kind and 'original' not in kind:
            opts['writethumbnail'] = True
            post.insert(0, {'key': 'FFmpegThumbnailsConvertor', 'format': 'jpg', 'when': 'before_dl'})
            post.append({'key': 'EmbedThumbnail', 'already_have_thumbnail': False})
    opts['postprocessors'] = post
    return opts


RESERVED = {}  # file names picked by running downloads, so two at once never write to the same file
RESERVED_LOCK = threading.Lock()


class PrepareFile(PostProcessor):
    """Runs just before each download: refuses live streams, picks a free file name and reports the sizes."""
    def __init__(self, kind, unique, prepared, owner=None):
        super().__init__()
        self.kind, self.unique, self.prepared, self.owner = kind, unique, prepared, owner

    def run(self, info):
        if info.get('is_live'):
            raise PostProcessingError('This live stream has not ended yet.')
        if self.unique:
            exts = {info.get('ext'), final_ext(self.kind)} - {None}
            if 'original' in self.kind:
                exts |= {'opus', 'm4a', 'mp3', 'ogg', 'flac', 'wav'}
            n = 1
            while True:
                info['sd_suffix'] = f' ({n})' if n > 1 else ''
                stem = Path(self._downloader.prepare_filename(info)).with_suffix('')
                names = [f'{stem}.{ext}'.lower() for ext in exts]
                with RESERVED_LOCK:
                    if not any(Path(name).exists() or RESERVED.get(name, self.owner) != self.owner for name in names):
                        RESERVED.update(dict.fromkeys(names, self.owner))
                        break
                n += 1
        self.prepared(info)
        return [], info


class TrackedFFmpeg(FFmpegPostProcessor):
    """FFmpeg step that reports progress and can be cancelled."""
    def __init__(self, downloader, progress):
        super().__init__(downloader)
        self.progress = progress

    def about(self, path):
        done = subprocess.run([self.executable, '-hide_banner', '-i', str(path)], capture_output=True,
                              stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        return done.stderr.decode('utf-8', 'replace')

    def convert(self, info, ext, args):
        source = Path(info['filepath'])
        base = str(source.with_suffix(''))
        target, tmp, log = Path(f'{base}.{ext}'), Path(f'{base}.sd-tmp.{ext}'), Path(f'{base}.sd-log')
        duration = read_media(self, source)['format']['duration']
        with open(log, 'wb') as err:
            proc = yt_dlp.utils.Popen([self.executable, '-y', '-hide_banner', '-loglevel', 'error', '-nostdin',
                                       '-progress', 'pipe:1', '-i', str(source), *args, str(tmp)],
                                      stdout=subprocess.PIPE, stderr=err)
            try:
                for line in proc.stdout:
                    line = line if isinstance(line, bytes) else line.encode()
                    known = line.startswith(b'out_time_us=') and line[12:].strip().isdigit() and duration
                    self.progress(min(100, int(line[12:]) / 1e4 / duration) if known else None)
                code = proc.wait()
            except BaseException:
                subprocess.Popen.kill(proc)
                proc.wait()
                raise
        message = log.read_text(encoding='utf-8', errors='replace').strip()
        log.unlink(missing_ok=True)
        if code:
            tmp.unlink(missing_ok=True)
            raise PostProcessingError('Conversion failed: ' + (message.splitlines()[-1] if message else f'FFmpeg code {code}'))
        source.unlink()
        tmp.replace(target)
        info['filepath'], info['ext'] = str(target), ext
        return [], info


class MakeMP4(TrackedFFmpeg):
    """H.264 + AAC in MP4. Streams that already fit are copied instead of re-encoded."""
    def run(self, info):
        about = self.about(info['filepath'])
        video = re.search(r'Stream #.*Video: (\w+).*', about)
        audio = re.search(r'Stream #.*Audio: (\w+)', about)
        copy_video = bool(video and video[1] == 'h264' and re.search(r'yuvj?420p\b', video[0]))
        copy_audio = not audio or audio[1] in ('aac', 'mp3')
        if copy_video and copy_audio and info['ext'] == 'mp4':
            return [], info
        args = ['-map', '0:v:0?', '-map', '0:a?', '-sn', '-dn', '-map_metadata', '0']
        if copy_video:
            args += ['-c:v', 'copy']
        else:
            args += ['-c:v', 'libx264', '-crf', '18', '-preset', 'fast', '-pix_fmt', 'yuv420p',
                     '-vf', 'crop=trunc(iw/2)*2:trunc(ih/2)*2']
        args += ['-c:a', 'copy'] if copy_audio else ['-c:a', 'aac', '-b:a', '192k']
        return self.convert(info, 'mp4', [*args, '-movflags', '+faststart'])


class NormalizeAudio(TrackedFFmpeg):
    """Audio conversion with loudness normalization, also when the source already has the right format."""
    def __init__(self, downloader, progress, codec, bitrate):
        super().__init__(downloader, progress)
        self.codec, self.bitrate = codec, bitrate

    def run(self, info):
        encoder = {'mp3': ['-c:a', 'libmp3lame', '-b:a', f'{self.bitrate}k'], 'm4a': ['-c:a', 'aac', '-b:a', '256k'],
                   'wav': ['-c:a', 'pcm_s16le'], 'flac': ['-c:a', 'flac']}[self.codec]
        # loudnorm works at 192 kHz internally; go back to a normal sample rate.
        return self.convert(info, self.codec, ['-vn', '-af', 'loudnorm=I=-16:TP=-1.5:LRA=11', '-ar', '48000', *encoder])


def temp_folder(job):
    key = json.dumps([job['url'], job['kind'], job['quality'], job.get('start'), job.get('end'), job.get('items')])
    return Path(job['folder']) / (TEMP_PREFIX + hashlib.sha1(key.encode()).hexdigest()[:12])


def clean_old_temp(folder, days=3):
    """Unfinished downloads are kept for resuming, but not forever."""
    for old in Path(folder).glob(TEMP_PREFIX + '*'):
        try:
            if old.is_dir() and time.time() - old.stat().st_mtime > days * 86400:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass


def run_download(job, prefs, ffmpeg, report, check):
    """download_job(), and afterwards the file names it had reserved are free again."""
    try:
        return download_job(job, prefs, ffmpeg, report, check)
    finally:
        with RESERVED_LOCK:
            for name in [n for n, owner in RESERVED.items() if owner == id(job)]:
                del RESERVED[name]


def download_job(job, prefs, ffmpeg, report, check):
    """Download one job. report(event, value) sends progress; check() blocks while paused and raises when cancelled.
    Returns dict(title, path, saved, missing)."""
    prefs = {**DEFAULTS, **prefs}
    folder = Path(job['folder'])
    folder.mkdir(parents=True, exist_ok=True)
    clean_old_temp(folder)
    skipped = lambda: report('cookies_skipped', None)
    if job.get('playlist') is None:  # added without analyzing first
        info = with_cookies(prefs, lambda p: read_source(job['url'], p), skipped)
        job['playlist'], job['title'] = is_playlist(info), info.get('title') or job['title']
        report('job', job)
    check()
    trim = (job.get('start'), job.get('end'))
    sizes = {'total': 0, 'done': 0}
    where = {'label': ''}

    def prepared(info):
        parts = info.get('requested_formats') or [info]
        known = [f.get('filesize') or f.get('filesize_approx') or 0 for f in parts]
        sizes.update(total=sum(known) if all(known) else 0, done=0)
        if job['playlist'] and info.get('playlist_index'):
            where['label'] = f" ({info.get('playlist_autonumber') or info['playlist_index']}/{info.get('n_entries') or '?'})"
        partial = any(t is not None for t in trim) and not job['playlist']
        report('stage', ('part' if partial else 'start', where['label'], job))
        check()

    def hook(d):
        check()
        if d['status'] == 'downloading':
            got = d.get('downloaded_bytes') or 0
            total = d.get('total_bytes') or d.get('total_bytes_estimate') or 0
            if sizes['total']:
                got, total = got + sizes['done'], max(sizes['total'], total + sizes['done'])
            speed = d.get('speed')
            eta = (total - got) / speed if speed and total > got else None
            report('progress', (min(100, got * 100 / total) if total else 0, speed, eta, where['label'], job))
        elif d['status'] == 'finished':
            sizes['done'] += d.get('total_bytes') or d.get('downloaded_bytes') or 0
            report('stage', ('process', where['label'], job))

    def converting(pct):
        check()
        if pct is not None:
            report('converting', (pct, where['label'], job))

    temp = temp_folder(job)

    def action(p):
        opts = download_options(job['kind'], job['quality'], str(folder), ffmpeg, p, job['url'], job['playlist'], trim)
        opts['paths']['temp'] = str(temp)
        if job['playlist'] and job.get('items'):
            opts['playlist_items'] = ','.join(map(str, job['items']))
        opts['progress_hooks'] = [hook]
        opts['postprocessor_hooks'] = [lambda d: check()]
        steps = opts.pop('postprocessors')
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.add_post_processor(PrepareFile(job['kind'], not job['playlist'], prepared, id(job)), when='video')
            for step in steps:
                step = dict(step)
                key, when = step.pop('key'), step.pop('when', 'post_process')
                if key == 'SourceDropMP4':
                    pp = MakeMP4(ydl, converting)
                elif key == 'SourceDropNormalize':
                    pp = NormalizeAudio(ydl, converting, **step)
                else:
                    pp = get_postprocessor(key)(ydl, **step)
                ydl.add_post_processor(pp, when=when)
            return ydl.extract_info(job['url'], download=True) or {}

    temp.mkdir(exist_ok=True)
    try:
        ctypes.windll.kernel32.SetFileAttributesW(str(temp), 2)  # hidden
    except Exception:
        pass
    problem = result = None
    try:
        result = with_cookies(prefs, action, skipped)
    except Exception as exc:
        problem = exc.with_traceback(None)  # the traceback would keep files open, and Windows cannot delete those
        problem.__context__ = problem.__cause__ = None
    try:
        check()
    except DownloadCancelled:  # FFmpeg reports an ordinary error when Cancel stops it
        problem = DownloadCancelled()
    if problem and not isinstance(problem, DownloadCancelled):
        try:
            temp.rmdir()  # keep partial data for a retry, but no empty folder
        except OSError:
            pass
        raise problem
    for _ in range(20):
        shutil.rmtree(temp, ignore_errors=True)
        if not temp.exists():
            break
        time.sleep(0.1)
    if problem:
        raise problem
    entries = list(result.get('entries') or []) if job['playlist'] else [result]
    paths = [e['requested_downloads'][0]['filepath'] for e in entries if e and e.get('requested_downloads')]
    if not paths:
        raise ValueError('None of the items could be downloaded.' if job['playlist'] else 'No media found at this link.')
    return dict(title=result.get('title') or job['title'], path=str(Path(paths[0]).parent) if job['playlist'] else paths[0],
                saved=len(paths), missing=len(entries) - len(paths))


def pypi_json(name):
    req = urllib.request.Request(f'https://pypi.org/pypi/{name}/json', headers={'User-Agent': 'SourceDrop'})
    with urllib.request.urlopen(req, timeout=20) as res:
        return json.loads(res.read())


def save_wheel(data):
    """Download the wheel described by PyPI into YTDLP_DIR after checking its sha256."""
    wheel = next(f for f in data['urls'] if f['packagetype'] == 'bdist_wheel' and f['filename'].endswith('py3-none-any.whl'))
    target = YTDLP_DIR / Path(wheel['filename']).name
    if target.exists():
        return
    req = urllib.request.Request(wheel['url'], headers={'User-Agent': 'SourceDrop'})
    with urllib.request.urlopen(req, timeout=90) as res:
        blob = res.read()
    if hashlib.sha256(blob).hexdigest() != wheel['digests']['sha256']:
        raise ValueError('The downloaded yt-dlp update failed its integrity check.')
    YTDLP_DIR.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix('.part')
    tmp.write_bytes(blob)
    tmp.replace(target)


def update_ytdlp():
    """Download the newest yt-dlp from PyPI, with the matching YouTube scripts. Returns (status, version)."""
    data = pypi_json('yt-dlp')
    latest = data['info']['version']
    if numbers(latest) <= numbers(yt_dlp.version.__version__):
        return 'current', latest
    for need in data['info'].get('requires_dist') or []:
        match = re.match(r'yt-dlp-ejs==([\d.]+)', need)
        if match:
            save_wheel(pypi_json(f'yt-dlp-ejs/{match[1]}'))
            break
    save_wheel(data)  # last, so a half-finished update is never picked up
    return 'updated', latest


def version_tuple(text):
    return numbers(text.split('-')[0])[:4]


def fetch_latest_release():
    req = urllib.request.Request(f'https://api.github.com/repos/{GITHUB_REPO}/releases/latest',
                                 headers={'User-Agent': 'SourceDrop', 'Accept': 'application/vnd.github+json'})
    try:
        data = json.loads(urllib.request.urlopen(req, timeout=15).read())
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    files = {a['name']: a['browser_download_url'] for a in data.get('assets') or []}
    name = next((n for n in files if n.endswith('-win64.zip') and n + '.sha256' in files), None)
    return data['tag_name'], data.get('html_url') or RELEASES_URL, files.get(name), files.get(f'{name}.sha256')


# ---------------------------------------------------------------- updating SourceDrop itself
def packaged():
    return bool(getattr(sys, 'frozen', False))


def start_exe(path, *args):
    """Start a SourceDrop.exe as a fresh program, not as a child that shares our unpacked files."""
    return subprocess.Popen([str(path), *args], env={**os.environ, 'PYINSTALLER_RESET_ENVIRONMENT': '1'})


def download_app_update(release, progress):
    """Fetch the new SourceDrop.exe next to the current one, check it and try it out. Returns its path."""
    tag, _, link, checksum = release
    current = Path(sys.executable)
    new, archive = current.with_suffix('.new.exe'), current.with_suffix('.update.zip')

    def get(url):
        return urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'SourceDrop'}), timeout=60)
    try:
        with get(checksum) as res:
            expected = res.read(1000).decode('ascii', 'replace').split()[0].lower()
        digest = hashlib.sha256()
        with get(link) as res, open(archive, 'wb') as out:
            total = int(res.headers.get('Content-Length') or 0)
            while chunk := res.read(1 << 20):
                out.write(chunk)
                digest.update(chunk)
                progress(out.tell() * 100 / total if total else 0)
        if digest.hexdigest() != expected:
            raise ValueError('The downloaded update failed its integrity check.')
        with zipfile.ZipFile(archive) as z, z.open('SourceDrop.exe') as src, open(new, 'wb') as out:
            shutil.copyfileobj(src, out, 1 << 20)
        with tempfile.TemporaryDirectory() as folder:
            report = Path(folder) / 'report.json'
            start_exe(new, '--self-test', str(report)).wait(180)
            found = json.loads(report.read_text(encoding='utf-8'))
        if not found['ok'] or version_tuple(found['version']) != version_tuple(tag):
            raise ValueError('The downloaded update does not start on this PC.')
        return str(new)
    except BaseException:
        new.unlink(missing_ok=True)
        raise
    finally:
        archive.unlink(missing_ok=True)


def replace_exe(new, exe):
    """Put new in the place of exe. Windows allows renaming a running program, but not overwriting it."""
    exe = Path(exe)
    old = exe.with_suffix('.old.exe')
    old.unlink(missing_ok=True)
    if exe.exists():
        os.replace(exe, old)
    try:
        os.replace(new, exe)
    except OSError:
        if old.exists():
            os.replace(old, exe)
        raise
    return old


def remove_later(path, seconds=60):
    """Delete a file that may still be in use for a moment."""
    def run():
        end = time.time() + seconds
        while Path(path).exists() and time.time() < end:
            try:
                Path(path).unlink()
            except OSError:
                time.sleep(1)
    threading.Thread(target=run, daemon=True).start()


# ---------------------------------------------------------------- installing (for this Windows user only, no admin rights)
UNINSTALL_KEY = r'Software\Microsoft\Windows\CurrentVersion\Uninstall\SourceDrop'
PROTOCOL_KEY = r'Software\Classes\sourcedrop'


def install_path():
    return Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData/Local')) / 'Programs' / 'SourceDrop' / 'SourceDrop.exe'


def shortcut_path():
    return Path(os.environ.get('APPDATA', Path.home())) / 'Microsoft/Windows/Start Menu/Programs/SourceDrop.lnk'


def set_key(path, **values):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
        for name, value in values.items():
            kind = winreg.REG_DWORD if isinstance(value, int) else winreg.REG_SZ
            winreg.SetValueEx(key, '' if name == 'default' else name, 0, kind, value)


def delete_key(path):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            children = [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
        for child in children:
            delete_key(path + '\\' + child)
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
    except FileNotFoundError:
        pass


def register_links():
    """Lets the browser button open SourceDrop through sourcedrop: links."""
    exe = install_path() if install_path().exists() else Path(sys.executable)
    script = '' if packaged() or exe == install_path() else f'"{Path(__file__).resolve()}" '
    set_key(PROTOCOL_KEY, **{'default': 'URL:SourceDrop', 'URL Protocol': ''})
    set_key(PROTOCOL_KEY + r'\shell\open\command', default=f'"{exe}" {script}"%1"')


def register_app():
    exe = install_path()
    set_key(UNINSTALL_KEY, DisplayName='SourceDrop', DisplayVersion=APP_VERSION, Publisher='Wouter Mol', DisplayIcon=str(exe),
            InstallLocation=str(exe.parent), UninstallString=f'"{exe}" --uninstall', URLInfoAbout=RELEASES_URL,
            EstimatedSize=exe.stat().st_size // 1024, NoModify=1, NoRepair=1)


def install_app():
    """Copy this program to its own folder, with a Start menu shortcut and an entry in Windows' list of apps."""
    exe = install_path()
    exe.parent.mkdir(parents=True, exist_ok=True)
    new = exe.with_suffix('.new.exe')
    shutil.copyfile(sys.executable, new)
    remove_later(replace_exe(new, exe))
    for name in ('LICENSE.txt', 'THIRD_PARTY_NOTICES.txt'):
        if resource(name).exists():
            shutil.copyfile(resource(name), exe.parent / name)
    link = shortcut_path()
    link.parent.mkdir(parents=True, exist_ok=True)
    script = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:SD_LINK);$s.TargetPath=$env:SD_EXE;"
              "$s.WorkingDirectory=$env:SD_DIR;$s.Save()")
    subprocess.run(['powershell', '-NoProfile', '-Command', script], check=True, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL,
                   capture_output=True, env={**os.environ, 'SD_LINK': str(link), 'SD_EXE': str(exe), 'SD_DIR': str(exe.parent)})
    register_app()
    register_links()
    return str(exe)


def uninstall_app():
    """Remove everything install_app() made. Downloads and settings stay."""
    shortcut_path().unlink(missing_ok=True)
    delete_key(UNINSTALL_KEY)
    delete_key(PROTOCOL_KEY)
    exe = install_path()
    for name in ('LICENSE.txt', 'THIRD_PARTY_NOTICES.txt', 'SourceDrop.old.exe', 'SourceDrop.new.exe'):
        try:
            (exe.parent / name).unlink(missing_ok=True)
        except OSError:
            pass
    # A running program cannot delete itself, so PowerShell does it once this one has closed.
    script = ("for($i=0;$i -lt 120 -and (Test-Path -LiteralPath $env:SD_EXE);$i++){"
              "Remove-Item -LiteralPath $env:SD_EXE -Force -ErrorAction SilentlyContinue;Start-Sleep -Milliseconds 500};"
              "if(-not (Get-ChildItem -LiteralPath $env:SD_DIR -Force)){Remove-Item -LiteralPath $env:SD_DIR}")
    subprocess.Popen(['powershell', '-NoProfile', '-Command', script], creationflags=NO_WINDOW, stdin=subprocess.DEVNULL,
                     cwd=os.environ.get('SystemRoot'), env={**os.environ, 'SD_EXE': str(exe), 'SD_DIR': str(exe.parent)})


def message_box(text, question=False):
    return ctypes.windll.user32.MessageBoxW(None, text, 'SourceDrop', 0x40 | 0x10000 | (1 if question else 0)) == 1


def link_from_args(args):
    """The web address in a sourcedrop: link from the browser. Any website can send one, so nothing else is accepted."""
    if not args or not args[0].lower().startswith('sourcedrop:'):
        return None
    urls = extract_urls(unquote(args[0][len('sourcedrop:'):])[:4000])
    return urls[0] if urls else None


def browser_page():
    """A local page with the button to drag to the bookmarks bar."""
    target = data_dir() / 'browser-button.html'
    target.write_text(f"""<!doctype html>
<html lang="{'nl' if CURRENT_LANG == 'Nederlands' else 'en'}"><meta charset="utf-8"><title>SourceDrop</title>
<style>body{{background:{BG};color:{TEXT};font:18px/1.6 "Segoe UI",sans-serif;max-width:620px;margin:12vh auto;padding:0 24px}}
a{{display:inline-block;background:{ACCENT};color:#06241a;font-weight:600;padding:12px 24px;border-radius:10px;text-decoration:none;cursor:grab}}</style>
<h1>{tr('Add the browser button')}</h1>
<p>{tr('Drag this button to your bookmarks bar (Ctrl+Shift+B shows the bar):')}</p>
<p><a href="javascript:location.href='sourcedrop:'+encodeURIComponent(location.href)" onclick="return false">SourceDrop</a></p>
<p>{tr('On a page with a video or song, click it. SourceDrop opens with the link filled in. The first time, your browser asks for permission.')}</p>
</html>""", encoding='utf-8')
    return target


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
    src = None
    if data:
        try:
            src = Image.open(BytesIO(data)).convert('RGB')
        except Exception:  # odd or damaged thumbnail: fall back to the plain tile
            pass
    if src:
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
        value = json.loads((data_dir() / name).read_text(encoding='utf-8-sig'))
        return value if isinstance(value, type(default)) else default
    except Exception:
        return default


def save_json(name, value):
    try:
        target = data_dir() / name
        tmp = target.with_suffix('.tmp')
        tmp.write_text(json.dumps(value, indent=1), encoding='utf-8')
        tmp.replace(target)  # atomic, so a crash never leaves half a file
    except OSError:
        pass


def windows_is_dutch():
    try:
        return ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3ff == 0x13
    except Exception:
        return False


def load_settings():
    saved = load_json('settings.json', {})
    out = {k: saved[k] if isinstance(saved.get(k), type(v)) else v for k, v in DEFAULTS.items()}
    folder = saved.get('folder')
    out['folder'] = folder if isinstance(folder, str) and folder else str(Path.home() / 'Downloads')
    for key, allowed in (('template', TEMPLATES), ('mp3_bitrate', BITRATES), ('cookies', BROWSERS), ('sub_lang', SUB_LANGS), ('parallel', PARALLEL)):
        if out[key] not in allowed:
            out[key] = DEFAULTS[key]
    if out['language'] not in LANGUAGES:
        out['language'] = 'Nederlands' if windows_is_dutch() else 'English'
    return out


def load_items(name, needed):
    """A saved list (library or queue) without damaged entries."""
    return [i for i in load_json(name, []) if isinstance(i, dict) and all(isinstance(i.get(k), str) for k in needed)]


def log_error(*exc):
    """The packaged app has no console, so unexpected errors go to error.log."""
    try:
        path = data_dir() / 'error.log'
        old = path.read_text(encoding='utf-8')[-20000:] if path.exists() else ''
        entry = ''.join(traceback.format_exception(*exc))
        path.write_text(f"{old}\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] v{APP_VERSION}\n{entry}", encoding='utf-8')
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
            try:
                self.TkdndVersion = TkinterDnD._require(self)
            except Exception:  # only drag and drop is lost, the app itself still works
                self.TkdndVersion = None
else:
    AppWindow = ctk.CTk


# ---------------------------------------------------------------- app
class App:
    def __init__(self, root):
        self.root = root
        root.title(WINDOW_TITLE)
        global CURRENT_LANG
        self.settings = load_settings()
        CURRENT_LANG = self.settings['language']
        scale = root._get_window_scaling()
        w, h = self.settings['width'] or 1120, self.settings['height'] or 900
        most_w, most_h = int(root.winfo_screenwidth() / scale), int(root.winfo_screenheight() / scale) - 40
        root.geometry(f'{max(1060, min(w, most_w))}x{max(680, min(h, most_h))}')
        root.minsize(1060, 680)
        root.configure(fg_color=BG)
        if self.settings['maximized']:
            root.after(50, lambda: root.state('zoomed'))
        icon = resource('icon.ico')
        if icon.exists():
            root.after(300, lambda: root.iconbitmap(str(icon)))
        self.library = load_items('library.json', ('title', 'folder'))
        kinds = {*VIDEO_FORMATS.values(), *AUDIO_FORMATS.values()}
        self.jobs = [{**j, 'state': 'waiting'} for j in load_items('queue.json', ('url', 'kind', 'quality', 'folder', 'title')) if j['kind'] in kinds]
        self.events = queue.Queue()
        self.analyzing = self.downloading = self.queue_active = False
        self.checking = self.updating_ytdlp = self.update_silent = self.updating_app = self.relaunch = False
        self.search_timer = self.ready_update = self.new_release = self.items = self.wanted = None
        self.running, self.direct, self.counts = {}, [], [0, 0]  # running: id(job) -> (job, thread)
        self.info = self.inspected_url = self.thumb_ref = None
        self.library_shown = LIBRARY_PAGE
        self.controls = []
        self.url = tk.StringVar()
        self.folder = tk.StringVar(value=self.settings['folder'])
        self.mode = 'Video'
        self.format_label = tk.StringVar()
        self.quality = tk.StringVar(value=tr('Best available (source)'))
        self.open_after = tk.BooleanVar(value=self.settings['open_after'])
        self.pref_vars = {k: tk.BooleanVar(value=self.settings[k]) for k in ('watch_clipboard', 'embed_meta', 'subtitles', 'sponsorblock', 'auto_update', 'normalize', 'notify')}
        self.str_vars = {k: tk.StringVar(value=self.settings[k]) for k in ('proxy', 'limit')}
        # drop-downs show translated text and store the English value
        self.shown = {k: tk.StringVar(value=tr(self.settings[k])) for k in CHOICES}
        self.trim_start, self.trim_end = tk.StringVar(), tk.StringVar()
        self.search = tk.StringVar()
        self.cancel, self.paused = threading.Event(), threading.Event()
        self.queue_widgets = {}
        self.current_page = 'Downloader'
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
        self.set_kind(self.settings['last_format'])
        self.jobs_changed()
        self.update_buttons()
        self.url.trace_add('write', self.source_changed)
        self.search.trace_add('write', self.search_changed)
        root.protocol('WM_DELETE_WINDOW', self.on_close)
        if getattr(root, 'TkdndVersion', None):
            try:
                root.drop_target_register(DND_TEXT)
                root.dnd_bind('<<Drop>>', lambda e: self.handle_text(e.data))
            except Exception:
                pass
        self.folder.trace_add('write', lambda *_: self.refresh_storage())
        self.refresh_storage()
        root.after(100, self.poll)
        root.after(1000, self.watch_clipboard)
        root.after(300, self.check_inbox)
        root.after(4000, self.auto_update)
        self.entry.after(200, self.entry.focus_set)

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
        self.storage_label = ctk.CTkLabel(bottom, text='', font=(FONT, 13), text_color=MUTED, anchor='w')
        self.storage_label.pack(fill='x', padx=24, pady=(18, 8))
        self.storage_bar = ctk.CTkProgressBar(bottom, height=7, corner_radius=4, fg_color=FIELD, progress_color=ACCENT)
        self.storage_bar.pack(fill='x', padx=24)
        ver = ctk.CTkFrame(bottom, fg_color='transparent', border_color=BORDER, border_width=1, corner_radius=8)
        ver.pack(anchor='w', padx=24, pady=(16, 22))
        self.version_label = ctk.CTkLabel(ver, text=f'v{APP_VERSION}  •  yt-dlp {yt_dlp.version.__version__}', font=(FONT, 12),
                                          text_color=MUTED)
        self.version_label.pack(padx=12, pady=5)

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
        self.add_controls(bar, 46)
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
                     None)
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
                                  font=(FONT, 14), text_color=TEXT)
        self.entry.bind('<Return>', self.inspect)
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
        line = ctk.CTkFrame(meta, fg_color='transparent')
        line.pack(anchor='w', pady=(0, 8))
        self.sub_label = ctk.CTkLabel(line, text=tr('Resolution, frame rate and source details will appear here.'),
                                      font=(FONT, 13), text_color=MUTED, anchor='w')
        self.sub_label.pack(side='left')
        chips1 = ctk.CTkFrame(meta, fg_color='transparent')
        chips1.pack(anchor='w')
        self.chips = {}
        for name in ('Resolution', 'Format', 'Est. Size'):
            self.chips[name] = Chip(chips1, name)
            self.chips[name].pack(side='left', padx=(0, 8))
        self.playlist_button = button(line, tr('Load whole playlist'), self.load_playlist, height=28)
        self.items_button = button(line, tr('Choose items'), self.choose_items, height=28)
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
        self.quality_box = self.combo(left, self.quality, self.format_changed)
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

    def add_controls(self, bar, height):
        self.controls.append((button(bar, tr('Cancel'), self.cancel_download, width=100, height=height),
                              button(bar, tr('Pause'), self.toggle_pause, width=100, height=height), height))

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
        self.add_controls(bar, 44)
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
                          ('subtitles', 'Download and embed subtitles (video, when available)'),
                          ('sponsorblock', 'Skip sponsor and self-promo segments on YouTube (SponsorBlock)'),
                          ('watch_clipboard', 'Auto-fill the link box when I copy a link'),
                          ('notify', 'Show a notification when downloads finish')):
            ctk.CTkCheckBox(opts, text=tr(text), variable=self.pref_vars[key], font=(FONT, 14), text_color=TEXT,
                            fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER, checkmark_color='#06241a',
                            command=self.save_settings).pack(anchor='w', padx=22, pady=5)
        caption(opts, tr('SUBTITLE LANGUAGE')).pack(anchor='w', padx=22, pady=(12, 4))
        self.setting_box(opts, 'sub_lang', 260).pack(anchor='w', padx=22)
        caption(opts, tr('FILE NAME')).pack(anchor='w', padx=22, pady=(12, 4))
        self.setting_box(opts, 'template', 260).pack(anchor='w', padx=22, pady=(0, 18))
        net = card(page)
        net.pack(fill='x', padx=36, pady=(14, 0))
        caption(net, tr('AUDIO & NETWORK')).pack(anchor='w', padx=22, pady=(18, 4))
        row1 = ctk.CTkFrame(net, fg_color='transparent')
        row1.pack(anchor='w', padx=22, fill='x')
        for label, key in ((tr('MP3 BITRATE (KBPS)'), 'mp3_bitrate'), (tr('DOWNLOADS AT ONCE'), 'parallel'),
                           (tr('LANGUAGE (RESTART TO APPLY)'), 'language')):
            col = ctk.CTkFrame(row1, fg_color='transparent')
            col.pack(side='left', padx=(0, 24))
            caption(col, label).pack(anchor='w', pady=(4, 2))
            self.setting_box(col, key).pack(anchor='w')
        ctk.CTkCheckBox(net, text=tr('Normalize loudness (audio conversions)'), variable=self.pref_vars['normalize'], font=(FONT, 14),
                        text_color=TEXT, fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER,
                        checkmark_color='#06241a', command=self.save_settings).pack(anchor='w', padx=22, pady=(12, 4))
        caption(net, tr('COOKIES FROM BROWSER (OPT-IN)')).pack(anchor='w', padx=22, pady=(10, 2))
        self.setting_box(net, 'cookies', command=self.choose_cookies).pack(anchor='w', padx=22)
        ctk.CTkLabel(net, text=tr('Lets SourceDrop use your browser login for sites that need one. Cookies are only read locally. Firefox or a cookies.txt file works best; Chrome, Edge and Brave often block it.'),
                     font=(FONT, 12), text_color=MUTED, anchor='w', justify='left', wraplength=560).pack(anchor='w', padx=22, pady=(4, 0))
        row2 = ctk.CTkFrame(net, fg_color='transparent')
        row2.pack(anchor='w', padx=22, pady=(10, 18))
        for label, key, hold in ((tr('PROXY'), 'proxy', 'http://host:port'), (tr('SPEED LIMIT (MB/S)'), 'limit', tr('0 = unlimited'))):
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
        self.update_label = ctk.CTkLabel(upd, text=tr('You are running v{version}. If a site stops working, a newer release usually fixes it.', version=APP_VERSION),
                                         font=(FONT, 13), text_color=MUTED, anchor='w', justify='left', wraplength=560)
        self.update_label.pack(anchor='w', padx=22)
        urow = ctk.CTkFrame(upd, fg_color='transparent')
        urow.pack(anchor='w', padx=22, pady=(12, 12))
        self.update_button = button(urow, tr('Check for updates'), self.check_updates, accent=True, width=170, height=40)
        self.update_button.pack(side='left')
        button(urow, tr('Open releases page'), lambda: webbrowser.open(RELEASES_URL), width=170, height=40).pack(side='left', padx=10)
        self.ytdlp_button = button(urow, tr('Update yt-dlp'), lambda: self.update_ytdlp_now(), width=140, height=40)
        self.ytdlp_button.pack(side='left')
        ctk.CTkCheckBox(upd, text=tr('Check for updates on start; yt-dlp updates itself (keeps sites working)'), variable=self.pref_vars['auto_update'],
                        font=(FONT, 14), text_color=TEXT, fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER,
                        checkmark_color='#06241a', command=self.save_settings).pack(anchor='w', padx=22, pady=(0, 18))
        here = card(page)
        here.pack(fill='x', padx=36, pady=(14, 0))
        caption(here, tr('START MENU & BROWSER')).pack(anchor='w', padx=22, pady=(18, 6))
        ctk.CTkLabel(here, text=tr('Install SourceDrop in your Start menu, and add a button to your browser that sends the page you are on to SourceDrop.'),
                     font=(FONT, 13), text_color=MUTED, anchor='w', justify='left', wraplength=560).pack(anchor='w', padx=22)
        hrow = ctk.CTkFrame(here, fg_color='transparent')
        hrow.pack(anchor='w', padx=22, pady=(12, 18))
        if packaged():
            installed = Path(sys.executable) == install_path()
            self.install_button = button(hrow, tr('Installed') if installed else tr('Install on this PC'), self.install, width=170, height=40)
            self.install_button.configure(state='disabled' if installed else 'normal')
            self.install_button.pack(side='left', padx=(0, 10))
        button(hrow, tr('Add browser button'), self.browser_button, width=170, height=40).pack(side='left')
        about = card(page)
        about.pack(fill='x', padx=36, pady=14)
        caption(about, tr('ABOUT')).pack(anchor='w', padx=22, pady=(18, 6))
        ctk.CTkLabel(about, text=f'SourceDrop {APP_VERSION}  •  yt-dlp {yt_dlp.version.__version__}\n© 2026 SourceDrop, made by Wouter Mol.\n'
                                 + tr('PolyForm Noncommercial 1.0.0: free for non-commercial use; see LICENSE.txt.') + '\n'
                                 + tr('All downloading and conversion runs on your PC. Only download content you own or are permitted to download.'),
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
        if self.downloading:
            Dialog(self.root, tr('Download in progress'), tr('Download in progress'), tr('Closing SourceDrop stops the current downloads.'),
                   hint=tr('Links in the queue are kept for next time.'), kind='info',
                   buttons=[(tr('Close anyway'), self.quit, False), (tr('Keep downloading'), lambda: setattr(self, 'relaunch', False), True)])
        else:
            self.quit()

    def quit(self):
        self.cancel.set()
        stop_ffmpeg()
        end = time.time() + 3
        for _, worker in self.running.values():
            worker.join(max(0, end - time.time()))  # lets it remove its temporary files
        state = self.root.state()
        self.settings['maximized'] = state == 'zoomed'
        if state == 'normal':
            scale = self.root._get_window_scaling()
            self.settings.update(width=round(self.root.winfo_width() / scale), height=round(self.root.winfo_height() / scale))
        self.save_settings()
        self.root.destroy()

    def setting_box(self, parent, key, width=190, command=None):
        box = self.combo(parent, self.shown[key], command or (lambda *_: self.save_settings()))
        box.configure(values=[tr(v) for v in CHOICES[key]], width=width)
        return box

    def save_settings(self):
        try:
            parse_limit(self.str_vars['limit'].get())
        except ValueError:
            self.str_vars['limit'].set('')
        self.settings.update(folder=self.folder.get(), open_after=self.open_after.get(), last_mode=self.mode, last_format=self.kind(),
                             **{k: v.get() for k, v in self.pref_vars.items()}, **{k: v.get().strip() for k, v in self.str_vars.items()},
                             **{k: next(c for c in CHOICES[k] if tr(c) == v.get()) for k, v in self.shown.items()})
        save_json('settings.json', self.settings)

    def set_kind(self, kind):
        """Select a stored format such as 'Audio · MP3'; unknown values give the first video format."""
        for mode, formats in (('Video', VIDEO_FORMATS), ('Audio Only', AUDIO_FORMATS)):
            for label, value in formats.items():
                if kind in (value, label):
                    self.set_mode(mode)
                    self.format_label.set(tr(label))
                    self.format_changed()
                    return
        self.set_mode('Video')

    def set_mode(self, mode):
        self.mode = mode
        for name, b in self.seg_buttons.items():
            on = name == mode
            b.configure(fg_color=ACCENT if on else 'transparent', hover_color=ACCENT_HOVER if on else '#1f3045', text_color='#06241a' if on else MUTED)
        labels = [tr(f) for f in (VIDEO_FORMATS if mode == 'Video' else AUDIO_FORMATS)]
        self.format_box.configure(values=labels)
        self.format_label.set(labels[0])
        self.format_changed()

    def kind(self):
        return {tr(k): v for k, v in {**VIDEO_FORMATS, **AUDIO_FORMATS}.items()}[self.format_label.get()]

    def format_changed(self, *_):
        kind = self.kind()
        audio = kind.startswith('Audio')
        self.quality_box.configure(state='disabled' if audio else 'readonly')
        if audio:
            hint = tr('Audio uses the best available source audio. WAV / FLAC do not restore lost quality.')
        elif 'MP4' in kind:
            hint = tr('Plays on any device. H.264 sources are copied without quality loss; other codecs (often 1440p and 4K) are converted, which takes longer.')
        else:
            hint = tr('Keeps the original codecs without re-encoding. Trimmed parts are re-encoded for an exact cut.')
        self.hint.configure(text=hint)
        if not self.downloading:
            lossless = 'source' in kind or 'original' in kind
            self.footer_info.set(tr('Ready  •  Original quality') if lossless else tr('Ready  •  Converts when needed'))
        if self.info and not is_playlist(self.info):
            size = estimate_size(self.info, self.quality_choice(), kind, self.settings['mp3_bitrate'])
            self.chips['Est. Size'].set(human_size(size))

    def source_changed(self, *_):
        self.inspected_url = None
        self.info = None
        self.verified.pack_forget()
        self.playlist_button.pack_forget()
        self.items_button.pack_forget()
        self.items = None
        self.quality.set(tr('Best available (source)'))
        self.quality_box.configure(values=[self.quality.get()])
        self.title_label.configure(text=tr('Analyze a link to see its quality'))
        self.sub_label.configure(text=tr('Source details need to be checked for this link.'))
        for chip in self.chips.values():
            chip.set('—')
        self.set_thumbnail(None, '')

    def set_thumbnail(self, data, duration):
        self.thumb_ref = ctk.CTkImage(thumbnail_image(data, duration), size=(168, 95))
        self.thumb.configure(image=self.thumb_ref)

    def refresh_storage(self):
        try:
            path = Path(self.folder.get()).absolute()
            while not path.exists() and path != path.parent:
                path = path.parent
            usage = shutil.disk_usage(path)
            self.storage_label.configure(text=tr('Storage: {size} GB free', size=f'{usage.free / 1024 ** 3:.1f}'))
            self.storage_bar.set(usage.used / usage.total)
        except (OSError, ValueError):
            self.storage_label.configure(text='')

    def paste_url(self):
        try:
            self.handle_text(self.root.clipboard_get())
        except tk.TclError:
            pass

    def handle_text(self, text):
        urls = extract_urls(text)
        if len(urls) > 1:
            self.queue_urls(urls)
        elif urls or (text or '').strip():
            self.url.set(urls[0] if urls else text.strip())
            self.show('Downloader')

    def queue_urls(self, urls):
        for url in urls:
            self.jobs.append(dict(url=url, kind=self.kind(), quality=BEST, folder=self.folder.get(),
                                  title=url, playlist=None, state='waiting'))
        self.jobs_changed()
        if self.queue_active:
            self.fill()
        self.status.set(tr('Status: {n} links added to the queue', n=len(urls)))
        self.show('Batch Queue')

    def watch_clipboard(self):
        try:
            if self.pref_vars['watch_clipboard'].get():
                text = self.root.clipboard_get().strip()
                if text != self.last_clip:
                    self.last_clip = text
                    if extract_urls(text) == [text] and not self.url.get().strip():
                        self.url.set(text)
        except tk.TclError:
            pass
        self.root.after(1000, self.watch_clipboard)

    def background(self, name, action):
        """Run action() in a thread; the answer arrives in poll() as (name, result) or (name + '_error', text)."""
        def run():
            try:
                self.events.put((name, action()))
            except Exception as exc:
                self.events.put((name + '_error', str(exc)))
        threading.Thread(target=run, daemon=True).start()

    def auto_update(self):
        """At most twice a day: fetch a newer yt-dlp and look for a new SourceDrop."""
        if self.settings['auto_update'] and not 0 <= time.time() - self.settings['checked'] < 43200:
            self.settings['checked'] = int(time.time())
            self.save_settings()
            self.update_ytdlp_now(silent=True)
            self.background('new_version', fetch_latest_release)

    def update_ytdlp_now(self, silent=False):
        if self.updating_ytdlp:
            return
        self.updating_ytdlp = True
        self.update_silent = silent
        if not silent:
            self.update_label.configure(text=tr('Checking for a newer yt-dlp…'))
        self.background('ytdlp', update_ytdlp)

    def clear_url(self):
        self.url.set('')
        self.trim_start.set('')
        self.trim_end.set('')
        self.entry.focus_set()

    def browse(self):
        folder = filedialog.askdirectory(initialdir=self.folder.get())
        if folder:
            self.folder.set(str(Path(folder)))
            self.save_settings()

    def choose_cookies(self, *_):
        if self.shown['cookies'].get() == tr(COOKIE_FILE):
            path = filedialog.askopenfilename(title=tr('Choose a cookies.txt file'), filetypes=[('cookies.txt', '*.txt')])
            if path:
                self.settings['cookie_file'] = path
            elif not self.settings['cookie_file']:
                self.shown['cookies'].set(tr('Off'))
        self.save_settings()

    def folder_problem(self, exc):
        heading, message, hint = explain_error(exc)
        Dialog(self.root, heading, tr('Cannot Open Folder'), tr('This folder cannot be opened or created.'), hint=tr('Choose another folder, such as Downloads.'))

    def open_folder(self, folder=None):
        try:
            folder = Path(folder or self.folder.get())
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(folder)
        except OSError as exc:
            self.folder_problem(exc)

    def open_file(self, path):
        try:
            os.startfile(path)
        except OSError:
            self.reveal(path)

    def reveal(self, path):
        path = Path(path)
        if path.is_dir():
            self.open_folder(path)
        elif path.exists():
            subprocess.Popen(f'explorer /select,"{path}"')
        else:
            self.open_folder(path.parent)

    def check_updates(self):
        if self.checking:
            return
        self.checking = True
        self.update_button.configure(state='disabled')
        self.update_label.configure(text=tr('Checking GitHub for the latest release…'))
        self.background('update', fetch_latest_release)

    def valid_url(self):
        url = self.url.get().strip()
        if url and '://' not in url and re.match(r'[\w-]+(\.[\w-]+)+(/|$)', url):
            url = 'https://' + url
            self.url.set(url)
        try:
            parsed = urlparse(url)
            if parsed.scheme in ('http', 'https') and parsed.hostname:
                return url
        except ValueError:
            pass
        Dialog(self.root, tr('Invalid Link'), tr('Invalid Media Link'), tr('Please paste a complete https:// media URL.'),
               hint=tr('Check that the link was copied fully.'),
               buttons=[(f'{G["paste"]}  ' + tr('Paste'), self.paste_url, False), ('OK', None, True)])
        return None

    # ------------------------------------------------------------ work
    def update_buttons(self):
        for b, off in ((self.analyze_button, self.analyzing), (self.start_queue_button, self.downloading)):
            b.configure(state='disabled' if off else 'normal', fg_color=FIELD if off else ACCENT)
        self.download_button.configure(text=f'{G["queue"]}   ' + tr('Add to queue') if self.downloading
                                       else f'{G["download"]}   ' + tr('Download & Convert'))
        for cancel, pause, size in self.controls:
            cancel.pack_forget()
            pause.pack_forget()
            if self.downloading:
                cancel.pack(side='right', padx=(8, 0))
                pause.pack(side='right', padx=(8, 0))
            pause.configure(text=tr('Resume') if self.paused.is_set() else tr('Pause'))

    def cancel_download(self):
        self.cancel.set()
        self.paused.clear()
        self.queue_active = False
        self.status.set(tr('Status: Cancelling…'))
        stop_ffmpeg()

    def toggle_pause(self):
        if self.paused.is_set():
            self.paused.clear()
        else:
            self.paused.set()
            self.status.set(tr('Status: Paused'))
        self.update_buttons()

    def inspect(self, *_):
        url = self.valid_url()
        if not url or self.analyzing:
            return
        self.save_settings()
        self.analyzing = True
        self.update_buttons()
        self.sub_label.configure(text=tr('Reading source details…'))
        if not self.downloading:
            self.status.set(tr('Status: Reading source details…'))
        prefs = dict(self.settings)
        def run():
            try:
                info = with_cookies(prefs, lambda p: read_source(url, p), lambda: self.events.put(('cookies_skipped', None)))
                images = [info, *(info.get('entries') or [])[:1]]
                image = next((i.get('thumbnail') or (i.get('thumbnails') or [{}])[-1].get('url') for i in images
                              if i.get('thumbnail') or i.get('thumbnails')), None)
                data = None
                if image:
                    try:
                        req = urllib.request.Request(image, headers={'User-Agent': 'Mozilla/5.0'})
                        with urllib.request.urlopen(req, timeout=15) as res:
                            data = res.read(20_000_000)
                    except Exception:
                        pass
                self.events.put(('info', (url, info, data)))
            except Exception as exc:
                self.events.put(('info_error', (url, str(exc))))
        threading.Thread(target=run, daemon=True).start()

    def quality_choice(self):
        text = self.quality.get()
        return text if re.fullmatch(r'\d+p', text) else BEST

    def current_job(self):
        url = self.valid_url()
        if not url:
            return None
        if not self.folder.get().strip():
            self.browse()
            return None
        known = self.info if url == self.inspected_url else None
        playlist = is_playlist(known) if known else None
        length = (known or {}).get('duration')
        problem = None
        try:
            start, end = parse_time(self.trim_start.get()), parse_time(self.trim_end.get())
            if start is not None and end is not None and end <= start:
                problem = tr('The end time must be later than the start time.')
            elif start and length and start >= length:
                problem = tr('The start time is past the end of this video ({length}).', length=clock(length))
            elif playlist and (start or end is not None):
                problem = tr('Trimming works for a single video, not for a whole playlist.')
        except ValueError:
            problem = tr('Use a time like 1:23 or 0:01:23 (seconds also work).')
        if problem:
            Dialog(self.root, tr('Invalid Time'), tr('Invalid Trim Time'), problem)
            return None
        return dict(url=url, kind=self.kind(), quality=self.quality_choice() if known else BEST, folder=self.folder.get().strip(),
                    title=(known or {}).get('title') or url, playlist=playlist, start=start or None, end=end,
                    items=self.items if playlist else None, state='waiting')

    def download(self):
        job = self.current_job()
        if not job:
            return
        same = ('url', 'kind', 'quality', 'start', 'end')
        for item in self.library:
            if not job['playlist'] and item.get('path') and all(item.get(k) == job[k] for k in same) and Path(item['path']).is_file():
                Dialog(self.root, tr('Already Downloaded'), tr('Already Downloaded'), tr('You already saved this link with SourceDrop.'),
                       detail=Path(item['path']).name, hint=tr('Download it again to get a second copy.'), kind='info',
                       buttons=[(tr('Cancel'), None, False), (tr('Show in folder'), lambda p=item['path']: self.reveal(p), False),
                                (tr('Download anyway'), lambda: self.go(job), True)])
                return
        self.go(job)

    def go(self, job):
        self.save_settings()
        if self.add_to_queue.get() or self.downloading:
            self.jobs.append(job)
            self.jobs_changed()
            if self.downloading:
                self.queue_active = True  # carries on with the queue, next to or after the current download
                self.fill()
                self.footer_info.set(tr('Added. It downloads at the same time.') if job['state'] == 'downloading' else
                                     tr('Added to the queue. It starts after the current download.'))
            else:
                self.status.set(tr('Status: Added to queue  •  {n} waiting', n=len(self.jobs)))
            return
        self.run_jobs([job])

    def start_queue(self):
        if self.downloading:
            return
        for job in self.jobs:
            job.update(state='waiting', pct=0)
        if self.jobs:
            self.save_settings()
            self.queue_active = True
            self.run_jobs([])
            self.refresh_queue()

    def next_queued(self):
        if not self.queue_active:
            return None
        busy = {temp_folder(job) for job, _ in self.running.values()}  # the same link twice has to wait its turn
        return next((j for j in self.jobs if j['state'] == 'waiting' and temp_folder(j) not in busy), None)

    def run_jobs(self, direct):
        """Work through the direct jobs first and then, when active, through the queue (also links added meanwhile)."""
        self.status.set(tr('Status: Starting download…'))
        self.cancel.clear()
        self.paused.clear()
        self.downloading = True
        self.direct, self.counts = list(direct), [0, 0]
        self.progress.set(0)
        self.update_buttons()
        self.fill()

    def fill(self):
        """Start downloads until the chosen number is running; finish when nothing is left."""
        while not self.cancel.is_set() and len(self.running) < int(self.settings['parallel']):
            single = bool(self.direct)
            job = self.direct.pop(0) if single else self.next_queued()
            if not job:
                break
            self.start_job(job, single)
        if not self.running:
            self.finish()

    def start_job(self, job, single):
        prefs = dict(self.settings)
        waiting = sum(j['state'] == 'waiting' for j in self.jobs) if self.queue_active else 0
        share = min(int(prefs['parallel']), len(self.running) + max(waiting, 1))
        if share > 1 and prefs['limit']:  # the speed limit is for all downloads together
            prefs['limit'] = str(float(prefs['limit'].replace(',', '.')) / share)
        job.update(state='downloading', pct=0, speed=None, eta=None)

        def put(event, value):
            self.events.put((event, value))

        def check():
            while self.paused.is_set() and not self.cancel.is_set() and not job.get('removed'):
                time.sleep(0.1)
            if self.cancel.is_set() or job.get('removed'):
                raise DownloadCancelled()

        def work():
            try:
                result = run_download(job, prefs, imageio_ffmpeg.get_ffmpeg_exe(), put, check)
            except DownloadCancelled:
                pass
            except Exception as exc:
                put('job_failed', (job, str(exc), single))
            else:
                put('done', (job, result, single))
            put('job_end', job)
        worker = threading.Thread(target=work, daemon=True)
        self.running[id(job)] = (job, worker)
        self.update_queue_row(job)
        worker.start()

    def on_job_end(self, job):
        self.running.pop(id(job), None)
        self.fill()

    def poll(self):
        latest = {}
        for _ in range(200):
            try:
                event, value = self.events.get_nowait()
            except queue.Empty:
                break
            if event in ('progress', 'converting'):
                latest[id(value[-1])] = event, value  # only the newest position of each download is worth drawing
                continue
            if event in ('stage', 'done', 'job_failed', 'job_end'):
                for part in value if isinstance(value, tuple) else (value,):
                    latest.pop(id(part), None)
            self.handle(event, value)
        for event, value in latest.values():
            self.handle(event, value)
        self.root.after(100, self.poll)

    def handle(self, event, value):
        try:
            getattr(self, 'on_' + event)(value)
        except Exception:  # one bad event must never freeze the window
            log_error(*sys.exc_info())

    # ------------------------------------------------------------ events from the worker threads
    def on_info(self, value):
        url, info, data = value
        self.analyzing = False
        self.update_buttons()
        if url != self.url.get().strip():
            return
        self.inspected_url, self.info = url, info
        who = info.get('uploader') or info.get('channel') or ''
        site = info.get('extractor_key') or ''
        self.title_label.configure(text=shorten(info.get('title') or tr('Media source'), 110))
        if is_playlist(info):
            count = len(info['entries'])
            self.sub_label.configure(text='  •  '.join(x for x in (site, shorten(who, 40), tr('Playlist / album')) if x))
            for key, text in (('Resolution', tr('Best per item')), ('Format', tr('{n} items', n=count)), ('Est. Size', '—')):
                self.chips[key].set(text)
            self.items_button.pack(side='left', padx=(12, 0))
            self.use_items(self.wanted[1] if self.wanted and self.wanted[0] == url else None)
            self.wanted = None
            self.set_thumbnail(data, '')
            message = tr('Status: Playlist found with {n} items. They are saved in their own folder.', n=count)
        else:
            best, sound = best_video(info), best_audio(info)
            choices = format_choices(info)
            self.quality_box.configure(values=choices)
            self.quality.set(choices[0])
            self.sub_label.configure(text='  •  '.join(x for x in (site, shorten(who, 40), clock(info.get('duration'))) if x))
            fps = f" • {best['fps']:g} fps" if best and best.get('fps') else ''
            self.chips['Resolution'].set(resolution_label(best) + fps if best else tr('Audio only') if sound else tr('Not reported'))
            names = (codec_name(best.get('vcodec')) if best else None, codec_name((sound or info).get('acodec'), False))
            self.chips['Format'].set(' + '.join(n for n in names if n) or '—')
            self.set_thumbnail(data, clock(info.get('duration')))
            self.format_changed()
            message = tr('Status: Source checked. Best quality selected by default.')
            if info.get('is_live'):
                message = tr('Status: This is a live stream. It can be saved after it has ended.')
        self.verified.pack(side='right', padx=(0, 10), before=self.entry)
        if playlist_link(url):
            self.playlist_button.pack(side='left', padx=(12, 0))
        if not self.downloading:
            self.status.set(message)

    def on_info_error(self, value):
        url, raw = value
        self.analyzing = False
        self.update_buttons()
        if url == self.url.get().strip():
            self.sub_label.configure(text=tr('Source details need to be checked for this link.'))
            self.on_error(raw)

    def load_playlist(self):
        link = playlist_link(self.url.get().strip())
        if link:
            self.url.set(link)
            self.inspect()

    def choose_items(self):
        if self.info and is_playlist(self.info):
            PlaylistPicker(self.root, self.info['entries'], self.items, self.use_items)

    def use_items(self, items):
        self.items = items
        total = len(self.info['entries'])
        self.chips['Format'].set(tr('{n} of {total} items', n=len(items), total=total) if items else tr('{n} items', n=total))

    def on_cookies_skipped(self, _):
        self.footer_info.set(tr('Browser cookies could not be read, so SourceDrop continues without them.'))

    def on_job(self, job):
        self.update_queue_row(job)

    def on_stage(self, value):
        stage, label, job = value
        job.update(speed=None, eta=None)
        self.show_progress(job, {'start': tr('Status: Downloading{label}…', label=label),
                                 'part': tr('Status: Downloading the selected part…'),
                                 'process': tr('Status: Processing media{label}…', label=label)}[stage])

    def on_progress(self, value):
        pct, speed, eta, label, job = value
        job.update(pct=pct, speed=speed, eta=eta)
        self.show_progress(job, tr('Status: Downloading{label}… {pct}%', label=label, pct=f'{pct:.0f}'))

    def on_converting(self, value):
        pct, label, job = value
        job.update(pct=pct, speed=None, eta=None)
        self.show_progress(job, tr('Status: Converting{label}… {pct}%', label=label, pct=f'{pct:.0f}'))

    def show_progress(self, job, text):
        """Bar and status line, for the one download or for all running downloads together."""
        if self.paused.is_set() or self.cancel.is_set():
            return
        self.update_queue_row(job)
        jobs = [j for j, _ in self.running.values()] or [job]
        pct = sum(j.get('pct') or 0 for j in jobs) / len(jobs)
        self.progress.set(pct / 100)
        self.status.set(text if len(jobs) == 1 else tr('Status: {n} downloads running… {pct}%', n=len(jobs), pct=f'{pct:.0f}'))
        speed, eta = sum(j.get('speed') or 0 for j in jobs), max(j.get('eta') or 0 for j in jobs)
        if speed:
            parts = [f'{speed / 1024 ** 2:.1f} MB/s', tr('{time} left', time=clock(max(1, eta))) if eta else '']
            self.footer_info.set('  •  '.join(p for p in parts if p))

    def on_job_failed(self, value):
        job, raw, single = value
        self.counts[1] += 1
        job.update(state='failed', error=explain_error(raw)[1], pct=0)
        self.update_queue_row(job)
        self.jobs_changed(redraw=False)
        if single:
            self.on_error(raw)

    def on_done(self, value):
        job, result, single = value
        path, missing = result['path'], result['missing']
        self.counts[0] += 1
        self.progress.set(1)
        self.status.set(tr('Status: Saved to {folder}', folder=job['folder']) if not missing else
                        tr('Status: {ok} saved, {failed} not available', ok=result['saved'], failed=missing))
        self.library.insert(0, dict(title=result['title'], path=path, **{k: job.get(k) for k in
                                    ('folder', 'kind', 'url', 'quality', 'start', 'end', 'items')}))
        self.library = self.library[:500]
        save_json('library.json', self.library)
        job['state'] = 'done'
        if job in self.jobs:
            self.jobs.remove(job)
            self.jobs_changed()
        if self.current_page == 'Downloads & Library':
            self.refresh_library()
        if single and self.open_after.get():
            self.reveal(path)
        self.refresh_storage()

    def finish(self):
        (ok, failed), cancelled = self.counts, self.cancel.is_set()
        self.downloading = False
        for job in self.jobs:
            if job['state'] == 'downloading':
                job.update(state='waiting', pct=0)
        self.format_changed()
        self.jobs_changed()
        self.queue_active = False
        self.paused.clear()
        self.update_buttons()
        if cancelled:
            self.status.set(tr('Status: Download cancelled.'))
            self.progress.set(0)
            return
        if ok + failed > 1:
            self.status.set(tr('Status: Finished  •  {ok} saved, {failed} failed', ok=ok, failed=failed))
        if ok + failed and self.pref_vars['notify'].get() and self.root.focus_displayof() is None:
            notify('SourceDrop', tr('Finished: {ok} saved, {failed} failed', ok=ok, failed=failed))

    def on_update(self, release):
        self.checking = False
        self.update_button.configure(state='normal')
        if release is None:
            self.update_label.configure(text=tr('No published release found yet. You are running v{version}.', version=APP_VERSION))
        elif version_tuple(release[0]) > version_tuple(APP_VERSION):
            self.on_new_version(release)
            Dialog(self.root, tr('Update Available'), tr('Update Available'),
                   tr('SourceDrop {new} is available. You are running v{version}.', new=release[0], version=APP_VERSION),
                   hint=tr('Newer releases fix sites that stopped working.'), kind='info',
                   buttons=[(tr('Later'), None, False), (tr('Update now'), lambda: self.update_app(release), True)])
        else:
            self.update_label.configure(text=tr('You are up to date (v{version}).', version=APP_VERSION))

    def on_update_error(self, _):
        self.checking = False
        self.update_button.configure(state='normal')
        self.update_label.configure(text=tr('Could not check for updates. Check your internet connection, or open the releases page.'))

    def on_new_version(self, release):
        if release and version_tuple(release[0]) > version_tuple(APP_VERSION):
            self.update_label.configure(text=tr('SourceDrop {new} is available. You are running v{version}.', new=release[0], version=APP_VERSION))
            self.version_label.configure(text=tr('Update available: {new}', new=release[0]), text_color=ACCENT, cursor='hand2')
            self.version_label.bind('<Button-1>', lambda e: self.update_app(release))

    def update_app(self, release):
        if self.ready_update:
            self.on_app_update(self.ready_update)
        elif not packaged() or not all(release[2:4]):
            webbrowser.open(release[1])
        elif not self.updating_app:
            self.updating_app, self.new_release = True, release
            self.on_app_progress(0)
            self.background('app_update', lambda: download_app_update(release, lambda pct: self.events.put(('app_progress', pct))))

    def on_app_progress(self, pct):
        text = tr('Downloading the update… {pct}%', pct=f'{pct:.0f}') if pct < 100 else tr('Checking the update…')
        self.update_label.configure(text=text)
        self.version_label.configure(text=text, text_color=ACCENT)

    def on_app_update(self, new):
        self.updating_app, self.ready_update = False, new
        self.update_label.configure(text=tr('Update ready. Restart to use it.'))
        self.version_label.configure(text=tr('Update ready'))

        def restart():
            self.relaunch = True
            self.on_close()
        Dialog(self.root, tr('Update ready'), tr('Update ready'), tr('SourceDrop {new} is downloaded and checked.', new=self.new_release[0]),
               hint=tr('Choose Later and it is used the next time you open SourceDrop.'), kind='info',
               buttons=[(tr('Later'), None, False), (tr('Restart now'), restart, True)])

    def on_app_update_error(self, raw):
        self.updating_app = False
        self.on_new_version(self.new_release)
        Dialog(self.root, tr('Update failed'), tr('Update failed'), tr('The update could not be installed. Your current version still works.'),
               detail=shorten(raw, 200), hint=tr('You can also download it from the releases page.'),
               buttons=[(tr('Open releases page'), lambda: webbrowser.open(self.new_release[1]), False), ('OK', None, True)])

    def install(self):
        self.install_button.configure(state='disabled', text=tr('Installing…'))
        self.background('installed', install_app)

    def on_installed(self, _):
        self.install_button.configure(text=tr('Installed'))
        Dialog(self.root, tr('Installed'), tr('Installed'), tr('SourceDrop is now in your Start menu.'),
               hint=tr('You can delete the file you downloaded after closing this window.'), kind='info')

    def on_installed_error(self, raw):
        self.install_button.configure(state='normal', text=tr('Install on this PC'))
        self.on_error(raw)

    def browser_button(self):
        try:
            register_links()
            os.startfile(browser_page())
        except OSError as exc:
            self.on_error(str(exc))

    def check_inbox(self):
        """Links from the browser button. They are only filled in: a website must not be able to start anything by itself."""
        for file in sorted(data_dir().glob('open-*.txt')):
            try:
                text = file.read_text(encoding='utf-8')
                file.unlink()
                self.handle_text(text)
            except OSError:
                pass
        self.root.after(300, self.check_inbox)

    def on_new_version_error(self, _):
        pass  # automatic check; offline is fine

    def on_ytdlp(self, value):
        self.updating_ytdlp = False
        state, latest = value
        if state == 'updated':
            self.update_label.configure(text=tr('yt-dlp {version} downloaded. Restart SourceDrop to use it.', version=latest))
            if not self.downloading:
                self.status.set(tr('yt-dlp {version} downloaded. Restart SourceDrop to use it.', version=latest))
        elif not self.update_silent:
            self.update_label.configure(text=tr('yt-dlp is up to date ({version}).', version=latest))

    def on_ytdlp_error(self, _):
        self.updating_ytdlp = False
        if not self.update_silent:
            self.update_label.configure(text=tr('Could not update yt-dlp. Check your internet connection and try again.'))

    def on_error(self, raw):
        if not self.downloading:
            self.status.set(tr('Status: Could not complete the request.'))
        heading, message, hint = explain_error(raw)
        def copy_details():
            self.root.clipboard_clear()
            self.root.clipboard_append(clean_error(raw))
            self.last_clip = clean_error(raw)
        def open_settings():
            self.show('Settings')
        Dialog(self.root, heading, heading, message, hint=hint,
               buttons=[(tr('Copy details'), copy_details, False), (tr('Settings'), open_settings, False), ('OK', None, True)])

    # ------------------------------------------------------------ lists
    def list_row(self, parent, title, sub, actions, bar=False):
        row = ctk.CTkFrame(parent, fg_color=FIELD, corner_radius=10)
        row.pack(fill='x', padx=10, pady=5)
        for label, cmd in reversed(actions):
            slim = len(label) == 1  # icon button
            b = button(row, label, cmd, width=34 if slim else 100, height=34)
            if slim:
                b.configure(font=(ICONS, 13))
            b.pack(side='right', padx=(0, 10), pady=10)
        text = ctk.CTkFrame(row, fg_color='transparent')
        text.pack(side='left', fill='x', expand=True, padx=14, pady=10)
        ctk.CTkLabel(text, text=shorten(title, 48 if len(actions) > 2 else 70), font=(FONT, 14, 'bold'), text_color=TEXT, anchor='w').pack(anchor='w')
        sub_label = ctk.CTkLabel(text, text=shorten(sub, 58 if len(actions) > 2 else 90), font=(FONT, 12), text_color=MUTED, anchor='w')
        sub_label.pack(anchor='w')
        progress = None
        if bar:
            progress = ctk.CTkProgressBar(text, height=4, corner_radius=2, fg_color=BG, progress_color=ACCENT)
            progress.set(0)
        return sub_label, progress

    def update_queue_row(self, job):
        widgets = self.queue_widgets.get(id(job))
        if widgets and self.current_page == 'Batch Queue':
            widgets[0].configure(text=self.job_line(job), text_color=RED if job['state'] == 'failed' else MUTED)
            widgets[1].set(job.get('pct', 0) / 100)
            if job['state'] == 'downloading' and not widgets[1].winfo_manager():
                widgets[1].pack(fill='x', pady=(6, 0))

    def job_line(self, job):
        state = {'waiting': tr('Waiting'), 'failed': job.get('error') or tr('Failed'), 'done': tr('Done'),
                 'downloading': tr('Downloading') + f" {job.get('pct', 0):.0f}%"}[job['state']]
        trim = ''
        if job.get('start') or job.get('end') is not None:
            trim = f"{clock(job.get('start')) or '0:00'}–{clock(job.get('end')) or '…'}"
        quality = '' if job['kind'].startswith('Audio') else tr('Best quality') if job['quality'] == BEST else job['quality']
        if job.get('items'):
            trim = tr('{n} items', n=len(job['items']))
        return '  •  '.join(x for x in (NL_KINDS.get(job['kind'], job['kind']) if CURRENT_LANG == 'Nederlands' else job['kind'],
                                        quality, trim, state) if x)

    def empty(self, parent, text):
        ctk.CTkLabel(parent, text=text, font=(FONT, 14), text_color=MUTED, wraplength=560).pack(pady=40)

    def jobs_changed(self, redraw=True):
        """Keep the badge, the list and the saved queue in step with self.jobs."""
        self.nav['Batch Queue'].set_badge(len(self.jobs))
        keep = ('url', 'kind', 'quality', 'folder', 'title', 'playlist', 'start', 'end', 'items')
        save_json('queue.json', [{k: j.get(k) for k in keep} for j in self.jobs])
        if redraw and self.current_page == 'Batch Queue':
            self.refresh_queue()

    def refresh_queue(self):
        for w in self.queue_list.winfo_children():
            w.destroy()
        self.queue_widgets = {}
        if not self.jobs:
            self.empty(self.queue_list, tr('The queue is empty. Tick “Add to queue” on the Downloader page, or paste several links at once.'))
        for job in self.jobs:
            sub, bar = self.list_row(self.queue_list, job['title'], self.job_line(job),
                                     [(tr('Remove'), lambda j=job: self.remove_job(j))], bar=True)
            bar.set(job.get('pct', 0) / 100)
            if job['state'] == 'failed':
                sub.configure(text_color=RED)
            if job['state'] == 'downloading':
                bar.pack(fill='x', pady=(6, 0))
            self.queue_widgets[id(job)] = (sub, bar)

    def remove_job(self, job):
        self.drop_jobs([job])

    def clear_queue(self):
        self.drop_jobs(list(self.jobs))

    def drop_jobs(self, jobs):
        for job in jobs:
            job['removed'] = True  # stops it when it is the one being downloaded
            if job in self.jobs:
                self.jobs.remove(job)
            if id(job) in self.running:
                stop_ffmpeg(self.running[id(job)][1].ident)
        self.jobs_changed()

    def search_changed(self, *_):
        if self.search_timer:
            self.root.after_cancel(self.search_timer)
        self.library_shown = LIBRARY_PAGE
        self.search_timer = self.root.after(200, self.refresh_library)

    def refresh_library(self):
        self.search_timer = None
        for w in self.library_list.winfo_children():
            w.destroy()
        query = self.search.get().strip().lower()
        found = [i for i in self.library if query in i['title'].lower()]
        if not found:
            self.empty(self.library_list, tr('Nothing found.') if query else tr('No downloads yet.'))
        for item in found[:self.library_shown]:
            path = Path(item.get('path') or item['folder'])
            actions = [(tr('Show in folder'), lambda p=path: self.reveal(p))]
            sub = path.name
            if path.is_file():
                actions.insert(0, (tr('Open'), lambda p=path: self.open_file(p)))
            elif not path.exists():
                actions, sub = [], tr('File moved or deleted') + f'  •  {path.name}'
            if item.get('url'):
                actions.append((tr('Download again'), lambda i=item: self.download_again(i)))
            actions.append((G['clear'], lambda i=item: self.forget(i)))
            self.list_row(self.library_list, item['title'], sub, actions)
        if len(found) > self.library_shown:
            button(self.library_list, tr('Show more'), self.show_more, width=160).pack(pady=12)

    def show_more(self):
        self.library_shown += LIBRARY_PAGE
        self.refresh_library()

    def download_again(self, item):
        self.set_kind(item.get('kind') or '')
        self.url.set(item['url'])
        self.wanted = (item['url'], item['items']) if item.get('items') else None
        self.show('Downloader')
        self.inspect()

    def forget(self, item):
        self.library.remove(item)  # only the entry; the file stays
        save_json('library.json', self.library)
        self.refresh_library()

    def clear_library(self):
        def clear():
            self.library = []
            save_json('library.json', [])
            self.refresh_library()
        if self.library:
            Dialog(self.root, tr('Clear history'), tr('Clear history'), tr('Remove all entries from the library?'),
                   detail=tr('Your downloaded files stay where they are.'), kind='info',
                   buttons=[(tr('Cancel'), None, False), (tr('Clear history'), clear, True)])


def entry_menu(event):
    """Right-click menu for text fields."""
    entry = event.widget
    if not isinstance(entry, tk.Entry) or str(entry.cget('state')) != 'normal':
        return
    entry.focus_set()
    menu = tk.Menu(entry, tearoff=0, bg=FIELD, fg=TEXT, activebackground='#25394f', activeforeground=TEXT, bd=0)
    for label, name in ((tr('Cut'), '<<Cut>>'), (tr('Copy'), '<<Copy>>'), (tr('Paste'), '<<Paste>>')):
        menu.add_command(label=label, command=lambda n=name: entry.event_generate(n))
    menu.add_command(label=tr('Select all'), command=lambda: entry.select_range(0, 'end'))
    menu.tk_popup(event.x_root, event.y_root)


def already_running(wait=0):
    """True when another SourceDrop is open (it is brought to the front). Two copies would overwrite each other's files."""
    try:
        kernel, user = ctypes.windll.kernel32, ctypes.windll.user32
        name = 'SourceDrop-' + hashlib.sha1(str(data_dir()).lower().encode()).hexdigest()
        end = time.time() + wait
        while True:
            already_running.mutex = kernel.CreateMutexW(None, False, name)
            if kernel.GetLastError() != 183:
                return False
            kernel.CloseHandle(already_running.mutex)
            if time.time() >= end:
                break
            time.sleep(0.2)
        window = user.FindWindowW(None, WINDOW_TITLE)
        if window:
            if user.IsIconic(window):
                user.ShowWindow(window, 9)
            user.SetForegroundWindow(window)
        return True
    except Exception:
        return False


def setup(uninstall, silent):
    """SourceDrop-Setup.exe is the same program under another name: it installs itself. --uninstall reverses that."""
    global CURRENT_LANG
    CURRENT_LANG = load_settings()['language']
    question = tr('Remove SourceDrop from this PC? Your downloads and settings stay.') if uninstall else \
        tr('Install SourceDrop {version} for your Windows account?', version=APP_VERSION)
    if not silent and not message_box(question, True):
        return 1
    if already_running(5 if silent else 0):
        if not silent:
            message_box(tr('SourceDrop is still open. Close it and try again.'))
        return 1
    try:
        if uninstall:
            uninstall_app()
        else:
            install_app()
    except Exception as exc:
        log_error(*sys.exc_info())
        if not silent:
            message_box(tr('Something went wrong.') + f'\n\n{exc}')
        return 1
    ctypes.windll.kernel32.CloseHandle(already_running.mutex)
    if not silent:
        if uninstall:
            message_box(tr('SourceDrop has been removed.'))
        else:
            start_exe(install_path())
    return 0


def self_test(report, url=None):
    """SourceDrop.exe --self-test report.json [url]: checks the packaged parts and optionally downloads a link."""
    found = {'version': APP_VERSION, 'yt_dlp': yt_dlp.version.__version__, 'yt_dlp_from': str(yt_dlp.__file__)}
    try:
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        for name, command in (('ffmpeg', [ffmpeg, '-version']), ('deno', [deno_path(), '--version'])):
            done = subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, check=True)
            found[name] = done.stdout.decode('utf-8', 'replace').splitlines()[0]
        import curl_cffi
        import yt_dlp_ejs
        found.update(curl_cffi=curl_cffi.__version__, ejs=yt_dlp_ejs.version)
        root = AppWindow()
        root.withdraw()
        found['drag_and_drop'] = bool(getattr(root, 'TkdndVersion', None))
        root.destroy()
        if url:
            job = dict(url=url, kind='Video · source quality', quality=BEST, folder=str(Path(report).parent), title=url, playlist=None)
            found['download'] = run_download(job, DEFAULTS, ffmpeg, lambda *e: None, lambda: None)
        found['ok'] = True
    except Exception:
        found.update(ok=False, error=traceback.format_exc())
    Path(report).write_text(json.dumps(found, indent=1), encoding='utf-8')
    return 0 if found['ok'] else 1


def main():
    args = sys.argv[1:]
    link = link_from_args(args)
    if not link and args[:1] == ['--self-test'] and len(args) > 1:
        sys.exit(self_test(*args[1:3]))
    if packaged() and not link and ('--uninstall' in args or 'setup' in Path(sys.executable).stem.lower()):
        sys.exit(setup('--uninstall' in args, '--silent' in args))
    if link:  # check_inbox() picks it up, here or in the copy that is already open
        note = data_dir() / f'open-{time.time_ns()}.tmp'
        note.write_text(link, encoding='utf-8')
        note.replace(note.with_suffix('.txt'))
    if already_running(20 if '--updated' in args else 0):
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('WouterMol.SourceDrop')
    except Exception:
        pass
    if packaged():
        exe = Path(sys.executable)
        remove_later(exe.with_suffix('.old.exe'))
        if exe == install_path():
            try:
                register_app()  # keeps the version in Windows' list of apps right after an update
            except OSError:
                pass
    ctk.set_appearance_mode('dark')
    root = AppWindow()
    root.report_callback_exception = log_error
    root.bind_class('Entry', '<Button-3>', entry_menu)
    ui = App(root)
    root.mainloop()
    if ui.ready_update:
        ctypes.windll.kernel32.CloseHandle(already_running.mutex)
        try:
            replace_exe(ui.ready_update, sys.executable)
        except OSError as exc:
            log_error(*sys.exc_info())
            message_box(tr('The update could not be installed. Your current version still works.') + f'\n\n{exc}')
        if ui.relaunch:
            start_exe(sys.executable, '--updated')


if __name__ == '__main__':
    main()
