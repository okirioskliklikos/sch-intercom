"""Σειρά αιθουσών: πραγματική δοκιμή, 13 βήματα PASS/FAIL (mockup seira-aithouson v1).

Η σειρά ορίζεται μόνο στη σελίδα «Αίθουσες» και ισχύει παντού (Κεντρική, Καταγραφές,
Σενάρια). Το πραγματικό παράθυρο του Manager (PySide6, ``GuiRuntime``) τρέχει σε αυτή τη
διεργασία στις θύρες 51890/51891/51894· ένας πραγματικός Client εγγράφεται με τον κωδικό
εγκατάστασης και συνδέεται με mTLS (αίθουσα C2627-Γ1). Άλλες 5 αίθουσες μπαίνουν στο μητρώο
με δικά τους πιστοποιητικά, χωρίς Client (στην Κεντρική ως offline).

Μόνο προσωρινός φάκελος και loopback· η πραγματική εγκατάσταση δεν αγγίζεται. Δεν
χρειάζεται μικρόφωνο. Στιγμιότυπα στο ~/sch-intercom-test-screens.

    Windows:  powershell -ExecutionPolicy Bypass -File tools\\room_order_live_test.ps1
    Linux:    tools/room_order_live_test.sh
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import uuid

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.manager_role_live_test import ROOM, TestDevice, TestMachine  # noqa: E402
from tools.rooms_live_test import RoomsGui  # noqa: E402

TOTAL = 13
NAME = "Board1"
PASSWORD = "sch-order-test-2026"
SCREENS = Path.home() / "sch-intercom-test-screens"
#: Αίθουσες μόνο στο μητρώο (χωρίς Client).
SEEDED = ["C2627-Β1", "Γραμματεία", "C2627-Α1", "Βιβλιοθήκη", "C2627-Γ10"]
AUTO = ["C2627-Α1", "C2627-Β1", ROOM, "C2627-Γ10", "Βιβλιοθήκη", "Γραμματεία"]
MANUAL = ["Γραμματεία", "Βιβλιοθήκη", "C2627-Α1", "C2627-Β1", ROOM, "C2627-Γ10"]
RENAMED = "Γραφείο Διευθυντή"


class OrderGui(RoomsGui):
    def screenshot(self, name: str) -> None:
        SCREENS.mkdir(parents=True, exist_ok=True)
        path = SCREENS / f"room-order-{name}.png"
        self.window.grab().save(str(path))
        print(f"    Στιγμιότυπο: {path}", flush=True)


class LiveTest:
    def __init__(self, root: Path, app):
        self.root = root
        self.app = app
        self.m = TestMachine(root, "manager", 51890, 51891, 51894, 51892, 51893)
        self.device = TestDevice(root, NAME).use(self.m)
        self.gui: OrderGui | None = None
        self.results: list[tuple[str, bool, str]] = []
        self.client_id = ""
        self.seeded: dict[str, str] = {}
        self.backup_file = root / "order.sicb"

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

    @property
    def order_file(self) -> Path:
        from director.room_order import order_path
        return order_path(self.m.registry)

    def page(self):
        page = self.window.rooms_page
        page.refresh()
        return page

    def cards(self) -> list[str]:
        return list(self.page().room_cards)

    def seed(self) -> None:
        """5 αίθουσες στο μητρώο· στην Κεντρική ως offline (όπως μετά από αποσύνδεση)."""
        from shared.device_identity import create_device_identity
        registry = self.gui.trust.registry
        broadcaster = self.gui.runtime.broadcaster
        for room in SEEDED:
            client_id = str(uuid.uuid4())
            cert, _key, _password = create_device_identity(self.root / "seed" / client_id,
                                                           client_id)
            registry.approve(client_id, room, cert.read_bytes(), name="PC")
            self.seeded[room] = client_id
            with broadcaster._lock:
                broadcaster._offline[client_id] = (room, time.monotonic() - 120)

    def start_gui(self) -> None:
        self.gui = OrderGui(self.m, self.app)
        if self.seeded:
            broadcaster = self.gui.runtime.broadcaster
            with broadcaster._lock:
                for room, client_id in self.seeded.items():
                    if room == "Γραμματεία":
                        room = RENAMED
                    broadcaster._offline[client_id] = (room, time.monotonic() - 120)

    def move_rows(self, view) -> None:
        """Γραμματεία στην κορυφή με ↑, Βιβλιοθήκη 2η με σύρσιμο από τη λαβή."""
        for _ in range(len(view.order)):
            row = view.rows["Γραμματεία"]
            if row.up.isEnabled():
                row.up.click()
        self.gui.pump(0.2)
        view.drag_start("Βιβλιοθήκη")
        target = view.rows[view.order[1]]
        view.drag_to("Βιβλιοθήκη", target.mapToGlobal(target.rect().center()))
        view.drag_end("Βιβλιοθήκη")
        self.gui.pump(0.2)

    # ------------------------------------------------------------------ βήματα
    def s01(self):
        self.m.create_identity()
        self.start_gui()
        self.seed()
        self.window.show_page("rooms")
        cards = self.cards()
        return (cards == [r for r in AUTO if r != ROOM] and not self.order_file.exists()), \
            f"κάρτες {cards}"

    def s02(self):
        rc = self.device.enroll(self.m.cert)
        self.client_id = self.device.client_id or ""
        self.device.start(self.m.cert)
        online = self.gui.wait(lambda: (row := self.page().computer_rows.get(
            self.client_id)) is not None and row.state.text() == "Online", timeout=40)
        cards = self.cards()
        self.gui.screenshot("01-aithouses")
        return (rc == 0 and bool(online) and cards == AUTO), f"rc {rc}, κάρτες {cards}"

    def s03(self):
        page = self.page()
        page.order_button.click()
        self.gui.pump(0.3)
        view = page.order_view
        ok = (page.ordering and view.order == AUTO and view.mode.text() == "Αυτόματη"
              and not view.save_button.isEnabled() and not view.auto_button.isEnabled()
              and not page.scroll.isVisible())
        self.gui.screenshot("02-seira-aftomati")
        return ok, f"γραμμές {view.order}, «{view.mode.text()}»"

    def s04(self):
        view = self.page().order_view
        self.move_rows(view)
        ok = (view.order == MANUAL and view.mode.text() == "Χειροκίνητη"
              and view.save_button.isEnabled() and view.auto_button.isEnabled()
              and view.rows["Βιβλιοθήκη"].number.text() == "2.")
        self.gui.screenshot("03-seira-xeirokiniti")
        return ok, f"γραμμές {view.order}"

    def s05(self):
        page = self.page()
        page.order_view.cancel_button.click()
        self.gui.pump(0.2)
        cards = self.cards()
        return (not page.ordering and cards == AUTO and not self.order_file.exists()), \
            f"κάρτες {cards}"

    def s06(self):
        page = self.page()
        page.open_order()
        self.move_rows(page.order_view)
        page.order_view.save_button.click()
        self.gui.pump(0.3)
        saved = json.loads(self.order_file.read_text(encoding="utf-8")).get("rooms")
        cards = self.cards()
        self.gui.screenshot("04-aithouses-meta")
        return (saved == MANUAL and cards == MANUAL and not page.ordering), \
            f"αρχείο {saved}, κάρτες {cards}"

    def s07(self):
        self.window.show_page("home")
        self.window.refresh()
        self.gui.pump(0.3)
        home = [room for room, _online in self.window.rooms]
        rows = list(self.window.room_rows)
        self.gui.screenshot("05-kentriki")
        return (home == MANUAL and rows == MANUAL), f"Κεντρική {home}"

    def s08(self):
        log = self.gui.log
        log.begin(["C2627-Α1", ROOM, "Γραμματεία"], all_rooms=False)
        log.end()
        self.window.show_page("logs")
        logs = self.window.logs_page
        logs.refresh(force=True)
        row = next((r for r in logs.rows if r.get("kind") == "live"), None)
        text = row["rooms"] if row else None
        from shared.room_names import short_room
        wanted = ", ".join(short_room(r) for r in ("Γραμματεία", "C2627-Α1", ROOM))
        return text == wanted, f"«{text}» (αναμενόταν «{wanted}»)"

    def s09(self):
        # Η σελίδα Σεναρίων του Manager θέλει τη θύρα ενημερώσεων (director.main)· εδώ η ίδια
        # σελίδα με δικό της φάκελο σεναρίων και τις αίθουσες του ίδιου μητρώου.
        from director.qt_scenarios import ScenariosPage
        from director.scenarios import ScenarioStore
        security = self.window.security
        page = ScenariosPage(ScenarioStore(self.root / "scenarios"),
                             rooms=lambda: [view.room for view in security.rooms()])
        page.edit(None)
        self.gui.pump(0.2)
        buttons = list(page.editor.room_buttons)
        page.deleteLater()
        return buttons == MANUAL, f"κουμπιά αιθουσών {buttons}"

    def s10(self):
        self.window.show_page("rooms")
        self.gui.texts = [RENAMED]
        self.page().room_headers["Γραμματεία"].actions["rename_room"].trigger()
        self.gui.pump(0.2)
        saved = json.loads(self.order_file.read_text(encoding="utf-8")).get("rooms")
        cards = self.cards()
        wanted = [RENAMED, *MANUAL[1:]]
        return (cards == wanted and saved == wanted), f"κάρτες {cards}"

    def s11(self):
        self.device.stop()
        self.gui.close()
        self.start_gui()
        self.window.show_page("rooms")
        cards = self.cards()
        return cards[0] == RENAMED and cards[1] == "Βιβλιοθήκη", f"μετά την επανεκκίνηση {cards}"

    def s12(self):
        from director import backup
        from director.room_order import RoomOrderStore
        self.gui.close()
        self.gui = None
        common = dict(registry_file=self.m.registry, tls_cert=self.m.cert,
                      tls_key=self.m.key, media_dir=self.m.dir / "media")
        backup.create(self.backup_file, PASSWORD, **common)
        RoomOrderStore(self.order_file).save(None)          # αυτόματη πριν από την επαναφορά
        gone = not self.order_file.exists()
        backup.restore(self.backup_file, PASSWORD, replace_identity=True, **common)
        restored = json.loads(self.order_file.read_text(encoding="utf-8")).get("rooms")
        return gone and restored[:2] == [RENAMED, "Βιβλιοθήκη"], f"μετά την επαναφορά {restored}"

    def s13(self):
        # Μετά από επαναφορά ο Manager ξεκινά Εφεδρικός (4.2D): ίδια σειρά, χωρίς κουμπί.
        self.start_gui()
        self.window.refresh_role()
        self.window.show_page("rooms")
        self.gui.pump(0.3)
        page = self.page()
        cards = self.cards()
        self.gui.screenshot("06-efedrikos")
        page.open_order()
        return (cards[:2] == [RENAMED, "Βιβλιοθήκη"] and not page.order_button.isVisible()
                and not page.ordering), \
            f"κάρτες {cards[:3]}…, κουμπί ορατό {page.order_button.isVisible()}"

    def run(self) -> int:
        steps = [
            ("Manager με GUI και 5 αίθουσες: κάρτες σε αυτόματη σειρά, χωρίς αρχείο", self.s01),
            ("Πραγματικός Client στο Γ1: η κάρτα μπαίνει στη θέση της αυτόματης σειράς",
             self.s02),
            ("«Σειρά αιθουσών»: γραμμές σε μία στήλη, «Αυτόματη», Αποθήκευση ανενεργή",
             self.s03),
            ("↑ και σύρσιμο από τη λαβή: «Χειροκίνητη», αριθμοί ενημερώνονται", self.s04),
            ("Άκυρο: οι κάρτες μένουν στην αυτόματη σειρά, κανένα αρχείο", self.s05),
            ("Αποθήκευση: room-order.json και κάρτες στη νέα σειρά", self.s06),
            ("Κεντρική: η λίστα αιθουσών στην ίδια σειρά", self.s07),
            ("Καταγραφές: οι αίθουσες της ανακοίνωσης στην ίδια σειρά", self.s08),
            ("Σενάρια: τα κουμπιά αιθουσών στην ίδια σειρά", self.s09),
            ("Μετονομασία αίθουσας: κρατά τη θέση της", self.s10),
            ("Επανεκκίνηση Manager: η σειρά μένει", self.s11),
            ("Backup και επαναφορά: η σειρά επανέρχεται από το .sicb", self.s12),
            ("Μετά την επαναφορά (Εφεδρικός): ίδια σειρά, χωρίς κουμπί «Σειρά αιθουσών»",
             self.s13),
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
    args = parser.parse_args()
    from shared.ui.offscreen import use_offscreen
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        use_offscreen()
    from director.qt_gui import create_application
    app = create_application()
    root = Path(tempfile.mkdtemp(prefix="sch-intercom-room-order-"))
    print(f"Προσωρινός φάκελος: {root}", flush=True)
    try:
        return LiveTest(root, app).run()
    finally:
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(main())
