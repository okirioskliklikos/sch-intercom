"""Αυτόματη πραγματική δοκιμή της σελίδας «Ασφάλεια» (GUI Director) σε δύο υπολογιστές.

Στο Linux ανοίγει το πραγματικό παράθυρο Director (PySide6) και η δοκιμή το οδηγεί
όπως ο διαχειριστής: μενού, κωδικός εγκατάστασης, κάρτες «Εγκρίθηκε αυτόματα»
με «Εντάξει»/«Εντάξει σε όλες», μενού «⋮», ανάκληση με νέο κωδικό.
Ο Client στα Windows είναι ο ίδιος με το tools/mtls_live_test (ίδια εντολή).
Χρησιμοποιούνται προσωρινά κλειδιά/μητρώο: η κανονική εγκατάσταση δεν αγγίζεται.
Οι διάλογοι «Αλλαγή αίθουσας»/«Μετονομασία»/«Ανάκληση» απαντώνται από τη δοκιμή
(στην «Ανάκληση» μένει η προεπιλογή: και νέος κωδικός εγκατάστασης).

    Linux:    tools/security_gui_live_test.sh
    Windows:  powershell -ExecutionPolicy Bypass -File tools\\mtls_live_test.ps1

Στιγμιότυπα της σελίδας γράφονται στο ~/sch-intercom-test-screens/.
"""
from __future__ import annotations

import argparse
import json
import os
from functools import partial
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.install_code_support import TEST_CODE, enrollment_server  # noqa: E402
from tools.mtls_live_test import (ClientRun, DirectorRun, OTHER_ROOM, RENAMED,  # noqa: E402
                                  ROOM, WRONG_CODE)

NAME = "Board1"
SCREENS = Path.home() / "sch-intercom-test-screens"


class Gui:
    """Εκτέλεση συναρτήσεων στο νήμα του Qt από το νήμα της δοκιμής."""

    def __init__(self):
        from PySide6.QtCore import QObject, Qt, Signal

        class Invoker(QObject):
            call = Signal(object)

        self.invoker = Invoker()
        self.invoker.call.connect(lambda job: job(), Qt.ConnectionType.QueuedConnection)

    def __call__(self, fn, timeout: float = 30.0):
        if threading.current_thread() is threading.main_thread():
            return fn()
        done = threading.Event()
        box: dict = {}

        def job():
            try:
                box["value"] = fn()
            except BaseException as exc:  # αναφέρεται στο νήμα της δοκιμής
                box["error"] = exc
            finally:
                done.set()

        self.invoker.call.emit(job)
        if not done.wait(timeout):
            raise TimeoutError("Το παράθυρο δεν απάντησε")
        if "error" in box:
            raise box["error"]
        return box.get("value")


class SecurityGuiRun(DirectorRun):
    def __init__(self, work: Path, gui: Gui, app):
        super().__init__(work)
        self.gui = gui
        self.app = app
        self.runtime = None
        self.answers: list[str | None] = []
        self.dialogs: list = []
        self.exit_code = 1

    # ------------------------------------------------------------ Director GUI
    def start_gui(self) -> None:
        from director.main import RegistryTrust, accept_clients, stream_microphone
        from director.qt_gui import GuiRuntime
        from director.security import LastSeenStore, last_seen_path
        from shared.audio import DEFAULT_PORT
        from shared.client_registry import SignedClientRegistry
        from shared.discovery import DISCOVERY_PORT
        from shared.enrollment import ENROLL_PORT

        def build():
            registry = SignedClientRegistry(self.registry, self.cert, self.key)
            trust = RegistryTrust(registry, self.cert, self.key)
            enrollment, approvals = enrollment_server(self.cert, self.key, trust,
                                                      self.registry, port=ENROLL_PORT)
            args = SimpleNamespace(host="0.0.0.0", port=DEFAULT_PORT,
                                   discovery_port=DISCOVERY_PORT,
                                   director_id_file=self.director_id, device=None,
                                   latency="low", registry_file=self.registry,
                                   tls_cert=self.cert, tls_key=self.key)
            secure_accept = partial(accept_clients, tls_context=trust.context(),
                                    registry=registry, context_provider=trust.context)
            options = {"ask_text": self._ask_text, "confirm": lambda *_: True,
                       "dialog_hook": self._dialog,
                       "warn": lambda text: print(f"    [Προειδοποίηση] {text}", flush=True)}
            runtime = GuiRuntime(args, accept_clients=secure_accept,
                                 stream_microphone=stream_microphone, enrollment=enrollment,
                                 trust=trust, last_seen=LastSeenStore(
                                     last_seen_path(self.registry)),
                                 security_options=options, approvals=approvals)
            window = runtime.start()
            window.resize(max(window.width(), 1200), max(window.height(), 720))
            window.show()
            return runtime

        self.runtime = self.gui(build)

    def stop_gui(self) -> None:
        if self.runtime is not None:
            runtime, self.runtime = self.runtime, None
            self.gui(runtime.shutdown)

    def _dialog(self, dialog) -> bool:
        """Διάλογοι της σελίδας (π.χ. «Ανάκληση»): αποδοχή με τις προεπιλογές."""
        self.dialogs.append(dialog)
        return True

    def _ask_text(self, title, label, value):
        print(f"    [Διάλογος] {title}: {value!r} → {self.answers[0]!r}", flush=True)
        return self.answers.pop(0)

    @property
    def window(self):
        return self.runtime.window

    @property
    def page(self):
        return self.runtime.window.security_page

    @property
    def rooms(self):
        """Σελίδα «Αίθουσες»: οι εγγεγραμμένοι υπολογιστές (απόφαση χρήστη 3/12/2026)."""
        return self.runtime.window.rooms_page

    def refreshed(self, fn):
        """Ανανέωση των σελίδων και ανάγνωση κατάστασης στο νήμα του Qt."""
        def job():
            self.page.refresh()
            self.rooms.refresh()
            return fn()
        return self.gui(job)

    def wait(self, fn, timeout: float = 20.0):
        deadline = time.monotonic() + timeout
        while True:
            value = self.refreshed(fn)
            if value or time.monotonic() > deadline:
                return value
            time.sleep(0.25)

    def screenshot(self, name: str) -> None:
        SCREENS.mkdir(parents=True, exist_ok=True)
        path = SCREENS / f"{name}.png"
        self.gui(lambda: self.window.grab().save(str(path)))
        print(f"    Στιγμιότυπο: {path}", flush=True)

    def card_for(self, room: str, name: str):
        """Κάρτα «Εγκρίθηκε αυτόματα» στις «Αιτήσεις» (ή None)."""
        for row in self.page.request_rows.values():
            if row.request.auto and row.request.room == room and row.request.name == name:
                return row
        return None

    def cards(self) -> int:
        return sum(row.request.auto for row in self.page.request_rows.values())

    def _computer_state(self, client_id: str):
        """Στο νήμα του Qt: τι δείχνει η σελίδα για έναν υπολογιστή (ή None)."""
        row = self.rooms.computer_rows.get(client_id)
        if row is None:
            return None
        return {"room": row.computer.room, "name": row.computer.name,
                "online": row.computer.online, "state": row.state.text(),
                "totals": self.rooms.totals.text()}

    def computer(self, client_id: str):
        return self.refreshed(lambda: self._computer_state(client_id))

    def install_gui(self, name: str = NAME, profile: str = "gui", code: str = TEST_CODE):
        """Εγγραφή από τα Windows με τον κωδικό εγκατάστασης· η κάρτα της (ή None)."""
        reply = self.ask_client("install", profile=profile, room=ROOM, name=name, code=code)
        row = self.wait(lambda: self.card_for(ROOM, name), timeout=10 if reply["rc"] == 0 else 2)
        return reply, row

    # ------------------------------------------------------------ βήματα
    def steps(self) -> None:
        from director.security import TEXT_JUST_NOW, TEXT_NEVER

        def ago_like(state):  # «μόλις τώρα» κάτω από 1 λεπτό, μετά «πριν N …»
            return state == TEXT_JUST_NOW or state.startswith("πριν ")

        self.start_gui()

        # 1. Μενού → Ασφάλεια
        def open_page():
            self.window.nav_buttons["security"].click()
            page = self.page
            return (self.window.current_page, self.window.page_title.text(),
                    page.tab_requests.isChecked(), page.tab_certificates.isEnabled(),
                    hasattr(page, "port_button"), page.code_card is not None)
        state = self.gui(open_page)
        self.result("1. Μενού «Ασφάλεια»: σελίδα, tabs, χωρίς κουμπί θύρας, "
                    "κάρτα «Κωδικός εγκατάστασης»",
                    state == ("security", "Ασφάλεια", True, True, False, True), f"{state}")

        # 2. Η θύρα εγγραφής είναι ανοιχτή από την εκκίνηση (απόφαση 22/11/2026)
        def port_state():
            return self.runtime.enrollment.is_open, self.page.port_notice.isVisible()
        state = self.gui(port_state)
        self.result("2. Θύρα εγγραφής ανοιχτή από την εκκίνηση, χωρίς προειδοποίηση",
                    state == (True, False), f"{state}")

        # 3. Λάθος κωδικός εγκατάστασης: καμία κάρτα, καμία εγγραφή
        reply, row = self.install_gui(code=WRONG_CODE)
        first_id = reply["client_id"]
        self.result("3. Λάθος κωδικός εγκατάστασης: καμία κάρτα, καμία εγγραφή",
                    reply["rc"] == 3 and row is None and self.gui(self.cards) == 0
                    and (first_id is None or
                         self.runtime.trust.registry.approved_entry(first_id) is None),
                    f"rc {reply['rc']}")

        # 4. Σωστός κωδικός → κάρτα «Εγκρίθηκε αυτόματα»· ο κωδικός δεν φαίνεται
        reply, row = self.install_gui()
        board_id = reply["client_id"]
        texts = self.gui(self.page.visible_texts) if row else []
        reason = self.gui(lambda: row.reason.text()) if row else ""
        self.result("4. Σωστός κωδικός: κάρτα «Εγκρίθηκε αυτόματα» στις «Αιτήσεις», "
                    "χωρίς τον κωδικό",
                    reply["rc"] == 0 and row is not None and "κωδικό εγκατάστασης" in reason
                    and not any(TEST_CODE in text for text in texts), f"«{reason}»")
        self.screenshot("1-auto-approved")

        # 5. «Εντάξει»: η κάρτα φεύγει, ο υπολογιστής είναι στους εγγεγραμμένους
        if row is not None:
            self.gui(row.ok.click)
        gone = self.wait(lambda: self.card_for(ROOM, NAME) is None, timeout=5)
        listed = self.computer(board_id)
        self.result("5. «Εντάξει»: η κάρτα φεύγει, ο υπολογιστής στους εγγεγραμμένους",
                    bool(gone) and listed is not None and listed["room"] == ROOM
                    and listed["state"] == TEXT_NEVER, f"{listed}")
        self.screenshot("2-approved")

        # 6. Ο υπολογιστής συνδέεται → Online
        self.ask_client("start_client", room=ROOM, new_key=False, profile="gui")
        online = self.wait(lambda: (self._computer_state(board_id) or {}).get("online"), timeout=40)
        listed = self.computer(board_id)
        self.result("6. Η εγκεκριμένη συσκευή συνδέεται: «Online», 1 online",
                    bool(online) and listed["state"] == "Online"
                    and listed["totals"] == "1 υπολογιστής · 1 αίθουσα · 1 online", f"{listed}")

        # 7. Μενού ⋮ → Αλλαγή αίθουσας
        self.answers = [OTHER_ROOM]
        self.gui(lambda: self.rooms.computer_rows[board_id].actions["room"].trigger())
        listed = self.computer(board_id)
        hints = self.ask_client("read_hints", profile="gui", room=OTHER_ROOM)["hints"]
        self.result("7. «Αλλαγή αίθουσας»: νέα ομάδα στη σελίδα και στον Client",
                    listed and listed["room"] == OTHER_ROOM and hints.get("room") == OTHER_ROOM
                    and self.gui(lambda: OTHER_ROOM in self.rooms.room_headers),
                    f"hints {hints}")

        # 8. Μενού ⋮ → Μετονομασία
        self.answers = [RENAMED]
        self.gui(lambda: self.rooms.computer_rows[board_id].actions["rename"].trigger())
        listed = self.computer(board_id)
        hints = self.ask_client("read_hints", profile="gui", name=RENAMED)["hints"]
        self.result("8. «Μετονομασία»: νέο όνομα στη σελίδα και στον Client",
                    listed and listed["name"] == RENAMED and hints.get("name") == RENAMED,
                    f"hints {hints}")
        self.screenshot("3-online")

        # 9. Αποσύνδεση → «πριν …» και αποθήκευση στο αρχείο
        self.ask_client("stop_client")
        offline = self.wait(lambda: not (self._computer_state(board_id) or {"online": True})["online"],
                            timeout=20)
        listed = self.computer(board_id)
        seen_file = self.registry.with_name("clients-last-seen.json")

        def saved_times():
            try:
                return json.loads(seen_file.read_text(encoding="utf-8"))["clients"]
            except (OSError, ValueError, KeyError):
                return {}
        deadline = time.monotonic() + 5  # το νήμα καταγραφής ενημερώνει ανά 1 s
        while board_id not in saved_times() and time.monotonic() < deadline:
            time.sleep(0.2)
        time.sleep(1.5)
        saved = saved_times()
        self.result("9. Αποσύνδεση: «μόλις τώρα/πριν …» και τελευταία σύνδεση στο αρχείο",
                    bool(offline) and ago_like(listed["state"])
                    and board_id in saved,
                    f"{listed and listed['state']} · στο αρχείο: {board_id in saved}")
        before = saved.get(board_id)

        # 10. Επανεκκίνηση Director: η τελευταία σύνδεση θυμάται
        self.stop_gui()
        self.start_gui()
        self.gui(lambda: self.window.show_page("security"))
        listed = self.computer(board_id)
        self.result("10. Μετά από επανεκκίνηση φαίνεται ακόμη η τελευταία σύνδεση",
                    listed is not None and ago_like(listed["state"])
                    and before is not None
                    and abs((self.runtime.last_seen.get(board_id) or 0) - before) < 2,
                    f"{listed and listed['state']}")
        self.screenshot("4-after-restart")

        # 11. Δύο νέες εγγραφές → «Εντάξει σε όλες»: φεύγουν οι κάρτες, μένουν εγκεκριμένοι
        first, _ = self.install_gui(name="PC1", profile="gui2")
        second, _ = self.install_gui(name="PC2", profile="gui3")
        both = self.wait(lambda: self.cards() == 2, timeout=10)
        visible = self.gui(lambda: self.page.dismiss_all_button.isVisible())
        self.screenshot("5-two-cards")
        self.gui(self.page.dismiss_all_button.click)
        cleared = self.wait(lambda: self.cards() == 0, timeout=5)
        registry = self.runtime.trust.registry
        self.result("11. «Εντάξει σε όλες»: φεύγουν οι κάρτες, οι υπολογιστές μένουν "
                    "εγκεκριμένοι",
                    bool(both) and visible and bool(cleared)
                    and registry.approved_entry(first["client_id"]) is not None
                    and registry.approved_entry(second["client_id"]) is not None)

        # 12. Ανάκληση από το μενού ⋮ με τον υπολογιστή συνδεδεμένο
        self.ask_client("start_client", room=ROOM, new_key=False, profile="gui")
        online = self.wait(lambda: (self._computer_state(board_id) or {}).get("online"), timeout=40)
        self.dialogs.clear()
        self.gui(lambda: self.rooms.computer_rows[board_id].actions["revoke"].trigger())
        removed = self.computer(board_id) is None
        new_code_default = bool(self.dialogs) and self.gui(
            lambda: self.dialogs[-1].new_code.isChecked())
        codes = self.runtime.enrollment.codes
        new_code = codes.info()["code"]

        def is_online():
            return any(cid == board_id and active
                       for cid, _r, active, _a in self.runtime.broadcaster.status_snapshot())
        dropped = self.wait(lambda: not is_online(), timeout=10)
        time.sleep(15)  # ο Client ξαναδοκιμάζει· πρέπει να απορρίπτεται
        stays_out = not self.gui(is_online)
        others = [self.runtime.trust.registry.approved_entry(c["client_id"]) is not None
                  for c in (first, second)]
        self.result("12. «Ανάκληση» (με νέο κωδικό): φεύγει, αποσυνδέεται, δεν ξαναμπαίνει· "
                    "οι άλλοι μένουν",
                    bool(online) and removed and bool(dropped) and stays_out
                    and new_code_default and new_code != TEST_CODE and all(others)
                    and self.runtime.trust.registry.approved_entry(board_id) is None,
                    f"νέος κωδικός προεπιλογή {new_code_default}, άλλοι {others}")
        self.ask_client("stop_client")

        # 13. Ο παλιός κωδικός δεν ισχύει πια· ο νέος εγκρίνει αυτόματα
        old, old_row = self.install_gui(name="Late1", profile="late1")
        fresh, fresh_row = self.install_gui(name="Late1", profile="late1", code=new_code)
        self.result("13. Μετά την ανάκληση: ο παλιός κωδικός απορρίπτεται, ο νέος εγκρίνει",
                    old["rc"] == 3 and old_row is None and fresh["rc"] == 0
                    and fresh_row is not None,
                    f"παλιός rc {old['rc']}, νέος rc {fresh['rc']}")
        self.screenshot("6-end")

    def run_steps(self) -> None:
        """Νήμα δοκιμής· το Qt τρέχει στο κύριο νήμα."""
        try:
            self.wait_client()
            self.steps()
        except Exception as exc:  # η δοκιμή αναφέρει, δεν κρύβει
            self.result("Απρόσμενο σφάλμα δοκιμής", False, f"{type(exc).__name__}: {exc}")
        finally:
            try:
                self.stop_gui()
            except Exception as exc:
                print(f"Σφάλμα κλεισίματος: {exc}", flush=True)
        passed = sum(ok for _, ok, _ in self.results)
        summary = f"ΣΥΝΟΛΟ: {passed}/{len(self.results)} PASS"
        print("\n" + "\n".join(f"{'PASS' if ok else 'FAIL'}  {name}"
                               for name, ok, _ in self.results), flush=True)
        print(summary, flush=True)
        try:
            self.channel.send(cmd="done", text=summary)
        except (OSError, AttributeError):
            pass
        self.exit_code = 0 if self.results and passed == len(self.results) else 1
        self.gui(self.app.quit)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("role", choices=("director", "client"))
    parser.add_argument("--director-host", default=None,
                        help="IP του Manager, αν δεν βρεθεί αυτόματα (μόνο client)")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="sch-security-gui-test-") as directory:
        work = Path(directory)
        print(f"Φάκελος δοκιμής (διαγράφεται στο τέλος): {work}", flush=True)
        if args.role == "client":
            return ClientRun(work, args.director_host).run()
        try:
            from director.qt_gui import create_application
        except ImportError as exc:
            print(f"Χρειάζεται PySide6: pip install -e .[gui] ({exc})", flush=True)
            return 2
        app = create_application()
        # Η επανεκκίνηση Director (βήμα 10) κλείνει προσωρινά το μοναδικό παράθυρο.
        app.setQuitOnLastWindowClosed(False)
        run = SecurityGuiRun(work, Gui(), app)
        threading.Thread(target=run.run_steps, daemon=True, name="security-gui-test").start()
        app.exec()
        return run.exit_code


if __name__ == "__main__":
    sys.exit(main())
