import subprocess
import sys
from threading import get_ident
from types import SimpleNamespace

from app.adapters import doc_converter as converter
from app.core.sniffer import DocumentError
import pytest


def test_com_tries_only_new_workers_in_order_and_shows_manual_fallback(tmp_path, monkeypatch):
    source, target = tmp_path / "private.doc", tmp_path / "private.docx"
    source.write_bytes(b"fixture")
    attempts = []
    monkeypatch.setattr(converter.sys, "platform", "win32")
    monkeypatch.setattr(converter.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)

    def failed(arguments, *, timeout, **kwargs):
        attempts.append(arguments[-3])
        assert arguments[-2:] == [str(source), str(target)]
        assert timeout <= converter.ATTEMPT_TIMEOUT and timeout > 0
        if len(attempts) == 1:
            target.write_bytes(b"partial")
            raise subprocess.TimeoutExpired(arguments, timeout)
        assert not target.exists()
        return SimpleNamespace(returncode=1)

    monkeypatch.setattr(converter.subprocess, "run", failed)
    with pytest.raises(DocumentError, match="转换超时.*另存为 .docx"):
        converter.convert_doc(source, target)
    assert attempts == list(converter.PROGRAMS)
    assert not target.exists()


def test_com_initialization_is_paired_in_worker_thread(monkeypatch, tmp_path):
    parent = get_ident()
    events = []
    monkeypatch.setattr(converter.sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "pythoncom", SimpleNamespace(
        CoInitialize=lambda: events.append(("init", get_ident())),
        CoUninitialize=lambda: events.append(("uninit", get_ident())),
    ))
    monkeypatch.setitem(sys.modules, "win32process", SimpleNamespace(EnumProcesses=lambda: [1234]))

    def no_server(program):
        assert program == converter.PROGRAMS[0]
        assert get_ident() != parent
        raise OSError("COM server unavailable")

    monkeypatch.setitem(sys.modules, "win32com.client", SimpleNamespace(DispatchEx=no_server))
    assert converter.worker_main([converter.PROGRAMS[0], str(tmp_path / "legacy.doc"),
                                  str(tmp_path / "legacy.docx")]) == 1
    assert len(events) == 2
    assert events[0][0] == "init" and events[1] == ("uninit", events[0][1])
    assert events[0][1] != parent


def test_unowned_application_is_never_quit_or_opened(monkeypatch, tmp_path):
    events = []
    application = SimpleNamespace(Quit=lambda **kwargs: events.append("quit"))
    monkeypatch.setitem(sys.modules, "pythoncom", SimpleNamespace(
        CoInitialize=lambda: None, CoUninitialize=lambda: None,
    ))
    monkeypatch.setitem(sys.modules, "win32process", SimpleNamespace(EnumProcesses=lambda: [42]))
    monkeypatch.setitem(sys.modules, "win32com.client", SimpleNamespace(DispatchEx=lambda _: application))

    def refuse(*_):
        raise RuntimeError("Pre-existing process")

    monkeypatch.setattr(converter, "_owned_job", refuse)
    assert not converter._convert_in_apartment(converter.PROGRAMS[0], tmp_path / "a.doc", tmp_path / "a.docx")
    assert not events
