"""Διορθώσεις από τη δοκιμή Win10/Win11 (4/12/2026): πραγματική δοκιμή, 8 βήματα PASS/FAIL.

1. Εικονίδιο .ico για το setup.exe και τις «Εφαρμογές» των Windows (build-release).
2. Manager: δικό του AppUserModelID → εικονίδιο εφαρμογής στη γραμμή εργασιών.
3–5. Client (χωριστή διεργασία, όπως στην πράξη): AppUserModelID, μενού tray «Ρυθμίσεις…»,
   καρτέλα «Ρυθμίσεις» με γρανάζι, πιο έντονες τιμές (500) και κείμενο ανακοίνωσης (600) χωρίς
   μεγαλύτερα γράμματα.
6–8. Ανάκληση του μοναδικού υπολογιστή μιας αίθουσας: η αίθουσα φεύγει και από την κεντρική
   οθόνη (όχι μόνο από τις «Αίθουσες»).

Το πραγματικό παράθυρο του Manager τρέχει σε αυτή τη διεργασία (θύρες 51975/51976/51979)·
ένας Client εγγράφεται με τον κωδικό εγκατάστασης και συνδέεται με mTLS. Μόνο προσωρινός
φάκελος και loopback· η πραγματική εγκατάσταση δεν αγγίζεται. Τα βήματα 2–3 ελέγχουν το
AppUserModelID μόνο στα Windows (αλλού SKIP, μετράει ως PASS).

    Windows:  powershell -ExecutionPolicy Bypass -File tools\\win_fixes_live_test.ps1
    Linux:    tools/win_fixes_live_test.sh
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]
TOTAL = 8
WINDOWS = sys.platform == "win32"


def client_probe() -> dict:
    """Τρέχει σε δική του διεργασία: Client tray/παράθυρο/popup και τι βλέπει ο χρήστης."""
    from shared.ui.offscreen import use_offscreen
    use_offscreen()
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QApplication
    from client import popup as pp
    from client import status as st
    from client.qt_client import NAV_ICONS, TAB_INFO, TABS, VALUE_WEIGHT, ClientTray, setup_application
    from client.qt_popup import AnnouncementPopup
    from shared.ui import app_id
    app = setup_application()
    folder = Path(tempfile.mkdtemp(prefix="sch-intercom-probe-"))
    status = st.ClientStatus(room="C2627-Γ1", name="Board1")
    tray = ClientTray(status, st.History(folder / st.HISTORY_FILE).load(), tray_available=True)
    status.set_state(st.CONNECTED)
    app.processEvents()
    # Οι Ρυθμίσεις με το όνομά τους, όχι «η τελευταία καρτέλα» (το PR 106 πρόσθεσε «Πληροφορίες»).
    tray.window.show_tab(TAB_INFO)
    tray.window.show()
    app.processEvents()
    values = []
    for label, value, _button in tray.window.info.labels:
        if not label.isVisibleTo(tray.window):
            continue
        label.ensurePolished()
        value.ensurePolished()
        values.append({"label": label.text(), "weight": int(value.font().weight().value),
                       "label_weight": int(label.font().weight().value),
                       "pt": value.font().pointSizeF(), "label_pt": label.font().pointSizeF(),
                       "mono": "font-family" in value.styleSheet()})
    taps = pp.Taps()
    choice = pp.AnimationChoice(None)
    presence = pp.Presence()
    popup = AnnouncementPopup(taps, choice, presence, gl=lambda: None)
    presence.set_active(True)
    popup.begin({"id": "t", "mode": "with", "text": "Καλημέρα σε όλους"})
    app.processEvents()
    text_font = popup.text_label.font()
    result = {
        "app_id": app_id.current_app_id(),
        "menu": [a.text() for a in tray.menu.actions() if not a.isSeparator()],
        "menu_icons": [not a.icon().isNull() for a in tray.menu.actions() if not a.isSeparator()],
        "menu_tone": tray.dump()["menu_tone"],
        "tabs": list(TABS), "icons": list(NAV_ICONS), "tab_info": TAB_INFO,
        "info_icon": NAV_ICONS[TABS.index(TAB_INFO)],
        "page_title": tray.window.dump()["page_title"],
        "values": values,
        "popup_weight": int(text_font.weight().value),
        "popup_pt": text_font.pointSizeF(), "app_pt": QApplication.font().pointSizeF(),
        "value_weight": VALUE_WEIGHT, "text_weight": pp.TEXT_WEIGHT,
        "normal": int(QFont.Weight.Normal.value),
    }
    popup.hide()
    tray.window.hide()
    shutil.rmtree(folder, ignore_errors=True)
    return result


class LiveTest:
    def __init__(self, root: Path, app):
        from tools.manager_role_live_test import TestDevice, TestMachine
        self.root = root
        self.app = app
        self.m = TestMachine(root, "manager", 51975, 51976, 51979, 51977, 51987)
        self.device = TestDevice(root, "Board1").use(self.m)
        self.gui = None
        self.probe: dict = {}
        self.client_id = ""
        self.results: list[tuple[str, bool, str]] = []

    def step(self, title, function) -> None:
        try:
            answer = function()
            ok, detail = answer if isinstance(answer, tuple) else (bool(answer), "")
        except Exception as exc:  # η δοκιμή αναφέρει, δεν κρύβει
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        self.results.append((title, ok, detail))
        print(f"\n{'PASS' if ok else 'FAIL'} {len(self.results):02d}/{TOTAL}: {title}"
              + (f" — {detail}" if detail else ""), flush=True)

    @property
    def window(self):
        return self.gui.window

    def main_rooms(self) -> list[str]:
        self.window._refresh_rooms()
        return [room for room, _online in self.window.rooms]

    # ------------------------------------------------------------------ βήματα
    def s01(self):
        from shared.ui.ico import read_sizes
        from tools import build_release
        target = build_release.write_icon(self.root / build_release.ICON_NAME)
        sizes = read_sizes(target.read_bytes()) if target else []
        iss = build_release.ISS.read_bytes().decode("utf-8-sig")
        lines = ("SetupIconFile={#SourceDir}\\app.ico", "UninstallDisplayIcon={app}\\app.ico")
        ok = {16, 32, 48, 256} <= set(sizes) and all(line in iss for line in lines)
        return ok, f"μεγέθη {sizes}, installer: {', '.join(l.split('=')[0] for l in lines)}"

    def s02(self):
        from shared.ui import app_id
        if not WINDOWS:
            return True, "SKIP (μόνο Windows)"
        current = app_id.current_app_id()
        return current == app_id.MANAGER, f"AppUserModelID «{current}»"

    def s03(self):
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        env.setdefault("QT_QPA_PLATFORM", "offscreen")
        out = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--client-probe"],
                             cwd=ROOT, env=env, capture_output=True, text=True,
                             encoding="utf-8", timeout=120)
        line = next((l for l in out.stdout.splitlines() if l.startswith("PROBE ")), None)
        if line is None:
            return False, f"rc {out.returncode}: {out.stderr.strip()[-300:]}"
        self.probe = json.loads(line[6:])
        p = self.probe
        app_ok = (not WINDOWS) or p["app_id"] == "SchoolIntercom.Client"
        ok = (app_ok and len(p["menu"]) == 3 and p["menu"][0].endswith(" · Board1")
              and p["menu"][1:] == ["Ιστορικό…", "Ρυθμίσεις…"]
              and all(p["menu_icons"]) and p["menu_tone"] == "ok"
              and p["tabs"][:2] == ["Ιστορικό", "Ρυθμίσεις"] and p["tab_info"] == "Ρυθμίσεις"
              and len(p["icons"]) == len(p["tabs"]) and p["info_icon"] == "settings"
              and p["page_title"] == "Ρυθμίσεις"
              and not any("Πληροφορίες" in text for text in p["menu"]))
        app_text = f"AppUserModelID «{p['app_id']}»" if WINDOWS else "AppUserModelID SKIP"
        return ok, (f"{app_text}, μενού {p['menu']} (κουκκίδα {p['menu_tone']}, εικονίδια "
                    f"{all(p['menu_icons'])}), καρτέλες {p['tabs']}, "
                    f"εικονίδιο Ρυθμίσεων «{p['info_icon']}», σελίδα «{p['page_title']}»")

    def s04(self):
        p = self.probe
        values = p.get("values") or []
        bold = all(v["weight"] == p["value_weight"] for v in values)
        labels = all(v["label_weight"] == p["normal"] for v in values)
        same = all(abs(v["pt"] - v["label_pt"]) < 0.01 for v in values if not v["mono"])
        return bool(values) and bold and labels and same, (
            f"{len(values)} τιμές, βάρος {p['value_weight']} {bold}, ετικέτες κανονικές {labels}, "
            f"ίδιο μέγεθος {same} ({values[0]['pt'] if values else '—'} pt)")

    def s05(self):
        p = self.probe
        if not p:
            return False, "χωρίς αποτέλεσμα από τον Client"
        ok = p["popup_weight"] == p["text_weight"] and abs(p["popup_pt"] - p["app_pt"]) < 0.01
        return ok, f"βάρος {p['popup_weight']} (αναμένεται {p['text_weight']}), {p['popup_pt']} pt " \
                   f"(εφαρμογή {p['app_pt']} pt)"

    def s06(self):
        from tools.manager_role_live_test import ROOM
        from tools.rooms_live_test import RoomsGui
        self.m.create_identity()
        self.gui = RoomsGui(self.m, self.app)
        rc = self.device.enroll(self.m.cert)
        self.device.start(self.m.cert)
        self.client_id = self.device.client_id or ""
        online = self.gui.wait(lambda: any(
            cid == self.client_id and active
            for cid, _r, active, _a in self.window.broadcaster.status_snapshot()), timeout=40)
        rooms = self.main_rooms()
        return rc == 0 and bool(online) and ROOM in rooms, \
            f"εγγραφή rc {rc}, online {bool(online)}, κεντρική: {rooms}"

    def s07(self):
        from tools.manager_role_live_test import ROOM
        self.window.show_page("rooms")
        page = self.window.rooms_page
        page.refresh()
        self.gui.answers = ["accept"]
        page.computer_rows[self.client_id].actions["revoke"].trigger()
        revoked = self.gui.trust.registry.approved_entry(self.client_id) is None
        gone = self.gui.wait(lambda: ROOM not in self.main_rooms(), timeout=10)
        page.refresh()
        rooms_page = ROOM not in page.room_headers
        self.window.show_page("home") if "home" in self.window.nav_buttons else None
        return revoked and bool(gone) and rooms_page, (
            f"ανακλήθηκε {revoked}, κεντρική: {self.main_rooms()}, «Αίθουσες» χωρίς αίθουσα "
            f"{rooms_page}")

    def s08(self):
        # Ο Client ξαναδοκιμάζει και απορρίπτεται· η αίθουσα δεν ξαναεμφανίζεται.
        self.gui.pump(8.0)
        rooms = self.main_rooms()
        empty = self.window.empty_rooms.isVisibleTo(self.window)
        return not rooms and empty, f"κεντρική: {rooms or 'καμία αίθουσα'}, «κενό» {empty}"

    def run(self) -> int:
        steps = [
            ("Εικονίδιο app.ico (16–256) για setup.exe και «Εφαρμογές»", self.s01),
            ("Manager: AppUserModelID → εικονίδιο στη γραμμή εργασιών", self.s02),
            ("Client: AppUserModelID, μενού tray (κουκκίδα, εικονίδια, «Ρυθμίσεις…»), καρτέλα",
             self.s03),
            ("Client: τιμές στις Ρυθμίσεις πιο έντονες (500), ίδιο μέγεθος", self.s04),
            ("Client: κείμενο ανακοίνωσης έντονο (600), ίδιο μέγεθος", self.s05),
            ("Manager με GUI + Client συνδεδεμένος: η αίθουσα στην κεντρική", self.s06),
            ("Ανάκληση του μοναδικού υπολογιστή: η αίθουσα φεύγει από κεντρική και Αίθουσες",
             self.s07),
            ("Μετά από λίγο: η αίθουσα δεν ξαναεμφανίζεται", self.s08),
        ]
        assert len(steps) == TOTAL
        try:
            for title, function in steps:
                self.step(title, function)
        finally:
            self.device.stop()
            if self.gui is not None:
                self.gui.close()
        passed = sum(1 for _, ok, _ in self.results if ok)
        print("\n" + "\n".join(f"{'PASS' if ok else 'FAIL'}  {title}"
                               for title, ok, _ in self.results))
        print(f"\nΣΥΝΟΛΟ: {passed}/{TOTAL} PASS", flush=True)
        return 0 if passed == TOTAL else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--keep", action="store_true", help="κράτα τον προσωρινό φάκελο")
    parser.add_argument("--client-probe", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.client_probe:
        print("PROBE " + json.dumps(client_probe(), ensure_ascii=False), flush=True)
        return 0
    from shared.ui.offscreen import use_offscreen
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        use_offscreen()
    from director.qt_gui import create_application
    app = create_application()
    root = Path(tempfile.mkdtemp(prefix="sch-intercom-winfix-"))
    print(f"Προσωρινός φάκελος: {root}", flush=True)
    try:
        return LiveTest(root, app).run()
    finally:
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(main())
