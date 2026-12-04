"""Start the offline application in a native window or the system browser."""

import argparse
from contextlib import contextmanager, suppress
import socket
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, sleep
import webbrowser

import uvicorn

from app.adapters.doc_converter import worker_main
from app.main import create_app

WEBVIEW_START_TIMEOUT = 16
BROWSER_IDLE_TIMEOUT = 300
APP_TITLE = "Word 格式整理"


@contextmanager
def loopback_server():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
        exit_event = Event()

        def request_exit():
            exit_event.set()
            server.should_exit = True

        app = create_app(origin=origin, request_exit=request_exit)
        config = uvicorn.Config(
            app, log_level="warning", log_config=None, access_log=False, proxy_headers=False,
            server_header=False, lifespan="on", loop="asyncio", http="h11", ws="none",
        )
        server = uvicorn.Server(config)
        thread = Thread(target=server.run, kwargs={"sockets": [listener]},
                        name="docxwash-local-http", daemon=True)
        thread.start()
        try:
            deadline = monotonic() + 10
            while not server.started and thread.is_alive() and monotonic() < deadline:
                sleep(0.035)
            if not server.started:
                raise RuntimeError("本机服务启动失败。")
            yield origin, app, exit_event
        finally:
            request_exit()
            thread.join(None if server.started else 1)


def open_desktop(origin, app, exit_event) -> bool:
    if sys.platform != "win32":
        return False
    try:
        import webview
        from webview.platforms import winforms

        if winforms.renderer != "edgechromium":
            return False
        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
        webview.settings["ALLOW_FILE_URLS"] = False
        window = webview.create_window(
            APP_TITLE, origin, width=1200, height=850, min_size=(440, 570),
            background_color="#F5F5F7", text_select=True,
        )
        finished, failed = Event(), Event()

        def watchdog():
            deadline = monotonic() + WEBVIEW_START_TIMEOUT
            while not finished.wait(0.2):
                if exit_event.is_set():
                    with suppress(Exception):
                        window.destroy()
                    return
                if not app.state.frontend_ready.is_set() and monotonic() >= deadline:
                    failed.set()
                    with suppress(Exception):
                        window.destroy()
                    return

        thread = Thread(target=watchdog, name="docxwash-webview-watch", daemon=True)
        # WebView2 may still have open cache handles when its window closes.
        with TemporaryDirectory(prefix="docxwash-webview-", ignore_cleanup_errors=True) as profile:
            thread.start()
            try:
                webview.start(gui="edgechromium", private_mode=True, storage_path=profile)
            finally:
                finished.set()
        return not failed.is_set()
    except Exception:
        return False


def open_browser(origin, app, exit_event):
    if not webbrowser.open(origin, new=1):
        _show_message(f"请在本机浏览器中打开 {origin}。")
    while not exit_event.wait(0.5):
        if monotonic() - app.state.last_seen >= BROWSER_IDLE_TIMEOUT:
            return


def _show_message(message):
    if sys.stderr is not None:
        print(message, file=sys.stderr, flush=True)
    elif sys.platform == "win32":
        from ctypes import windll

        windll.user32.MessageBoxW(None, message, APP_TITLE, 0)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "--convert-doc-worker":
        return worker_main(argv[1:])
    parser = argparse.ArgumentParser(description=APP_TITLE)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--serve", action="store_true", help="仅启动本机服务")
    mode.add_argument("--browser", action="store_true", help="在默认浏览器中打开")
    args = parser.parse_args(argv)
    try:
        with loopback_server() as (origin, app, exit_event):
            if sys.stdout is not None:
                print(f"DocxWash  {origin}", flush=True)
            if args.serve:
                while not exit_event.wait(0.5):
                    pass
            elif args.browser or not open_desktop(origin, app, exit_event):
                if not exit_event.is_set():
                    open_browser(origin, app, exit_event)
    except KeyboardInterrupt:
        return 0
    except (OSError, RuntimeError) as exc:
        _show_message(str(exc) if sys.stderr is not None else "无法启动应用，请重新打开。")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
