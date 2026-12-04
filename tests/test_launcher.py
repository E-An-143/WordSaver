from contextlib import contextmanager
from pathlib import Path
import sys
from threading import Event
from types import SimpleNamespace

import pytest

from app import launcher
from app.api.jobs import JobStore


@pytest.mark.parametrize("renderer", ["mshtml", "unavailable"])
def test_launcher_falls_back_to_default_browser(monkeypatch, renderer):
    origin = "http://127.0.0.1:9234"
    application, exit_event = object(), Event()
    opened = []

    @contextmanager
    def server():
        yield origin, application, exit_event

    def missing_runtime():
        raise RuntimeError("Unable to initialize WebView2")

    def create_window(*args, **kwargs):
        if renderer == "mshtml":
            pytest.fail("The legacy IE engine must not be selected.")
        missing_runtime()

    monkeypatch.setattr(launcher.sys, "platform", "win32")
    monkeypatch.setattr(launcher, "loopback_server", server)
    monkeypatch.setattr(launcher, "open_browser", lambda *args: opened.append(args))
    monkeypatch.setitem(sys.modules, "webview", SimpleNamespace(create_window=create_window, settings={}))
    monkeypatch.setitem(sys.modules, "webview.platforms", SimpleNamespace(
        winforms=SimpleNamespace(renderer="mshtml" if renderer == "mshtml" else "edgechromium"),
    ))
    assert launcher.main([]) == 0
    assert opened == [(origin, application, exit_event)]


def test_locked_webview_cache_does_not_block_job_cleanup(monkeypatch, tmp_path):
    jobs = JobStore(tmp_path)
    draft = jobs.root / "draft.docx"
    draft.write_bytes(b"staged document")
    profile = tmp_path / "webview-profile"
    locked_cache = profile / "cache"
    app = SimpleNamespace(state=SimpleNamespace(jobs=jobs, frontend_ready=Event()))

    @contextmanager
    def runtime_cache(*, prefix, ignore_cleanup_errors):
        assert prefix.startswith("docxwash-webview")
        profile.mkdir()
        try:
            yield str(profile)
        finally:
            if not ignore_cleanup_errors:
                raise PermissionError("WebView2 still holds a cache handle")

    def start(*, gui, private_mode, storage_path):
        assert gui == "edgechromium" and private_mode
        assert Path(storage_path) == profile
        assert not profile.is_relative_to(jobs.root)
        locked_cache.write_bytes(b"browser runtime cache")

    monkeypatch.setattr(launcher.sys, "platform", "win32")
    monkeypatch.setattr(launcher, "TemporaryDirectory", runtime_cache, raising=False)
    monkeypatch.setitem(sys.modules, "webview", SimpleNamespace(
        create_window=lambda *args, **kwargs: object(), start=start, settings={},
    ))
    monkeypatch.setitem(sys.modules, "webview.platforms", SimpleNamespace(
        winforms=SimpleNamespace(renderer="edgechromium"),
    ))
    try:
        assert launcher.open_desktop("http://127.0.0.1:9234", app, Event())
    finally:
        jobs.close()
    assert not jobs.root.exists()
    assert locked_cache.exists()
