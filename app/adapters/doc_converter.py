"""Legacy Word conversion in a killable Windows worker and owned Office job."""

from contextlib import suppress
from pathlib import Path
import subprocess
import sys
from threading import Thread
from time import monotonic
from uuid import uuid4

from app.core.sniffer import DocumentError, FileKind, RESAVE_DOCX_TIP, sniff

PROGRAMS = ("Word.Application", "KWPS.Application", "Kwps.Application", "WPS.Application")
ATTEMPT_TIMEOUT = 12
TOTAL_TIMEOUT = 28


def _command(program, source, target):
    worker = [program, str(source), str(target)]
    if getattr(sys, "frozen", False):
        return [sys.executable, "--convert-doc-worker", *worker]
    return [sys.executable, "-m", "app.adapters.doc_converter", *worker]


def convert_doc(source: Path, target: Path) -> Path:
    """Convert a private sandbox copy. Never pass the original user path to Office."""
    if sys.platform != "win32":
        raise DocumentError("转换旧版 Word 文档需要 Windows 版 Word 或 WPS。" + RESAVE_DOCX_TIP)
    source, target = source.resolve(), target.resolve()
    if source == target or target.exists() or source.parent != target.parent:
        raise ValueError("COM 转换需要同一任务目录中的私有 .doc 与新目标。")
    if source.suffix.lower() != ".doc" or target.suffix.lower() != ".docx":
        raise ValueError("COM 转换需要 .doc 输入和 .docx 目标。")

    deadline = monotonic() + TOTAL_TIMEOUT
    timed_out = False
    for program in PROGRAMS:
        remaining = deadline - monotonic()
        if remaining <= 0:
            break
        try:
            result = subprocess.run(
                _command(program, source, target),
                cwd=source.parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2],
                timeout=min(ATTEMPT_TIMEOUT, remaining),
                creationflags=subprocess.CREATE_NO_WINDOW,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                check=False,
            )
            if result.returncode == 0 and target.is_file() and sniff(target) == FileKind.DOCX:
                return target
        except subprocess.TimeoutExpired:
            timed_out = True
        except (OSError, DocumentError):
            pass
        target.unlink(missing_ok=True)
    reason = "旧版 Word 文档转换超时。" if timed_out else "无法将旧版 Word 文档转换为 .docx。"
    raise DocumentError(reason + RESAVE_DOCX_TIP)


def _owned_job(application, existing, program):
    """Tie the exact automation window to a new process before using Quit."""
    import win32api
    import win32con
    import win32gui
    import win32job
    import win32process

    if application.Visible or application.Documents.Count:
        raise RuntimeError("The automation instance is already in use.")
    handle = 0
    with suppress(Exception):
        handle = int(application.Hwnd)
    caption = None
    try:
        if not handle:
            # Word can expose only Window.Hwnd when a document is open. The
            # caption round-trip identifies its hidden, empty automation window.
            caption = application.Caption
            marker = "DocxWash " + uuid4().hex
            application.Caption = marker
            matches = []

            def find_window(hwnd, _):
                if marker in win32gui.GetWindowText(hwnd):
                    matches.append(hwnd)

            win32gui.EnumWindows(find_window, None)
            if len(matches) != 1:
                raise RuntimeError("Unable to identify a unique automation window.")
            handle = matches[0]

        _, pid = win32process.GetWindowThreadProcessId(handle)
        if not pid or pid in existing:
            raise RuntimeError("The automation process existed before DispatchEx.")

        access = (win32con.PROCESS_TERMINATE | win32con.PROCESS_SET_QUOTA |
                  win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ)
        process = win32api.OpenProcess(access, False, pid)
        try:
            executable = Path(win32process.GetModuleFileNameEx(process, 0)).name.casefold()
            expected = {"winword.exe"} if program == PROGRAMS[0] else {"wps.exe", "kwps.exe"}
            if executable not in expected:
                raise RuntimeError("Unexpected automation executable.")
            job = None
            try:
                job = win32job.CreateJobObject(None, "Local\\DocxWash-" + uuid4().hex)
                info_class = win32job.JobObjectExtendedLimitInformation
                limits = win32job.QueryInformationJobObject(job, info_class)
                limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                win32job.SetInformationJobObject(job, info_class, limits)
                win32job.AssignProcessToJobObject(job, process)
                return job
            except BaseException:
                if job is not None:
                    job.Close()
                with suppress(Exception):
                    if not application.Visible and not application.Documents.Count:
                        application.Quit(SaveChanges=0)
                raise
        finally:
            process.Close()
    finally:
        if caption is not None:
            with suppress(Exception):
                application.Caption = caption


def _convert_in_apartment(program, source, target) -> bool:
    import pythoncom
    import win32process
    from win32com.client import DispatchEx

    application = document = job = options = old_update = old_security = None
    pythoncom.CoInitialize()
    try:
        existing = set(win32process.EnumProcesses())
        application = DispatchEx(program)
        job = _owned_job(application, existing, program)
        application.Visible = False
        application.DisplayAlerts = 0
        old_security = application.AutomationSecurity
        application.AutomationSecurity = 3  # msoAutomationSecurityForceDisable
        if int(application.AutomationSecurity) != 3:
            return False
        options = application.Options
        old_update = options.UpdateLinksAtOpen
        options.UpdateLinksAtOpen = False
        if options.UpdateLinksAtOpen:
            return False

        document = application.Documents.Open(
            FileName=str(source), ConfirmConversions=False, ReadOnly=True,
            AddToRecentFiles=False, Visible=False, OpenAndRepair=False, NoEncodingDialog=True,
        )
        try:
            save = document.SaveAs2
        except AttributeError:
            save = document.SaveAs
        save(FileName=str(target), FileFormat=16, AddToRecentFiles=False)
        return target.is_file()
    except Exception:
        return False
    finally:
        if document is not None:
            with suppress(Exception):
                document.Close(SaveChanges=0)
        if job is not None:
            if old_update is not None:
                with suppress(Exception):
                    options.UpdateLinksAtOpen = old_update
            if old_security is not None:
                with suppress(Exception):
                    application.AutomationSecurity = old_security
            with suppress(Exception):
                application.Quit(SaveChanges=0)
            job.Close()
        document = options = application = None
        pythoncom.CoUninitialize()


def worker_main(arguments) -> int:
    if sys.platform != "win32" or len(arguments) != 3 or arguments[0] not in PROGRAMS:
        return 2
    program, source, target = arguments
    result = []

    def run():
        result.append(_convert_in_apartment(program, Path(source), Path(target)))

    thread = Thread(target=run, name="docxwash-com-sta")
    thread.start()
    thread.join()
    return 0 if result and result[0] else 1


if __name__ == "__main__":
    raise SystemExit(worker_main(sys.argv[1:]))
