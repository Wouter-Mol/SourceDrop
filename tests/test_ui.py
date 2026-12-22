"""Drives the real window (kept off-screen) against the local test site."""
import re
import time
import tkinter as tk
from pathlib import Path

import pytest

from test_app import app, site  # noqa: F401  (site is a fixture; importing test_app also sets a safe APPDATA)


class Driver:
    def __init__(self, root, ui, folder, problems):
        self.root, self.ui, self.folder, self.problems = root, ui, folder, problems

    def until(self, condition, seconds=30):
        end = time.time() + seconds
        while not condition():
            assert time.time() < end, f'timed out; status: {self.ui.status.get()}'
            self.root.update()
            time.sleep(.01)
        for _ in range(3):
            self.root.update()

    def dialogs(self):
        return [w for w in self.root.winfo_children() if isinstance(w, app.Dialog)]

    def close_dialogs(self):
        titles = [d.title() for d in self.dialogs()]
        for d in self.dialogs():
            d.close()
        return titles

    def analyze(self, url):
        self.ui.url.set(url)
        self.ui.inspect()
        self.until(lambda: not self.ui.analyzing)

    def idle(self):
        self.until(lambda: not self.ui.downloading)

    def files(self):
        return sorted(p.name for p in self.folder.iterdir())


def new_window():
    """Opening many windows in one process sometimes makes Tcl fail to read its own files on Windows, so try again."""
    for attempt in range(5):
        try:
            return app.AppWindow()
        except tk.TclError:
            if attempt == 4:
                raise
            time.sleep(1)


def make(tmp_path, monkeypatch, **settings):
    for old in app.data_dir().glob('*.json'):
        old.unlink()
    app.save_json('settings.json', dict(folder=str(tmp_path), language='English', auto_update=False, notify=False,
                                        open_after=False, embed_meta=False, **settings))
    problems = []
    monkeypatch.setattr(app, 'log_error', lambda *exc: problems.append(exc))
    root = new_window()
    root.report_callback_exception = lambda *exc: problems.append(exc)
    ui = app.App(root)
    root.geometry('+4000+4000')
    root.update()
    return Driver(root, ui, tmp_path, problems)


@pytest.fixture
def win(tmp_path, monkeypatch):
    driver = make(tmp_path, monkeypatch)
    yield driver
    try:
        driver.ui.quit()
    except tk.TclError:
        pass
    assert not driver.problems, driver.problems


def test_analyze_download_and_library(win, site):  # noqa: F811
    win.analyze(f'{site}/clip.mp4')
    assert win.ui.info and win.ui.title_label.cget('text') == 'clip'
    win.ui.download()
    win.idle()
    assert len(win.files()) == 1 and win.ui.library[0]['title'] == 'clip'
    win.ui.download()  # the same link again asks first
    assert win.close_dialogs() == ['Already Downloaded'] and not win.ui.downloading
    win.ui.set_kind('Audio · MP3')  # another format does not ask
    win.ui.download()
    win.idle()
    assert not win.dialogs() and len(win.files()) == 2
    win.ui.show('Downloads & Library')
    win.ui.search.set('nothing like this')
    win.until(lambda: win.ui.search_timer is None)
    win.ui.forget(win.ui.library[0])
    assert len(win.ui.library) == 1 and len(win.files()) == 2


def test_analyze_error_shows_dialog(win, site):  # noqa: F811
    win.analyze(f'{site}/missing.mp4')
    assert win.close_dialogs() == ['Video Unavailable'] and win.ui.info is None
    win.ui.url.set('not a link')
    win.ui.inspect()
    assert win.close_dialogs() == ['Invalid Link']


def test_queue_continues_after_a_failure(win, site):  # noqa: F811
    win.ui.handle_text(f'{site}/clip.mp4\n{site}/missing.mp4\n{site}/clip.webm')
    assert win.ui.current_page == 'Batch Queue' and len(win.ui.jobs) == 3
    win.ui.start_queue()
    win.idle()
    assert [j['state'] for j in win.ui.jobs] == ['failed'] and len(win.files()) == 2
    assert not win.dialogs() and win.ui.status.get() == 'Status: Finished  •  2 saved, 1 failed'


def test_single_queued_failure_is_marked(win, site):  # noqa: F811
    win.ui.queue_urls([f'{site}/missing.mp4'])
    win.ui.start_queue()
    win.idle()
    assert win.ui.jobs[0]['state'] == 'failed' and not win.dialogs()


def test_queued_playlist_gets_its_own_folder(win, site):  # noqa: F811
    win.ui.queue_urls([f'{site}/feed.xml'])
    win.ui.start_queue()
    win.idle()
    assert win.files() == ['My list'] and '1 not available' in win.ui.status.get()


def test_add_while_downloading_and_removed_links_are_skipped(win, site):  # noqa: F811
    win.ui.queue_urls([f'{site}/clip.mp4?slow', f'{site}/song.mp3?slow'])
    win.ui.start_queue()
    win.ui.toggle_pause()
    win.ui.remove_job(win.ui.jobs[1])
    win.ui.url.set(f'{site}/clip.webm')
    win.ui.download()
    assert len(win.ui.jobs) == 2
    win.ui.toggle_pause()
    win.idle()
    assert win.files() == ['clip [clip].mp4', 'clip [clip].webm'] and not win.ui.jobs


def test_downloads_run_at_the_same_time(win, site):  # noqa: F811
    win.ui.queue_urls([f'{site}/clip.mp4?slow{n}' for n in range(3)] + [f'{site}/clip.mp4?slow0'])
    win.ui.start_queue()
    assert [j['state'] for j in win.ui.jobs] == ['downloading', 'downloading', 'waiting', 'waiting']
    kept = win.ui.jobs[1]
    win.ui.remove_job(win.ui.jobs[0])  # stops only this one; the next takes its place
    win.until(lambda: len(win.ui.running) == 2 and win.ui.jobs[1]['state'] == 'downloading')
    assert kept['state'] == 'downloading'
    win.idle()
    assert len(win.files()) == 3 and not win.ui.jobs and not win.ui.running
    assert win.ui.status.get() == 'Status: Finished  •  3 saved, 0 failed'


def test_one_at_a_time_when_chosen(win, site):  # noqa: F811
    win.ui.shown['parallel'].set('1')
    win.ui.queue_urls([f'{site}/clip.mp4', f'{site}/clip.webm'])
    win.ui.start_queue()
    most = []
    win.until(lambda: most.append(len(win.ui.running)) or not win.ui.downloading)
    assert max(most) == 1 and len(win.files()) == 2


def test_speed_limit_is_shared(win, site, monkeypatch):  # noqa: F811
    limits = []
    monkeypatch.setattr(app, 'run_download', lambda job, prefs, *a: limits.append(prefs['limit']) or dict(title='x', path=job['folder'], saved=1, missing=0))
    win.ui.str_vars['limit'].set('5,0')
    win.ui.queue_urls([f'{site}/clip.mp4', f'{site}/clip.webm'])
    win.ui.start_queue()
    win.idle()
    assert limits == ['2.5', '2.5']


def test_choose_playlist_items(win, site):  # noqa: F811
    win.analyze(f'{site}/feed.xml')
    win.ui.choose_items()
    picker = next(w for w in win.root.winfo_children() if isinstance(w, app.PlaylistPicker))
    picker.set_all(False)
    picker.apply()  # nothing chosen, so it stays open
    picker.toggle(2)
    picker.apply()
    assert win.ui.items == [3] and win.ui.current_job()['items'] == [3]
    win.ui.download()
    win.idle()
    assert [p.name[:2] for p in (win.folder / 'My list').iterdir()] == ['03']
    win.ui.download_again(win.ui.library[0])
    win.until(lambda: not win.ui.analyzing)
    assert win.ui.items == [3]
    win.ui.url.set(f'{site}/clip.mp4')
    assert win.ui.items is None


def test_browser_link_is_filled_in_but_not_started(win, site):  # noqa: F811
    (app.data_dir() / 'open-1.txt').write_text(f'{site}/clip.mp4')
    win.until(lambda: win.ui.url.get() == f'{site}/clip.mp4')
    assert not win.ui.analyzing and not win.ui.downloading and not list(app.data_dir().glob('open-*'))


def test_app_update_dialogs(win, monkeypatch):
    release = ('v99.0.0', 'page', 'zip', 'sum')
    opened = []
    monkeypatch.setattr(app.webbrowser, 'open', opened.append)
    win.ui.update_app(release)  # run from source: only the page
    assert opened == ['page']
    monkeypatch.setattr(app, 'packaged', lambda: True)

    def broken(release, progress):
        progress(50)
        raise ValueError('nope')
    monkeypatch.setattr(app, 'download_app_update', broken)
    win.ui.update_app(release)
    win.until(lambda: win.dialogs())
    assert win.close_dialogs() == ['Update failed'] and not win.ui.updating_app
    monkeypatch.setattr(app, 'download_app_update', lambda release, progress: 'new.exe')
    win.ui.update_app(release)
    win.until(lambda: win.dialogs())
    assert win.close_dialogs() == ['Update ready'] and win.ui.ready_update == 'new.exe'


def test_cancel_keeps_the_queue(win, site):  # noqa: F811
    win.ui.queue_urls([f'{site}/clip.mp4?slow', f'{site}/clip.webm?slow'])
    win.ui.start_queue()
    win.ui.toggle_pause()
    win.ui.cancel_download()
    win.idle()
    assert [j['state'] for j in win.ui.jobs] == ['waiting'] * 2 and not win.files()
    assert win.ui.status.get() == 'Status: Download cancelled.'
    win.ui.start_queue()
    win.idle()
    assert len(win.files()) == 2


def test_closing_keeps_queue_and_settings(tmp_path, monkeypatch, site):  # noqa: F811
    first = make(tmp_path, monkeypatch)
    first.ui.queue_urls([f'{site}/clip.mp4'])
    first.ui.set_kind('Audio · FLAC')
    first.ui.str_vars['limit'].set('nonsense')
    first.ui.quit()
    saved = app.load_settings()
    assert saved['last_format'] == 'Audio · FLAC' and saved['limit'] == ''
    monkeypatch.setattr(app, 'load_settings', lambda: saved)
    root = new_window()
    second = app.App(root)
    root.update()
    assert [j['url'] for j in second.jobs] == [f'{site}/clip.mp4'] and second.kind() == 'Audio · FLAC'
    second.quit()
    assert not first.problems


def test_trim_is_checked(win, site):  # noqa: F811
    win.analyze(f'{site}/clip.mp4')
    for start, end in (('5', '3'), ('abc', ''), ('', '1:-2')):
        win.ui.trim_start.set(start)
        win.ui.trim_end.set(end)
        win.ui.download()
        assert win.close_dialogs() == ['Invalid Time']


def test_a_broken_event_does_not_stop_the_window(win):
    win.ui.events.put(('info', 'nonsense'))
    win.ui.events.put(('stage', ('start', '', {'state': 'done'})))
    win.until(lambda: win.ui.status.get() == 'Status: Downloading…')
    assert len(win.problems) == 1
    win.problems.clear()
    win.ui.analyzing = False


@pytest.mark.parametrize('language', ['English', 'Nederlands'])
def test_all_pages_and_formats(tmp_path, monkeypatch, language):
    win = make(tmp_path, monkeypatch)
    win.ui.shown['language'].set(language)
    win.ui.quit()
    settings = app.load_settings()
    assert settings['language'] == language
    monkeypatch.setattr(app, 'load_settings', lambda: settings)
    root = new_window()
    ui = app.App(root)
    for page in ui.pages:
        ui.show(page)
        root.update()
    for kind in [*app.VIDEO_FORMATS.values(), *app.AUDIO_FORMATS.values()]:
        ui.set_kind(kind)
        assert ui.kind() == kind
    ui.on_new_version(('v99.0.0', 'https://example.com'))
    assert re.search('99', ui.version_label.cget('text'))
    ui.quit()
    monkeypatch.setattr(app, 'CURRENT_LANG', 'English')
    assert not win.problems
    assert Path(app.data_dir() / 'settings.json').exists()
