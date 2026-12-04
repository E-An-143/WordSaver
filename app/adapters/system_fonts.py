"""List font families available to the current Windows user."""

import sys

ANSI_CHARSET = 0
GB2312_CHARSET = 134
CHINESEBIG5_CHARSET = 136


def installed_font_families() -> dict[str, str]:
    if sys.platform != "win32":
        return {}

    import win32gui
    from pywintypes import error

    families = {}

    def collect(font, _metrics, _kind, _param):
        name = font.lfFaceName.strip()
        if name and not name.startswith("@"):
            families.setdefault(name.casefold(), name)
        return 1

    try:
        screen = win32gui.GetDC(0)
        try:
            win32gui.EnumFontFamilies(screen, None, collect)
        finally:
            win32gui.ReleaseDC(0, screen)
    except error:
        return {}
    return families


def preferred_font_families() -> tuple[set[str], set[str]]:
    """Return the Windows font family keys preferred for Chinese and Western text."""
    if sys.platform != "win32":
        return set(), set()

    from ctypes import POINTER, Structure, WinDLL, WINFUNCTYPE, byref, c_int, wintypes

    import win32gui
    from pywintypes import error

    class LogFont(Structure):
        _fields_ = [
            ("lfHeight", wintypes.LONG),
            ("lfWidth", wintypes.LONG),
            ("lfEscapement", wintypes.LONG),
            ("lfOrientation", wintypes.LONG),
            ("lfWeight", wintypes.LONG),
            ("lfItalic", wintypes.BYTE),
            ("lfUnderline", wintypes.BYTE),
            ("lfStrikeOut", wintypes.BYTE),
            ("lfCharSet", wintypes.BYTE),
            ("lfOutPrecision", wintypes.BYTE),
            ("lfClipPrecision", wintypes.BYTE),
            ("lfQuality", wintypes.BYTE),
            ("lfPitchAndFamily", wintypes.BYTE),
            ("lfFaceName", wintypes.WCHAR * 32),
        ]

    # The enumeration callback receives an ENUMLOGFONTEXW beginning with a LOGFONTW.
    callback_type = WINFUNCTYPE(c_int, POINTER(LogFont), wintypes.LPVOID, wintypes.DWORD, wintypes.LPARAM)
    names = {charset: set() for charset in (ANSI_CHARSET, GB2312_CHARSET, CHINESEBIG5_CHARSET)}

    @callback_type
    def collect(font, _metrics, _kind, charset):
        name = font.contents.lfFaceName.strip()
        if name and not name.startswith("@"):
            names[charset].add(name.casefold())
        return 1

    try:
        enumerate_fonts = WinDLL("gdi32").EnumFontFamiliesExW
        enumerate_fonts.argtypes = (wintypes.HDC, POINTER(LogFont), callback_type, wintypes.LPARAM, wintypes.DWORD)
        enumerate_fonts.restype = c_int
        screen = win32gui.GetDC(0)
        try:
            for charset in names:
                criteria = LogFont(lfCharSet=charset)
                enumerate_fonts(screen, byref(criteria), collect, charset, 0)
        finally:
            win32gui.ReleaseDC(0, screen)
    except (OSError, error):
        return set(), set()

    chinese = names[GB2312_CHARSET] | names[CHINESEBIG5_CHARSET]
    western = names[ANSI_CHARSET] - chinese
    return chinese, western
