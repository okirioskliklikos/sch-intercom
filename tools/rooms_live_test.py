"""Σελίδα «Αίθουσες» και Ασφάλεια → «Αιτήσεις»: πραγματική δοκιμή, 10 βήματα PASS/FAIL.

Απόφαση χρήστη 3/12/2026 (mockup aithouses/v1): οι εγγεγραμμένοι υπολογιστές φεύγουν από
την Ασφάλεια και πάνε στη σελίδα «Αίθουσες» του μενού· η Ασφάλεια κρατά το tab «Αιτήσεις»
σε όλο το πλάτος. Το πραγματικό παράθυρο του Manager (PySide6, ``GuiRuntime``) τρέχει σε
αυτή τη διεργασία στις θύρες 51875/51876/51879· ένας Client εγγράφεται με τον κωδικό
εγκατάστασης και συνδέεται με mTLS. Η δοκιμή οδηγεί το παράθυρο όπως ο διαχειριστής.

Μόνο προσωρινός φάκελος και loopback· η πραγματική εγκατάσταση δεν αγγίζεται. Δεν
χρειάζεται μικρόφωνο. Στιγμιότυπα στο ~/sch-intercom-test-screens.

    Windows:  powershell -ExecutionPolicy Bypass -File tools\\rooms_live_test.ps1
    Linux:    tools/rooms_live_test.sh
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from functools import partial
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
from types import SimpleNamespace

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shared.room_names import room_title  # noqa: E402
from tools.manager_role_live_test import ROOM, TestDevice, TestMachine  # noqa: E402
from tools.install_code_support import enrollment_server  # noqa: E402

TOTAL = 10
HOST = "127.0.0.1"
NAME = "Board1"
SCREENS = Path.home() / "sch-intercom-test-screens"


def fake_stream(_gate, *, stop, ready_callback, level_callback, **_kwargs):
    ready_callback()
    while not stop.wait(0.05):
        level_callback(0.0)


class RoomsGui:
    """Ο Manager με GUI, όπως το ``director.main --gui`` (και με Καταγραφές)."""

    def __init__(self, machine: TestMachine, app):
        from director import announcement_log as al
        from director.backup import manager_lock
        from director.computer_events import ComputerEvents, approved_hook
        from director.main import RegistryTrust, accept_clients
        from director.qt_gui import GuiRuntime
        from director.security import LastSeenStore, last_seen_path
        from shared.client_registry import SignedClientRegistry

        self.app = app
        self.dialogs: list = []
        self.answers: list[str] = []
        self.texts: list[str | None] = []
        self.lock = ExitStack()
        self.lock.enter_context(manager_lock(machine.dir))
        registry = SignedClientRegistry(machine.registry, machine.cert, machine.key)
        self.trust = RegistryTrust(registry, machine.cert, machine.key)
        self.log = al.AnnouncementLog(al.log_path(machine.registry.parent)).load()
        self.trust.events = ComputerEvents(self.log)
        enrollment, approvals = enrollment_server(machine.cert, machine.key, self.trust,
                                                  machine.registry, host=HOST,
                                                  port=machine.enrollment)
        enrollment.on_approved = approved_hook(approvals, self.trust.events)
        args = SimpleNamespace(host=HOST, port=machine.port, discovery_port=machine.discovery,
                               director_id_file=machine.dir / "director.id", device=None,
                               latency="low", registry_file=machine.registry,
                               tls_cert=machine.cert, tls_key=machine.key,
                               watch_port=machine.watch, extra_beacon_port=machine.extra,
                               start_check_seconds=3.0)
        secure_accept = partial(accept_clients, tls_context=self.trust.context(),
                                registry=registry, context_provider=self.trust.context)
        inform = lambda _title, text: None  # noqa: E731
        self.runtime = GuiRuntime(
            args, accept_clients=secure_accept, stream_microphone=fake_stream,
            enrollment=enrollment, trust=self.trust, approvals=approvals,
            last_seen=LastSeenStore(last_seen_path(machine.registry)), event_log=self.log,
            release_lock=self.lock.close, quit_app=lambda: None,
            maintenance_options={"inform": inform},
            security_options={"ask_text": lambda *_a: self.texts.pop(0),
                              "dialog_hook": self.hook},
            role_options={"dialog_hook": self.hook, "inform": inform})
        self.window = self.runtime.start()
        self.window.resize(1366, 860)
        self.window.show()
        self.pump()

    def hook(self, dialog) -> bool:
        self.dialogs.append(dialog)
        dialog.show()
        self.pump(0.1)
        accept = bool(self.answers) and self.answers.pop(0) == "accept"
        dialog.accept() if accept else dialog.reject()
        return accept

    def pump(self, seconds: float = 0.2) -> None:
        end = time.monotonic() + seconds
        while True:
            self.app.processEvents()
            if time.monotonic() >= end:
                return
            time.sleep(0.02)

    def wait(self, fn, timeout: float = 20.0):
        deadline = time.monotonic() + timeout
        while True:
            value = fn()
            if value or time.monotonic() > deadline:
                return value
            self.pump(0.2)

    def screenshot(self, name: str) -> None:
        SCREENS.mkdir(parents=True, exist_ok=True)
        path = SCREENS / f"rooms-{name}.png"
        self.window.grab().save(str(path))
        print(f"    Στιγμιότυπο: {path}", flush=True)

    def close(self) -> None:
        self.runtime.shutdown()
        self.lock.close()
        self.pump()


class LiveTest:
    def __init__(self, root: Path, app):
        self.root = root
        self.app = app
        self.m = TestMachine(root, "manager", 51875, 51876, 51879, 51877, 51887)
        self.device = TestDevice(root, NAME).use(self.m)
        self.gui: RoomsGui | None = None
        self.results: list[tuple[str, bool, str]] = []
        self.client_id = ""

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

    def rooms(self):
        page = self.window.rooms_page
        page.refresh()
        return page

    def requests(self):
        page = self.window.security_page
        page.refresh()
        return page

    # ------------------------------------------------------------------ βήματα
    def s01(self):
        self.m.create_identity()
        self.gui = RoomsGui(self.m, self.app)
        nav = self.window.nav_buttons
        return (nav["rooms"].isEnabled() and nav["security"].isEnabled()), \
            "μενού «Αίθουσες» και «Ασφάλεια» ενεργά"

    def s02(self):
        self.window.show_page("security")
        rc = self.device.enroll(self.m.cert)
        page = self.window.security_page
        row = self.gui.wait(lambda: next(iter(self.requests().request_rows.values()), None),
                            timeout=15)
        self.client_id = self.device.client_id or ""
        if row is None:
            return False, f"εγγραφή rc {rc}, καμία κάρτα"
        self.gui.pump(0.3)
        wide = row.width() > page.scroll.viewport().width() - 40
        same_line = abs(row.ago.geometry().center().y() - row.tag.geometry().center().y()) < 6
        self.gui.screenshot("01-aitiseis")
        return (rc == 0 and page.tab_requests.isChecked() and wide and same_line
                and row.title.text() == room_title(ROOM, NAME)), (
                    f"rc {rc}, tab «{page.tab_requests.text()}», πλάτος κάρτας {row.width()}"
                    f"/{page.scroll.viewport().width()}, ίδια γραμμή {same_line}, "
                    f"τίτλος «{row.title.text()}», δεξιά «{row.ago.text()}»")

    def s03(self):
        self.device.start(self.m.cert)
        self.window.show_page("rooms")
        online = self.gui.wait(lambda: (row := self.rooms().computer_rows.get(
            self.client_id)) is not None and row.state.text() == "Online", timeout=40)
        page = self.window.rooms_page
        self.gui.screenshot("02-aithouses")
        totals = page.totals.text()
        return (bool(online) and self.window.page_title.text() == "Αίθουσες"
                and totals == "1 υπολογιστής · 1 αίθουσα · 1 online"), (
                    f"τίτλος «{self.window.page_title.text()}», «{totals}»")

    def s04(self):
        # Η Ασφάλεια δεν έχει πια λίστα υπολογιστών.
        page = self.window.security_page
        gone = not hasattr(page, "computer_rows") and not hasattr(page, "room_cards")
        return gone and page.tab_requests.text() == "Αιτήσεις", \
            f"tabs «{page.tab_requests.text()}» / «{page.tab_certificates.text()}»"

    def s05(self):
        self.window.show_page("rooms")
        self.gui.texts = ["Board9"]
        self.rooms().computer_rows[self.client_id].actions["rename"].trigger()
        entry = self.gui.trust.registry.approved_entry(self.client_id) or {}
        row = self.rooms().computer_rows.get(self.client_id)
        return entry.get("name") == "Board9" and row is not None \
            and row.name.full_text == "Board9", f"μητρώο «{entry.get('name')}»"

    def s06(self):
        self.gui.texts = ["C2627-Γ9"]
        self.rooms().room_headers[ROOM].actions["rename_room"].trigger()
        entry = self.gui.trust.registry.approved_entry(self.client_id) or {}
        return entry.get("room") == "C2627-Γ9" and "C2627-Γ9" in self.rooms().room_headers, \
            f"μητρώο «{entry.get('room')}»"

    def s07(self):
        # Καταγραφές: η κάρτα υπάρχει ακόμη → Ασφάλεια, τονισμένη.
        self.window.show_page("logs")
        logs = self.window.logs_page
        logs.refresh(force=True)
        row = next((r for r in logs.rows if r.get("event") == "approved"), None)
        if row is None:
            return False, "καμία γραμμή «Εγκρίθηκε αυτόματα»"
        logs.open_computer(row)
        self.gui.pump(0.3)
        card = self.window.security_page.request_rows.get(row["ref"])
        ok = (self.window.current_page == "security" and card is not None
              and card.property("focused") == "true")
        self.gui.screenshot("03-katagrafi-aitisi")
        return ok, f"σελίδα «{self.window.current_page}», κάρτα τονισμένη {ok}"

    def s08(self):
        # «Εντάξει» → η κάρτα φεύγει· το ίδιο κλικ ανοίγει τις Αίθουσες με τον υπολογιστή.
        page = self.requests()
        row_ok = next(iter(page.request_rows.values()))
        row_ok.ok.click()
        self.gui.pump(0.2)
        self.window.show_page("logs")
        logs = self.window.logs_page
        logs.refresh(force=True)
        row = next(r for r in logs.rows if r.get("event") == "approved")
        logs.open_computer(row)
        self.gui.pump(0.3)
        pc = self.window.rooms_page.computer_rows.get(self.client_id)
        ok = (not page.request_rows and self.window.current_page == "rooms"
              and pc is not None and pc.property("focused") == "true")
        self.gui.screenshot("04-katagrafi-ypologistis")
        return ok, f"σελίδα «{self.window.current_page}», υπολογιστής τονισμένος {ok}"

    def s09(self):
        # Εφεδρικός: στις Αίθουσες λουκέτο και κανένα ⋮.
        self.window.show_page("security")
        self.window.security_page.show_tab("Πιστοποιητικά")
        self.gui.answers = ["accept"]
        self.window.security_page.role_card.role_button.click()
        self.gui.pump(0.5)
        self.window.refresh_role()
        self.window.show_page("rooms")
        self.gui.pump(0.3)
        page = self.rooms()
        menus = [r.menu_button for r in page.computer_rows.values()]
        menus += [h.menu_button for h in page.room_headers.values()]
        locked = (page.computers_lock.isVisible() and bool(menus)
                  and not any(b.isVisible() for b in menus))
        self.gui.screenshot("05-efedrikos")
        return locked, f"λουκέτο {page.computers_lock.isVisible()}, {len(menus)} μενού κρυφά"

    def s10(self):
        # Πίσω σε Κύριο: τα ⋮ επιστρέφουν.
        self.window.show_page("security")
        self.window.security_page.show_tab("Πιστοποιητικά")
        self.gui.answers = ["accept"]
        self.window.security_page.role_card.role_button.click()
        self.gui.pump(0.5)
        self.window.refresh_role()
        self.window.show_page("rooms")
        self.gui.pump(0.3)
        page = self.rooms()
        menus = [r.menu_button for r in page.computer_rows.values()]
        shown = bool(menus) and all(b.isVisible() for b in menus)
        return shown and not page.computers_lock.isVisible(), f"μενού ορατά {shown}"

    def run(self) -> int:
        steps = [
            ("Manager με GUI: μενού «Αίθουσες»", self.s01),
            ("Εγγραφή με κωδικό: κάρτα στις «Αιτήσεις» σε όλο το πλάτος, χρόνος πάνω δεξιά",
             self.s02),
            ("Σύνδεση Client: ο υπολογιστής στη σελίδα «Αίθουσες», Online", self.s03),
            ("Η Ασφάλεια δεν έχει πια λίστα υπολογιστών", self.s04),
            ("⋮ → Μετονομασία υπολογιστή από τις Αίθουσες", self.s05),
            ("⋮ → Μετονομασία αίθουσας από τις Αίθουσες", self.s06),
            ("Καταγραφές → κάρτα στις «Αιτήσεις» όσο υπάρχει", self.s07),
            ("Καταγραφές → υπολογιστής στις «Αίθουσες» μετά το «Εντάξει»", self.s08),
            ("Εφεδρικός: λουκέτο και χωρίς ⋮ στις Αίθουσες", self.s09),
            ("Πίσω σε Κύριο: τα ⋮ επιστρέφουν", self.s10),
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
    root = Path(tempfile.mkdtemp(prefix="sch-intercom-rooms-"))
    print(f"Προσωρινός φάκελος: {root}", flush=True)
    try:
        return LiveTest(root, app).run()
    finally:
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(main())
