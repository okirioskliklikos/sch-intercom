"""Διάγνωση: «Φάσμα» (OpenGL) μαύρο μέσα στο παράθυρο σεναρίου (Windows, 9/12/2026).

Στο scenarios_live_test, όταν η ζωντανή ανακοίνωση μπαίνει αριστερά στο παράθυρο σεναρίου, η
περιοχή του «Φάσματος» φάνηκε μαύρη. Η δοκιμή ανοίγει πραγματικά παράθυρα στην οθόνη και
φωτογραφίζει τα πραγματικά pixels (``QScreen.grabWindow``) σε κάθε συνδυασμό:

- μόνο του το παράθυρο ανακοίνωσης (σημείο αναφοράς),
- μέσα στο παράθυρο σεναρίου με / χωρίς fade (διαφάνεια παραθύρου),
- με «Φάσμα» που δημιουργείται εκεί / που μεταφέρεται από το δικό του παράθυρο.

PASS = η περιοχή δεν είναι μαύρη. Χωρίς οθόνη ή χωρίς OpenGL: SKIP. Μην πατάτε τίποτα.

    python tools/spectrum_embed_live_test.py
"""
from __future__ import annotations

import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

#: Μαύρο pixel: όλα τα κανάλια κάτω από αυτό· μαύρη περιοχή: πάνω από BLACK_SHARE.
DARK = 32
BLACK_SHARE = 0.5
SETTLE = 1.5            # s μετά την εμφάνιση (fade 300 ms + μερικά καρέ)


def black_share(image) -> float:
    image = image.convertToFormat(image.Format.Format_RGB32)
    width, height = image.width(), image.height()
    if width == 0 or height == 0:
        return 1.0
    step = max(1, min(width, height) // 40)
    dark = total = 0
    for y in range(0, height, step):
        for x in range(0, width, step):
            color = image.pixelColor(x, y)
            total += 1
            if color.red() < DARK and color.green() < DARK and color.blue() < DARK:
                dark += 1
    return dark / total if total else 1.0


def main() -> int:
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen" or (
            sys.platform != "win32" and not (os.environ.get("DISPLAY")
                                             or os.environ.get("WAYLAND_DISPLAY"))):
        print("SKIP: χρειάζεται πραγματική οθόνη")
        print("\nΣΥΝΟΛΟ: 0/0 PASS (SKIP)")
        return 0
    from PySide6.QtCore import QPoint, QRect
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication
    from client import popup as pp
    from client.qt_client import setup_application
    from client.qt_popup import AnnouncementPopup, PopupController, _gl_probe
    from client.qt_scenario import ScenarioWindow

    setup_application()
    app = QApplication.instance()
    results: list[tuple[str, bool, str]] = []

    def wait(seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)

    info = _gl_probe()
    if info is None:
        print("SKIP: χωρίς OpenGL εδώ το «Φάσμα» δεν χρησιμοποιείται ποτέ (μόνο «Απλό»)")
        print("\nΣΥΝΟΛΟ: 0/0 PASS (SKIP)")
        return 0
    print(f"OpenGL: {info}")

    text = {"type": "text", "text": "Δοκιμή Φάσματος", "area": [0, 0, 0, 2],
            "halign": "center", "valign": "middle", "size": 200, "hide": None}

    def popup_widget():
        presence = pp.Presence()
        presence.set_active(True)
        popup = AnnouncementPopup(pp.Taps(), pp.AnimationChoice(), presence)
        return popup

    def measure(popup) -> tuple[bool, str]:
        stage = popup.stage
        if stage is None or not stage.isVisible():
            return False, f"χωρίς «Φάσμα» (animation: {popup.mode})"
        top_left = stage.mapToGlobal(QPoint(0, 0))
        rect = QRect(top_left, stage.size())
        screen = QGuiApplication.screenAt(rect.center()) or QGuiApplication.primaryScreen()
        local = rect.translated(-screen.geometry().topLeft())
        shot = screen.grabWindow(0, local.x(), local.y(), local.width(), local.height())
        share = black_share(shot.toImage())
        return share < BLACK_SHARE, f"μαύρα pixels {share * 100:.0f}% ({rect.width()}×{rect.height()})"

    def check(name: str, fade: bool | None, moved: bool) -> None:
        popup = popup_widget()
        window = None
        try:
            if fade is None or moved:
                # Μόνο του (ή πρώτα μόνο του, για να υπάρχει ήδη το «Φάσμα» που θα μεταφερθεί).
                PopupController(popup).update(1.0, None)
                wait(SETTLE)
                if fade is None:
                    ok, detail = measure(popup)
                    results.append((name, ok, detail))
                    return
                popup.finish()
                wait(1.5)
                popup.hide()
            window = ScenarioWindow(fade=fade)
            window.on_started("r", "Δοκιμή", 1)
            window.on_show(1, text, None, False)
            wait(0.8)
            PopupController(popup, host=lambda: window).update(2.0, None)
            wait(SETTLE)
            ok, detail = measure(popup)
            if not popup.embedded:
                ok, detail = False, "η ανακοίνωση δεν μπήκε στο παράθυρο σεναρίου"
            results.append((name, ok, detail))
        except Exception as exc:  # noqa: BLE001
            results.append((name, False, f"σφάλμα: {exc!r}"))
        finally:
            try:
                popup.finish()
            except Exception:  # noqa: BLE001
                pass
            wait(0.2)
            if window is not None:
                window.close_blocked = 0
                window.hide()
                window.deleteLater()
            popup.hide()
            popup.deleteLater()
            wait(0.5)

    check("Μόνο του το παράθυρο ανακοίνωσης (αναφορά)", None, False)
    check("Μέσα στο σενάριο, με fade, νέο «Φάσμα» (όπως στο live test)", True, False)
    check("Μέσα στο σενάριο, χωρίς fade, νέο «Φάσμα»", False, False)
    check("Μέσα στο σενάριο, με fade, «Φάσμα» που μεταφέρθηκε", True, True)
    check("Μέσα στο σενάριο, χωρίς fade, «Φάσμα» που μεταφέρθηκε", False, True)

    for index, (name, ok, detail) in enumerate(results, 1):
        print(f"{'PASS' if ok else 'FAIL'} {index:02d}/{len(results)}: {name} — {detail}")
    passed = sum(ok for _n, ok, _d in results)
    print(f"\nΣΥΝΟΛΟ: {passed}/{len(results)} PASS")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
