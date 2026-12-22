"""Run with: python -m pytest tests. Everything is offline: media is generated and served from localhost."""
import functools
import http.server
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

os.environ['APPDATA'] = tempfile.mkdtemp(prefix='sourcedrop-test-')  # never touch the real settings
sys.path.insert(0, str(Path(__file__).parent.parent))
import app  # noqa: E402
import imageio_ffmpeg  # noqa: E402

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
PLAIN = {'embed_meta': False}


def ffmpeg(*args):
    subprocess.run([FFMPEG, '-y', '-loglevel', 'error', *map(str, args)], check=True)


def streams(path):
    out = subprocess.run([FFMPEG, '-i', str(path)], capture_output=True).stderr.decode('utf-8', 'replace')
    h, m, s = re.search(r'Duration: (\d+):(\d+):([\d.]+)', out).groups()
    return re.findall(r'Stream #.*?(?:Video|Audio|Subtitle): (\w+)', out), int(h) * 3600 + int(m) * 60 + float(s), out


@pytest.fixture(scope='session')
def site(tmp_path_factory):
    root = tmp_path_factory.mktemp('site')
    src = ['-f', 'lavfi', '-i', 'testsrc=size=320x240:rate=15:duration=6', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=6']
    h264 = ['-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac']
    vp9 = ['-c:v', 'libvpx-vp9', '-deadline', 'realtime', '-cpu-used', '8', '-c:a', 'libopus']
    ffmpeg(*src, *h264, '-movflags', '+faststart', root / 'clip.mp4')
    ffmpeg(*src, *vp9, root / 'clip.webm')
    ffmpeg(*src, '-map', '1:a', '-c:a', 'libmp3lame', root / 'song.mp3')
    ffmpeg(*src, *vp9, '-an', root / 'video.webm')
    ffmpeg(*src, *vp9, '-vn', root / 'audio.webm')
    (root / 'split.mpd').write_text('''<?xml version="1.0"?>
<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" mediaPresentationDuration="PT6S"><Period>
<AdaptationSet mimeType="video/webm"><Representation id="v" codecs="vp9" width="320" height="240" bandwidth="90000">
<BaseURL>video.webm</BaseURL></Representation></AdaptationSet>
<AdaptationSet mimeType="audio/webm"><Representation id="a" codecs="opus" bandwidth="60000">
<BaseURL>audio.webm</BaseURL></Representation></AdaptationSet></Period></MPD>''')
    (root / 'en.vtt').write_text('WEBVTT\n\n00:00.000 --> 00:05.000\nHello\n')
    (root / 'full.mpd').write_text((root / 'split.mpd').read_text().replace('</Period>', '<AdaptationSet mimeType="text/vtt" lang="en">'
                                   '<Representation id="s" bandwidth="100"><BaseURL>en.vtt</BaseURL></Representation></AdaptationSet></Period>'))
    items = ''.join(f'<item><title>{t}</title><link>{{base}}/{f}</link></item>'
                    for t, f in (('One', 'clip.mp4'), ('Gone', 'missing.mp4'), ('Two', 'clip.webm')))

    class Handler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if 'slow' in self.path:  # gives the window tests time to pause or cancel
                time.sleep(1.5)
            super().do_GET()

    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Handler, directory=str(root)))
    base = f'http://127.0.0.1:{server.server_port}'
    (root / 'feed.xml').write_text('<?xml version="1.0"?><rss version="2.0"><channel><title>My list</title>'
                                   + items.replace('{base}', base) + '</channel></rss>')
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield base
    server.shutdown()


def get(url, folder, kind='Video · source quality', prefs=PLAIN, events=None, check=lambda: None, **extra):
    job = dict(url=url, kind=kind, quality='Best', folder=str(folder), title=url, playlist=False, **extra)
    events = [] if events is None else events
    return app.run_download(job, prefs, FFMPEG, lambda *e: events.append(e), check)


# ---------------------------------------------------------------- downloading
@pytest.mark.parametrize('kind, codecs', [
    ('Video · MP4', ['h264', 'aac']), ('Audio · MP3', ['mp3']), ('Audio · WAV', ['pcm_s16le']),
    ('Audio · FLAC', ['flac']), ('Audio · M4A', ['aac'])])
@pytest.mark.parametrize('source', ['clip.mp4', 'clip.webm'])
def test_conversions(site, tmp_path, kind, codecs, source):
    path = get(f'{site}/{source}', tmp_path, kind)['path']
    found, seconds, _ = streams(path)
    assert found == codecs and Path(path).suffix == '.' + app.final_ext(kind)
    assert seconds == pytest.approx(6, abs=.3)
    assert [p.name for p in tmp_path.iterdir()] == [Path(path).name]  # no temporary files left


@pytest.mark.parametrize('source, name', [('clip.mp4', 'clip [clip].m4a'), ('clip.webm', 'clip [clip].opus'), ('song.mp3', 'song [song].mp3')])
def test_original_audio_is_only_audio(site, tmp_path, source, name):
    path = Path(get(f'{site}/{source}', tmp_path, 'Audio · original')['path'])
    assert path.name == name and len(streams(path)[0]) == 1


def test_mp4_reencodes_separate_vp9_streams(site, tmp_path):
    assert streams(get(f'{site}/split.mpd', tmp_path, 'Video · MP4')['path'])[0] == ['h264', 'aac']


def test_mp4_does_not_reencode_h264(site, tmp_path):
    events = []
    get(f'{site}/clip.mp4', tmp_path, 'Video · MP4', events=events)
    assert not [e for e in events if e[0] == 'converting']


def test_source_quality_keeps_codecs(site, tmp_path):
    assert streams(get(f'{site}/split.mpd', tmp_path)['path'])[0] == ['vp9', 'opus']


@pytest.mark.parametrize('source, kind', [('clip.mp4', 'Audio · M4A'), ('song.mp3', 'Audio · MP3'), ('clip.webm', 'Audio · WAV')])
def test_normalize(site, tmp_path, source, kind):
    path = get(f'{site}/{source}', tmp_path, kind, {**PLAIN, 'normalize': True})['path']
    level = subprocess.run([FFMPEG, '-i', path, '-af', 'ebur128', '-f', 'null', '-'], capture_output=True).stderr.decode('utf-8', 'replace')
    assert float(re.findall(r'I:\s+(-[\d.]+) LUFS', level)[-1]) == pytest.approx(-16, abs=1.5)


def test_trim_and_second_trim_are_separate_files(site, tmp_path):
    first = get(f'{site}/clip.mp4', tmp_path, start=1, end=3)['path']
    second = get(f'{site}/clip.mp4', tmp_path, start=1, end=5)['path']
    assert first != second
    assert streams(first)[1] == pytest.approx(2, abs=.3) and streams(second)[1] == pytest.approx(4, abs=.3)


def test_downloading_again_never_overwrites(site, tmp_path):
    names = {Path(get(f'{site}/clip.mp4', tmp_path)['path']).name for _ in range(3)}
    assert len(names) == 3 and any('(3)' in n for n in names)


def test_audio_download_keeps_the_video(site, tmp_path):
    video = get(f'{site}/clip.mp4', tmp_path)['path']
    get(f'{site}/clip.mp4', tmp_path, 'Audio · MP3')
    assert Path(video).exists()


def test_metadata_is_embedded(site, tmp_path):
    assert 'title' in streams(get(f'{site}/clip.mp4', tmp_path, 'Audio · MP3', {})['path'])[2]


@pytest.mark.parametrize('kind', ['Video · source quality', 'Video · MP4'])
def test_subtitles_cover_and_metadata(site, tmp_path, kind):
    events = []
    path = get(f'{site}/full.mpd', tmp_path, kind, {'subtitles': True}, events)['path']
    found, seconds, about = streams(path)
    assert [c for c in found if c in ('subrip', 'webvtt', 'mov_text', 'ass')] and seconds == pytest.approx(6, abs=.3)


def test_media_facts_without_ffprobe(site, tmp_path):
    path = get(f'{site}/clip.mp4', tmp_path)['path']
    pp = app.FFmpegPostProcessor(app.yt_dlp.YoutubeDL({'ffmpeg_location': FFMPEG, 'quiet': True}))
    facts = pp.get_metadata_object(path)
    assert [s['codec_name'] for s in facts['streams']] == ['h264', 'aac'] and facts['format']['duration'] == pytest.approx(6, abs=.3)


def test_playlist_reports_missing_items(site, tmp_path):
    job = dict(url=f'{site}/feed.xml', kind='Video · source quality', quality='Best', folder=str(tmp_path), title='x', playlist=None)
    result = app.run_download(job, PLAIN, FFMPEG, lambda *e: None, lambda: None)
    assert job['playlist'] and (result['saved'], result['missing']) == (2, 1)
    assert Path(result['path']) == tmp_path / 'My list'


def test_cancel_cleans_up(site, tmp_path):
    def check():
        if stop:
            raise app.DownloadCancelled()
    stop = []
    class Events(list):
        def append(self, event):
            if event[0] == 'converting' or event[0] == 'stage' and event[1][0] == 'process':
                stop.append(1)
    with pytest.raises(app.DownloadCancelled):
        get(f'{site}/clip.webm', tmp_path, 'Video · MP4', events=Events(), check=check)
    assert not list(tmp_path.iterdir())


def test_failure_leaves_no_files(site, tmp_path):
    with pytest.raises(Exception):
        get(f'{site}/missing.mp4', tmp_path)
    assert not list(tmp_path.iterdir())


def test_unreadable_cookies_fall_back(site, tmp_path):
    events = []
    prefs = {**PLAIN, 'cookies': app.COOKIE_FILE, 'cookie_file': str(tmp_path / 'nope.txt')}
    assert Path(get(f'{site}/clip.mp4', tmp_path, prefs=prefs, events=events)['path']).exists()
    assert ('cookies_skipped', None) in events


def test_cookie_file_is_not_changed(site, tmp_path):
    cookies = tmp_path / 'cookies.txt'
    cookies.write_text('# Netscape HTTP Cookie File\n127.0.0.1\tFALSE\t/\tFALSE\t0\ta\tb\n')
    before = cookies.read_bytes()
    get(f'{site}/clip.mp4', tmp_path, prefs={**PLAIN, 'cookies': app.COOKIE_FILE, 'cookie_file': str(cookies)})
    assert cookies.read_bytes() == before


# ---------------------------------------------------------------- options
def keys(**prefs):
    opts = app.download_options('Video · source quality', 'Best', 'C:/x', FFMPEG, prefs, 'https://www.youtube.com/watch?v=a')
    return [p['key'] for p in opts['postprocessors']]


def test_sponsorblock_cuts_before_metadata():
    order = keys(sponsorblock=True, subtitles=True)
    assert order.index('FFmpegEmbedSubtitle') < order.index('ModifyChapters') < order.index('FFmpegMetadata')


def test_quality_cap_and_limit():
    opts = app.download_options('Video · MP4', '720p', 'C:/x', FFMPEG, {'limit': '1,5'}, trim=(None, None))
    assert opts['format'].startswith('bv*[height<=720]+ba') and opts['ratelimit'] == 1572864
    assert 'download_ranges' not in opts


# ---------------------------------------------------------------- text helpers
@pytest.mark.parametrize('text, seconds', [('', None), ('90', 90), ('1:23', 83), ('1:02:03', 3723), ('1:02,5', 62.5)])
def test_parse_time(text, seconds):
    assert app.parse_time(text) == seconds


@pytest.mark.parametrize('text', ['abc', '-5', '1:-5', 'nan', 'inf', '1:2:3:4', ':5'])
def test_parse_time_rejects(text):
    with pytest.raises(ValueError):
        app.parse_time(text)


def test_parse_limit():
    assert app.parse_limit('') is None and app.parse_limit('0') is None and app.parse_limit('2') == 2097152
    with pytest.raises(ValueError):
        app.parse_limit('-1')


def test_extract_urls():
    assert app.extract_urls('a https://a.b/c https://a.b/c\nhttp://d.e "https://f.g"') == ['https://a.b/c', 'http://d.e', 'https://f.g']


@pytest.mark.parametrize('url, found', [
    ('https://www.youtube.com/watch?v=a&list=PL1', True), ('https://youtu.be/a?list=PL1', True),
    ('https://www.youtube.com/watch?v=a&list=RDa', False), ('https://www.youtube.com/playlist?list=PL1', False),
    ('https://notyoutube.com/watch?v=a&list=PL1', False), ('https://www.youtube.com/watch?v=a', False)])
def test_playlist_link(url, found):
    assert bool(app.playlist_link(url)) == found


@pytest.mark.parametrize('raw, heading', [
    ('ERROR: HTTP Error 403: Forbidden', 'Download Blocked'), ('ERROR: [x] a403b404: Video unavailable', 'Video Unavailable'),
    ('Could not copy Chrome cookie database', 'Browser Cookies Unavailable'), ('Failed to decrypt with DPAPI', 'Browser Cookies Unavailable'),
    ('Sign in to confirm your age', 'Login Required'), ('[Errno 28] No space left on device', 'Disk Full'),
    ('Unable to generate a limit', 'Download Failed'), ('HTTP Error 429: Too Many Requests', 'Too Many Requests'),
    ('This live stream has not ended yet.', 'Live Stream'), ('', 'Download Failed')])
def test_explain_error(raw, heading):
    assert app.explain_error(raw)[0] == heading


def test_estimates():
    info = dict(duration=100, formats=[dict(vcodec='avc1', acodec='none', height=720, url='x', filesize=1000),
                                       dict(vcodec='none', acodec='opus', abr=128, filesize=50)])
    assert app.estimate_size(info, 'Best') == 1050
    assert app.estimate_size(info, 'Best', 'Audio · MP3', '320') == 4_000_000
    assert app.estimate_size(info, 'Best', 'Audio · original') == 50


# ---------------------------------------------------------------- storage and translation
def test_damaged_settings_and_lists():
    folder = app.data_dir()
    (folder / 'settings.json').write_text('{"width": "wide", "cookies": 3, "language": "Klingon", "notify": false}', encoding='utf-8-sig')
    settings = app.load_settings()
    assert settings['width'] == 0 and settings['cookies'] == 'Off' and settings['notify'] is False
    assert settings['language'] in app.LANGUAGES
    (folder / 'library.json').write_text(json.dumps([{'title': 'ok', 'folder': 'C:/'}, {'title': 1}, 'x']))
    assert len(app.load_items('library.json', ('title', 'folder'))) == 1


def test_every_interface_text_has_a_dutch_translation():
    source = Path(app.__file__).read_text(encoding='utf-8')
    used = {t.encode().decode('unicode_escape').encode('latin-1').decode('utf-8') if '\\u' in t else t
            for t in re.findall(r"\btr\('((?:[^'\\]|\\.)*)'", source)}
    assert not sorted(t for t in used if t not in app.NL)


def test_translations_keep_placeholders():
    for english, dutch in app.NL.items():
        assert set(re.findall(r'{\w+}', english)) == set(re.findall(r'{\w+}', dutch)), english


def test_versions_match():
    text = (Path(app.__file__).parent / 'version_info.txt').read_text(encoding='utf-8')
    assert text.count(f"'{app.APP_VERSION}.0'") == 2
    assert f"filevers=({', '.join(app.APP_VERSION.split('.'))}, 0)" in text


# ---------------------------------------------------------------- yt-dlp updates
def test_update_fetches_matching_scripts(monkeypatch, tmp_path):
    import hashlib
    import io
    def release(name, version):
        blob = f'{name}{version}'.encode()
        return blob, dict(info=dict(version=version, requires_dist=['yt-dlp-ejs==9.9.0; extra == "default"']), urls=[dict(
            packagetype='bdist_wheel', filename=f'{name}-{version}-py3-none-any.whl', url=f'https://x/{name}', digests=dict(sha256=hashlib.sha256(blob).hexdigest()))])
    main, scripts = release('yt_dlp', '2099.1.1'), release('yt_dlp_ejs', '9.9.0')
    monkeypatch.setattr(app, 'YTDLP_DIR', tmp_path)
    monkeypatch.setattr(app, 'pypi_json', lambda name: {'yt-dlp': main, 'yt-dlp-ejs/9.9.0': scripts}[name][1])
    monkeypatch.setattr(app.urllib.request, 'urlopen', lambda req, timeout: io.BytesIO((scripts if 'ejs' in req.full_url else main)[0]))
    assert app.update_ytdlp() == ('updated', '2099.1.1')
    assert sorted(p.name.split('-')[0] for p in tmp_path.iterdir()) == ['yt_dlp', 'yt_dlp_ejs']
    main[1]['urls'][0]['digests']['sha256'] = 'wrong'
    (tmp_path / 'yt_dlp-2099.1.1-py3-none-any.whl').unlink()
    with pytest.raises(ValueError):
        app.update_ytdlp()


# ---------------------------------------------------------------- playlists, updates, installing
def test_only_chosen_playlist_items(site, tmp_path):
    info = app.read_source(f'{site}/feed.xml', app.DEFAULTS)
    assert [e['sd_index'] for e in info['entries']] == [1, 2, 3]
    job = dict(url=f'{site}/feed.xml', kind='Video · source quality', quality='Best', folder=str(tmp_path), title='x', playlist=True, items=[3])
    result = app.run_download(job, PLAIN, FFMPEG, lambda *e: None, lambda: None)
    assert (result['saved'], result['missing']) == (1, 0)
    assert [p.name[:2] for p in (tmp_path / 'My list').iterdir()] == ['03']


def test_two_downloads_at_once_never_share_a_file(site, tmp_path):
    jobs = [dict(url=f'{site}/clip.mp4?{n}', kind='Audio · MP3', quality='Best', folder=str(tmp_path), title='x', playlist=False) for n in range(3)]
    paths = []
    threads = [threading.Thread(target=lambda j=j: paths.append(app.run_download(j, PLAIN, FFMPEG, lambda *e: None, lambda: None)['path'])) for j in jobs]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(set(paths)) == 3 and all(streams(p)[1] == pytest.approx(6, abs=.3) for p in paths) and not app.RESERVED


@pytest.mark.parametrize('args, link', [
    (['sourcedrop:https%3A%2F%2Fa.b%2Fwatch%3Fv%3D1%26t%3D2'], 'https://a.b/watch?v=1&t=2'), (['SOURCEDROP:https://a.b/c'], 'https://a.b/c'),
    (['sourcedrop:file%3A%2F%2F%2FC%3A%2Fx'], None), (['sourcedrop:--uninstall'], None), (['--self-test', 'sourcedrop:https://a.b'], None), ([], None)])
def test_browser_links(args, link):
    assert app.link_from_args(args) == link


@pytest.fixture
def fake_release(tmp_path, monkeypatch):
    import hashlib
    import zipfile
    (tmp_path / 'web').mkdir()
    archive = tmp_path / 'web' / 'SourceDrop-v9.0.0-win64.zip'
    with zipfile.ZipFile(archive, 'w') as z:
        z.writestr('SourceDrop.exe', b'new program')
    Path(f'{archive}.sha256').write_text(hashlib.sha256(archive.read_bytes()).hexdigest() + '  ' + archive.name)
    exe = tmp_path / 'My SourceDrop.exe'
    exe.write_bytes(b'old program')
    monkeypatch.setattr(app.sys, 'executable', str(exe))
    state = {'version': '9.0.0', 'ok': True}

    class Started:
        def __init__(self, path, *args):
            Path(args[1]).write_text(json.dumps(state))

        def wait(self, timeout):
            return 0
    monkeypatch.setattr(app, 'start_exe', Started)
    return exe, ('v9.0.0', 'page', archive.as_uri(), Path(f'{archive}.sha256').as_uri()), state


def test_app_update_replaces_the_program(fake_release):
    exe, release, _ = fake_release
    seen = []
    new = app.download_app_update(release, seen.append)
    assert exe.read_bytes() == b'old program' and seen
    old = app.replace_exe(new, exe)
    assert exe.read_bytes() == b'new program' and old.read_bytes() == b'old program'
    assert sorted(p.name for p in exe.parent.glob('My*')) == ['My SourceDrop.exe', 'My SourceDrop.old.exe']


@pytest.mark.parametrize('broken', ['checksum', 'start', 'version'])
def test_a_bad_app_update_is_refused(fake_release, broken):
    exe, release, state = fake_release
    if broken == 'checksum':
        app.Path(exe.parent / 'web' / 'SourceDrop-v9.0.0-win64.zip.sha256').write_text('0' * 64)
    state.update({'start': {'ok': False}, 'version': {'version': '8.0.0'}}.get(broken, {}))
    with pytest.raises(ValueError):
        app.download_app_update(release, lambda pct: None)
    assert [p.name for p in exe.parent.glob('My*')] == [exe.name]


def test_release_files_are_found(monkeypatch):
    import io
    assets = [{'name': n, 'browser_download_url': 'u/' + n} for n in ('SourceDrop-v9-Setup.exe', 'SourceDrop-v9-win64.zip', 'SourceDrop-v9-win64.zip.sha256')]
    for files, expected in ((assets, ('u/SourceDrop-v9-win64.zip', 'u/SourceDrop-v9-win64.zip.sha256')), (assets[:2], (None, None))):
        monkeypatch.setattr(app.urllib.request, 'urlopen', lambda *a, **k: io.BytesIO(json.dumps({'tag_name': 'v9', 'assets': files}).encode()))
        assert app.fetch_latest_release()[2:] == expected


def test_install_and_uninstall(tmp_path, monkeypatch):
    import winreg
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    monkeypatch.setenv('APPDATA', str(tmp_path / 'roaming'))
    monkeypatch.setattr(app, 'UNINSTALL_KEY', r'Software\SourceDropTest\Uninstall')
    monkeypatch.setattr(app, 'PROTOCOL_KEY', r'Software\SourceDropTest\Protocol')
    exe = tmp_path / 'download.exe'
    exe.write_bytes(b'program')
    monkeypatch.setattr(app.sys, 'executable', str(exe))
    try:
        for _ in range(2):  # installing over an existing copy works too
            assert app.install_app() == str(app.install_path())
        assert app.install_path().read_bytes() == b'program' and app.shortcut_path().exists()
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, app.PROTOCOL_KEY + r'\shell\open\command') as key:
            assert winreg.QueryValue(key, None) == f'"{app.install_path()}" "%1"'
        app.uninstall_app()
        end = time.time() + 20
        while app.install_path().parent.exists() and time.time() < end:
            time.sleep(.2)
        assert not app.install_path().parent.exists() and not app.shortcut_path().exists()
        for name in (app.PROTOCOL_KEY, app.UNINSTALL_KEY):
            with pytest.raises(FileNotFoundError):
                winreg.OpenKey(winreg.HKEY_CURRENT_USER, name)
    finally:
        app.delete_key(r'Software\SourceDropTest')


def test_everything_is_translated():
    source = Path(app.__file__).read_text(encoding='utf-8')
    used = set(re.findall(r"\btr\('((?:[^'\\]|\\.)*)'", source))
    same = {'Status: {n} links added to the queue'} - used
    assert not [text for text in used - same if text not in app.NL]
