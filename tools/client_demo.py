"""5C1: επίδειξη παραθύρου/tray του Client με ψεύτικα δεδομένα (χωρίς Manager).

    python -m tools.client_demo [--state connected|pending|revoked|full|live] [--tab history|info]
    python -m tools.client_demo --screenshot out.png [--tray tray.png]
    python -m tools.client_demo --screenshot out.png --dialog change|scale   (5C2)
    python -m tools.client_demo --state clone|clone-naming|new-identity   (5C3: όνομα κλώνου / αίτημα με σύσταση)
    python -m tools.client_demo --animation spectrum|simple|auto|manual|nogl|running|stopped
        [--dialog animation]   (Α3, έλεγχος γραφικών #125)
    python -m tools.client_demo --popup [--popup-wav φωνή.wav] [--animation simple]
        (Α3: παράθυρο ανακοίνωσης· με --screenshot στιγμιότυπο του παραθύρου μετά από 2 s)
    python -m tools.client_demo --popup --popup-text with|end|long [--popup-ended]
        (Α4: παράθυρο με κείμενο· --popup-ended: στιγμιότυπο μετά το τέλος, με «Κλείσιμο»)
    python -m tools.client_demo --state history-text   (Α4: Ιστορικό με κείμενα, 2 γραμμές)
    python -m tools.client_demo --confirm ask [--screenshot out.png]
        (Επιβεβαίωση ακρόασης: παράθυρο ερώτησης· «Ναι» το κλείνει, δεν στέλνει τίποτα)
    python -m tools.client_demo --tab about [--licenses]   (Πληροφορίες· διάλογος αδειών)

Χωρίς --screenshot ανοίγει το παράθυρο (και το εικονίδιο tray, αν υπάρχει)· τα δεδομένα
είναι προσωρινά και σβήνονται στο κλείσιμο.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from client import status as st  # noqa: E402

# Δ (2/12/2026): χωρίς 6ψήφιο κωδικό· «Εγγραφή»/«Επανεγγραφή» με τον κωδικό εγκατάστασης.
STATES = ("connected", "unapproved", "revoked", "revoked-busy", "revoked-wrong", "reenrolled",
          "full", "live", "update-failed", "change-pending", "change-denied", "clone-naming",
          "history-text")
NO_HISTORY = ("unapproved", "revoked-busy", "revoked-wrong", "clone-naming")
FINGERPRINT = "84285ca1" + "3f" * 24 + "7e419d33"


def build(folder: Path, scenario: str, now: float) -> tuple[st.ClientStatus, st.History]:
    history_file = folder / st.HISTORY_FILE
    day = 86400
    today = time.mktime(time.localtime(now)[:3] + (0, 0, 0, 0, 0, -1))
    events = [
        (today - 3 * day + 11 * 3600 + 31 * 60, 21),
        (today - day + 9 * 3600, 47),
        (today - day + 13 * 3600 + 20 * 60, 125),
        (today + 8 * 3600 + 5 * 60, 38),
        (today + 10 * 3600 + 42 * 60, 72),
    ]
    texts = {}
    if scenario == "history-text":    # Α4: κείμενο στη θέση του τίτλου, έως 2 γραμμές
        texts = {4: DEMO_TEXT + LONG_TEXT,
                 1: "Υπενθύμιση: αύριο η σχολική γιορτή ξεκινά στις 10:00."}
    if scenario not in NO_HISTORY:
        history_file.write_text("".join(
            json.dumps({"v": 1, "kind": "live", "start": start, "end": start + length,
                        **({"text": texts[index]} if index in texts else {})},
                       ensure_ascii=False) + "\n"
            for index, (start, length) in enumerate(events)), encoding="utf-8")
    history = st.History(history_file).load()
    status = st.ClientStatus(room="C2627-Γ1", name="Board1", version="1.0.6", scale=90,
                             client_id="8c572527-3f1e-4b0a-9d21-6e0c41a0e2b7")
    if scenario == "unapproved":
        status.update(client_id="5e0b19c4-8d27-4c11-b6f0-2a9c3e7d4410", manager="192.168.1.10")
        status.set_state(st.UNAPPROVED)
        return status, history
    if scenario == "clone-naming":
        status.update(client_id="5e0b19c4-8d27-4c11-b6f0-2a9c3e7d4410", manager="192.168.1.10",
                      room=None, name=None, naming={"origin_room": "C2627-Γ1", "origin_name": "Board1",
                              "room": "C2627-Γ1", "name": "PC-ΓΡΑΦΕΙΟ",
                              "deadline": now + 272})
        status.set_state(st.NAMING)
        return status, history
    status.update(manager="192.168.1.10", fingerprint=FINGERPRINT, volume=60,
                  mute_others=True, device="Ηχεία (Realtek High Definition Audio)")
    status.set_state(st.CONNECTED)
    status.set_update("current")
    if scenario.startswith("revoked"):
        status.set_state(st.REVOKED)
        if scenario != "revoked":
            status.update(reenroll={"state": scenario.split("-")[1]})
    elif scenario == "reenrolled":
        status.update(reenroll={"state": "done", "revoked": True})
    elif scenario == "full":
        status.set_state(st.FULL)
    elif scenario == "update-failed":
        status.set_update("failed", "1.0.7", "Η νέα έκδοση δεν συνδέθηκε (επιστροφή στην 1.0.6)")
    elif scenario in ("change-pending", "change-denied"):
        status.update(change={"room": "C2627-Γ2", "name": "Board1",
                              "state": scenario.split("-")[1]})
    elif scenario == "live":
        history.begin()
        status.update(live_since=time.time())
    return status, history


#: #125: καταστάσεις του ελέγχου γραφικών για το demo (mockup 5-grafika d1–d6, r1–r5).
ANIMATION_STATES = ("spectrum", "simple", "auto", "manual", "nogl", "running", "stopped")
DEMO_GPU = {"renderer": "Intel UHD Graphics 620", "vendor": "Intel",
            "date": "2026-12-15T22:31", "software": False}


def popup_parts(animation: str) -> dict:
    from client import popup as pp
    from client import status as st
    profile = {"result": st.GRAPHICS_OK, "percent": 9.0, **DEMO_GPU}
    manual = None
    check = None
    if animation == "simple":
        manual = pp.SIMPLE
    elif animation in ("auto", "manual"):
        profile = {"result": st.GRAPHICS_CPU, "percent": 31.0, **DEMO_GPU,
                   "renderer": "Intel HD Graphics 2500"}
        manual = pp.SPECTRUM if animation == "manual" else None
    elif animation == "nogl":
        profile = {"result": st.GRAPHICS_NO_GL, "percent": None, **DEMO_GPU,
                   "renderer": "llvmpipe (LLVM 15.0.7, 256 bits)", "software": True}
    elif animation in ("running", "stopped"):
        check = st.CHECK_RUNNING if animation == "running" else st.CHECK_STOPPED
    choice = pp.AnimationChoice({"animation_manual": manual, "graphics": profile})
    choice.check = check
    return {"taps": pp.Taps(), "presence": pp.Presence(), "choice": choice}


def demo_voice(seconds: float = 12.0):
    """Συνθετική «ομιλία»: συλλαβές ~4/s με φωνήεντα και παύσεις (σαν ανακοίνωση)."""
    import numpy as np
    rate = 16_000
    rng = np.random.default_rng(3)
    n = int(seconds * rate)
    t = np.arange(n) / rate
    f0 = 165 + 25 * np.sin(2 * np.pi * .7 * t)
    phase = np.cumsum(2 * np.pi * f0 / rate)
    voice = sum((1 / k) * np.sin(k * phase) * (1 + .8 * np.sin(2 * np.pi * (.9 + .3 * k) * t))
                for k in range(1, 25))
    envelope = np.zeros(n)
    position = int(.3 * rate)
    while position < n:
        for _ in range(int(rng.integers(5, 11))):
            if position >= n:
                break
            length = int(rate * rng.uniform(.14, .26))
            shape = np.sin(np.linspace(0, np.pi, length)) ** .8 * rng.uniform(.4, 1)
            end = min(n, position + length)
            envelope[position:end] = shape[:end - position]
            position += length + int(rate * rng.uniform(.02, .06))
        position += int(rate * rng.uniform(.45, .8))
    signal = voice * envelope
    return (signal / np.abs(signal).max() * .6 * 32767).astype(np.int16).tobytes(), rate


def read_wav(path: Path):
    import wave
    with wave.open(str(path), "rb") as stream:
        if stream.getsampwidth() != 2 or stream.getnchannels() != 1 or \
                stream.getframerate() not in (16_000, 48_000):
            raise SystemExit("Χρειάζεται WAV 16-bit mono 16 ή 48 kHz.")
        return stream.readframes(stream.getnframes()), stream.getframerate()


DEMO_TEXT = ("Λόγω της βροχής, το διάλειμμα των 11:00 θα γίνει μέσα στις αίθουσες.\n\n"
             "Οι μαθητές παραμένουν στις τάξεις τους μέχρι νεωτέρας.")
LONG_TEXT = ("\n\nΤο κυλικείο θα λειτουργήσει κανονικά. Οι εφημερεύοντες εκπαιδευτικοί "
             "παρακαλούνται να περάσουν από όλους τους διαδρόμους του ισογείου και του πρώτου "
             "ορόφου.\n\nΕυχαριστούμε για τη συνεργασία.")


def run_popup(app, tray, parts, args) -> int:
    """Τροφοδοτεί το παράθυρο ανακοίνωσης ανά 20 ms σαν να έπαιζε ο ήχος."""
    from PySide6.QtCore import QTimer
    data, rate = read_wav(args.popup_wav) if args.popup_wav else demo_voice()
    block = rate // 50 * 2
    position = {"at": 0}
    if args.popup_ended:
        data = data[:rate * 2 * 2]              # 2 s ήχου, μετά το τέλος
    parts["presence"].set_active(True)
    text = None
    if args.popup_text:
        body = DEMO_TEXT + (LONG_TEXT if args.popup_text == "long" else "")
        text = {"id": "demo", "mode": "end" if args.popup_text == "end" else "with",
                "text": body}
    tray.status.update(live_since=time.time(), live_text=text)
    app.processEvents()

    def feed():
        chunk = data[position["at"]:position["at"] + block]
        position["at"] += block
        if not chunk:
            parts["presence"].set_active(False)
            timer.stop()
            return
        (parts["taps"].voice if rate == 16_000 else parts["taps"].chime).write(chunk, rate)

    timer = QTimer()
    timer.timeout.connect(feed)
    timer.start(20)
    if args.screenshot:
        until = time.monotonic() + (5.0 if args.popup_ended else 2.0)
        while time.monotonic() < until:
            app.processEvents()
            time.sleep(.005)
        tray.popup.grab().save(str(args.screenshot))
        print(f"Παράθυρο ανακοίνωσης: {args.screenshot}")
        return 0
    tray.popup.closed.connect(app.quit)
    print("Το παράθυρο κλείνει 1 s μετά το τέλος του ήχου (ή με ✕).")
    app.exec()
    return 0


def run_confirm(app, args) -> int:
    """Παράθυρο «Επιβεβαίωση ακρόασης» όπως μόλις φτάνει: 2:00 και αντίστροφη μέτρηση."""
    from client import confirm as cc
    from client.qt_confirm import ConfirmWindow
    from shared.confirm import QUESTION, SECONDS
    now = time.time()
    window = ConfirmWindow(lambda ident: print(f"Ναι ({ident}) — στην επίδειξη δεν στέλνεται"),
                           scale=(args.scale or 100) / 100)
    data = {"id": "a1b2c3d4", "question": QUESTION, "asked": now, "deadline": now + SECONDS,
            "state": cc.ASK}
    window.update(data)
    for _ in range(5):
        app.processEvents()
    if args.screenshot:
        window.grab().save(str(args.screenshot))
        print(f"Στιγμιότυπο: {args.screenshot}")
        return 0
    window.closed.connect(app.quit)
    print("Κλείστε το παράθυρο για τέλος.")
    app.exec()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--state", choices=STATES, default="connected")
    parser.add_argument("--tab", choices=("history", "info", "about"), default=None)
    parser.add_argument("--scale", type=int, choices=(70, 80, 90, 100, 110, 125, 135),
                        default=None)
    parser.add_argument("--dialog", choices=("change", "scale", "animation"), default=None,
                        help="με --screenshot: και ο διάλογος «Αλλαγή…», «Κλίμακα» ή "
                             "«Animation ανακοίνωσης»")
    parser.add_argument("--animation", choices=ANIMATION_STATES, default="spectrum",
                        help="Α3/#125: animation και έλεγχος γραφικών (auto = «Απλό» από τον "
                             "έλεγχο, manual = «Φάσμα» αντίθετα στην πρόταση, nogl, running, "
                             "stopped)")
    parser.add_argument("--popup", action="store_true",
                        help="Α3: παράθυρο ανακοίνωσης με ήχο δοκιμής (χωρίς ηχεία)")
    parser.add_argument("--popup-wav", type=Path, default=None,
                        help="WAV 16-bit mono 16/48 kHz για το --popup (αλλιώς συνθετική φωνή)")
    parser.add_argument("--popup-text", choices=("with", "end", "long"), default=None,
                        help="Α4: κείμενο ανακοίνωσης (Μαζί / Στο τέλος / μακρύ)")
    parser.add_argument("--popup-ended", action="store_true",
                        help="Α4: στιγμιότυπο μετά το τέλος (2 s ήχου)")
    parser.add_argument("--account", choices=("login","wrong","locked","disabled","first","inside","change","ask","stay","out","unavailable","offline"))
    parser.add_argument("--confirm", choices=("ask",), default=None,
                        help="Επιβεβαίωση ακρόασης: παράθυρο ερώτησης")
    parser.add_argument("--licenses", action="store_true",
                        help="«Πληροφορίες» με ανοιχτό τον διάλογο «Κείμενα αδειών» (6/12/2026)")
    parser.add_argument("--screenshot", type=Path, default=None,
                        help="μόνο στιγμιότυπο παραθύρου (offscreen) και έξοδος")
    parser.add_argument("--tray", type=Path, default=None,
                        help="και στιγμιότυπο των εικονιδίων tray (πράσινο/κίτρινο/κόκκινο)")
    parser.add_argument("--chat", choices=("list","thread","group","projector","new","account","writing","notification"))
    args = parser.parse_args()
    if args.chat:
        args.account = "inside"
    # Στιγμιότυπα offscreen· το «Φάσμα» (--popup) θέλει OpenGL, άρα πραγματική οθόνη/Xvfb.
    if (args.screenshot or args.tray) and not (args.popup and os.environ.get("DISPLAY")):
        from shared.ui.offscreen import use_offscreen
        use_offscreen()
    from client.qt_client import ClientTray, setup_application, tray_pixmap
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QPainter, QPixmap

    app = setup_application(ui_scale=args.scale)
    with tempfile.TemporaryDirectory(prefix="sch-intercom-client-demo-") as temp:
        status, history = build(Path(temp), args.state, time.time())
        parts = popup_parts(args.animation)
        status.update(animation=parts["choice"].snapshot())
        account = None
        if args.account:
            from client.account import AccountState
            account = AccountState()
            account.enabled = True
            account.connected = args.account != "offline"
            account.available = args.account not in ("offline","unavailable")
            if args.account in ("wrong","locked","disabled"):
                account.error = args.account
                if args.account=="locked":
                    account.locked_until = account.clock()+900
            me = dict(name="Αθανασίου Ελένη",username="eathanasiou",section="Α1",roles=["Αγγλικών"],
                      since="10:03",exit={"at":"10:45","label":"στο τέλος της 3ης ώρας"})
            if args.account in ("first","inside","change","ask","stay"):
                account.me = me
                account.first = args.account=="first"
            if args.account=="ask":
                account.ask = dict(period="3η",ends="10:45",next="4η",deadline=account.clock()+112)
            elif args.account=="stay":
                me["exit"]={"at":"11:30","label":"στο τέλος της 4ης ώρας"}
                account.notice=("stay",account.clock()+5)
            elif args.account=="out":
                account.notice=("period",me)
        tray = ClientTray(status, history, popup=parts, account=account)
        if account:
            tray.window.resize(1024,740)
            tray.window.show_tab("Μηνύματα")
        if args.popup:
            return run_popup(app, tray, parts, args)
        if args.account:
            tray.window.show_tab("Μηνύματα")
        if args.confirm:
            return run_confirm(app, args)
        window = tray.window
        tab = args.tab or ("info" if args.state in ("unapproved", "update-failed",
                                                    "clone-naming") or
                           args.state.startswith("revoked") or args.state == "reenrolled" or
                           args.state.startswith("change") or args.dialog else "history")
        window.show_tab("Μηνύματα" if args.account else {"info": "Ρυθμίσεις", "about": "Πληροφορίες"}.get(tab, "Ιστορικό"))
        if args.chat:
            from tools.chat_demo import client_demo
            client_demo(window,account,args.chat)
        if args.licenses:
            window.show_tab("Πληροφορίες")

            def licenses_hook(dialog):
                dialog.list.setCurrentRow(1)        # Qt / PySide6 (LGPL), όπως στο mockup
                dialog.show()
                for _ in range(5):
                    app.processEvents()
                if args.screenshot:
                    target = args.screenshot.with_name(
                        f"{args.screenshot.stem}-licenses{args.screenshot.suffix}")
                    dialog.grab().save(str(target))
                    print(f"Διάλογος: {target}")
            window.about.dialog_hook = licenses_hook
        if args.tray:
            sizes = (16, 24, 32, 64)
            # Πάνω φωτεινή γραμμή εργασιών (μαύρα κύματα), κάτω σκούρα (λευκά).
            sheet = QPixmap(sum(sizes) * 3 + 40 * 3, 160)
            painter = QPainter(sheet)
            for row, (dark, background) in enumerate(((False, "#f3f3f3"), (True, "#202020"))):
                top = row * 80
                painter.fillRect(0, top, sheet.width(), 80, QColor(background))
                x = 10
                for tone in ("ok", "wait", "bad"):
                    for size in sizes:
                        painter.drawPixmap(x, top + 70 - size, tray_pixmap(size, tone, dark))
                        x += size + 4
                    x += 28
            painter.end()
            sheet.save(str(args.tray))
            print(f"Εικονίδια tray: {args.tray}")
        if args.screenshot:
            window.show()
            for _ in range(5):
                app.processEvents()
            if args.chat:
                tray.chat_notice()
                window.account_panel.refresh()
                app.processEvents()
            if args.account == "first":
                window.account_panel.user.setText("Test1234")
                window.account_panel.password.setText("Test1234")
            if args.account == "change":
                def account_hook(dialog, old, new, repeat):
                    old.setText("Test1234"); new.setText("NewTest1234"); repeat.setText("NewTest1234")
                    dialog.show()
                    for _ in range(5): app.processEvents()
                    dialog.grab().save(str(args.screenshot))
                    dialog.close()
                window.account_panel.dialog_hook = account_hook
                window.account_panel.change()
            else:
                if args.chat=="notification":
                    from tools.chat_demo import notification_preview
                    notification_preview(tray).save(str(args.screenshot))
                else:
                    window.grab().save(str(args.screenshot))
            print(f"Στιγμιότυπο: {args.screenshot}")
            if args.licenses:
                window.about.open_licenses()
            if args.dialog:
                def hook(dialog):
                    dialog.show()
                    for _ in range(5):
                        app.processEvents()
                    target = args.screenshot.with_name(
                        f"{args.screenshot.stem}-{args.dialog}{args.screenshot.suffix}")
                    dialog.grab().save(str(target))
                    print(f"Διάλογος: {target}")
                    return 0
                tray.dialog_hook = hook
                tray.action(args.dialog)
        elif not args.tray:
            window.show()
            window.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
            window.hide_on_close = False
            window.destroyed.connect(app.quit)
            print("Κλείστε το παράθυρο για τέλος.")
            app.lastWindowClosed.connect(app.quit)
            app.setQuitOnLastWindowClosed(True)
            app.exec()
        tray.tray.hide()
    return 0


if __name__ == "__main__":
    sys.exit(main())
