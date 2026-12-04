"""Δικό μας AppUserModelID στα Windows (απόφαση χρήστη 4/12/2026).

Χωρίς αυτό τα Windows ομαδοποιούν το παράθυρο κάτω από το python.exe/pythonw.exe και η
γραμμή εργασιών δείχνει το εικονίδιο της Python αντί για το εικονίδιο της εφαρμογής.
Καλείται πριν ανοίξει το πρώτο παράθυρο. Εκτός Windows δεν κάνει τίποτα.
"""
from __future__ import annotations

import sys

MANAGER = "SchoolIntercom.Manager"
CLIENT = "SchoolIntercom.Client"


def set_app_id(app_id: str) -> bool:
    """True αν ορίστηκε (μόνο Windows)."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        result = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            ctypes.c_wchar_p(app_id))
    except (AttributeError, OSError):
        return False
    return result == 0


def current_app_id() -> str | None:
    """Το AppUserModelID της διεργασίας (για τις δοκιμές)· None εκτός Windows ή αν δεν ορίστηκε."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        value = ctypes.c_wchar_p()
        shell32 = ctypes.windll.shell32
        if shell32.GetCurrentProcessExplicitAppUserModelID(ctypes.byref(value)) != 0:
            return None
        text = value.value
        ctypes.windll.ole32.CoTaskMemFree(ctypes.cast(value, wintypes.LPVOID))
        return text
    except (AttributeError, OSError):
        return None
