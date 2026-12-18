"""Αυτόματη πραγματική δοκιμή: Μηνύματα, 1ο κομμάτι (υποδομή).

Τρέχει στον υπολογιστή του Manager (κύριο σενάριο: Windows). Ανοίγει το πραγματικό
παράθυρο Director (PySide6) και ελέγχει, με τα πραγματικά κουμπιά και διαλόγους:

- ενεργοποίηση από Ρυθμίσεις → Εμφάνιση με ορισμό κωδικού, κρυπτογραφημένο αρχείο,
- το κλειδί του υπολογιστή (DPAPI στα Windows) και το αυτόματο άνοιγμα μετά από
  επανεκκίνηση, με τη σελίδα κλειδωμένη,
- ξεκλείδωμα, λάθος κωδικό, κλείδωμα στα 4 λεπτά αδράνειας και με το «Κλείδωμα»,
- αλλαγή κωδικού, αλλοιωμένο αρχείο, απενεργοποίηση και επανενεργοποίηση.

Τα 4 λεπτά μετρούν με ρολόι της δοκιμής (δεν περιμένει 4 λεπτά). Μόνο προσωρινός
φάκελος (``%TEMP%\\sch-messages-test-*``): η πραγματική εγκατάσταση
(``%USERPROFILE%\\.school-intercom``) δεν αγγίζεται. Δεν χρειάζεται δίκτυο ή Client.

    Windows:  powershell -ExecutionPolicy Bypass -File tools\\messages_live_test.ps1
    Linux:    tools/messages_live_test.sh
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

PASSWORD = "sxoleio-2026"
NEW_PASSWORD = "neos-kodikos-27"
TOTAL = 15


class _Broadcaster:
    def status_snapshot(self):
        return []

    def set_targets(self, **_kwargs):
        pass

    def publish(self, *_args):
        pass


def _stream(_gate, *, stop, ready_callback, level_callback, **_kwargs):
    ready_callback()
    while not stop.wait(0.05):
        level_callback(0.0)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class LiveTest:
    def __init__(self, base: Path, app):
        self.base = base
        self.app = app
        self.results: list[tuple[str, bool, str]] = []
        self.folder = base / "manager"
        self.folder.mkdir()
        self.settings = self.folder / "director-gui.json"
        self.clock = Clock()
        self.answers: list = []
        self.dialogs: list = []
        self.window = None
        self.store = None

    # ------------------------------------------------------------ βοηθητικά
    def result(self, name: str, ok: bool, detail: str = "") -> None:
        self.results.append((name, ok, detail))
        text = f"{'PASS' if ok else 'FAIL'} {len(self.results):02d}/{TOTAL}: {name}"
        print(f"\n=== {text}" + (f" — {detail}" if detail else "") + "\n", flush=True)

    def step(self, name: str, action) -> None:
        try:
            outcome = action()
            ok, detail = outcome if isinstance(outcome, tuple) else (bool(outcome), "")
        except Exception as exc:  # η δοκιμή αναφέρει, δεν κρύβει
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        self.result(name, ok, detail)

    def settle(self, rounds: int = 6) -> None:
        for _ in range(rounds):
            self.app.processEvents()

    def hook(self, dialog) -> None:
        from PySide6.QtWidgets import QDialog
        self.dialogs.append(dialog)
        dialog.show()
        self.settle()
        answer = self.answers.pop(0) if self.answers else None
        if answer is not None:
            for edit, value in zip(dialog.edits, answer):
                edit.setText(value)
            self.settle()
            dialog.ok.click()
            self.settle()
        if dialog.result() != QDialog.DialogCode.Accepted:
            dialog.reject()

    def open_window(self):
        """Όπως το GuiRuntime: open_messages_store και μετά το παράθυρο."""
        from director.gui import DirectorMicrophone
        from director.qt_gui import DirectorWindow, open_messages_store, release_window
        if self.window is not None:
            self.window.close()
            release_window(self.window)
            self.settle()
        self.store = open_messages_store(self.folder, self.settings)
        broadcaster = _Broadcaster()
        self.window = DirectorWindow(
            broadcaster, DirectorMicrophone(_stream, broadcaster),
            maintenance=self.maintenance, layout_settings=self.settings,
            maintenance_options={"dialog_hook": self.hook, "layout_settings": self.settings},
            messages=self.store, messages_options={"clock": self.clock,
                                                   "dialog_hook": self.hook})
        self.window.resize(1366, 900)
        self.window.show()
        self.settle()
        return self.window

    def toggle(self, wanted: bool, *answer: str) -> bool:
        self.answers.append(list(answer) if answer else None)
        self.window.show_page("settings")
        self.window.settings_page.show_tab("Εμφάνιση")
        self.settle()
        check = self.window.settings_page.messages_check
        check.setChecked(wanted)
        self.settle()
        return check.isChecked() == wanted

    def page(self):
        self.window.show_page("messages")
        self.settle()
        return self.window.messages_page

    def unlock(self, password: str) -> bool:
        page = self.page()
        page.password.setText(password)
        self.settle()
        page.unlock_button.click()
        self.settle()
        return not page.locked

    # ------------------------------------------------------------ βήματα
    def s01_enable(self):
        from director.messages_store import FILE_NAME
        if self.window.nav_buttons["messages"].isVisible():
            return False, "το «Μηνύματα» φαίνεται πριν την ενεργοποίηση"
        if not self.toggle(True, PASSWORD, PASSWORD):
            return False, "το κουτάκι δεν έμεινε ενεργό: " + self.dialogs[-1].error.text()
        exists = (self.folder / FILE_NAME).is_file()
        visible = self.window.nav_buttons["messages"].isVisible()
        saved = json.loads(self.settings.read_text(encoding="utf-8")).get("messages_enabled")
        return exists and visible and saved is True, \
            f"αρχείο={exists}, μενού={visible}, director-gui.json={saved}"

    def s02_encrypted(self):
        raw = self.store.path.read_bytes()
        leaks = [m for m in (b"password_changed", PASSWORD.encode())
                 if m in raw]
        outer = json.loads(raw)
        header = outer["header"]
        ok = (not leaks and header["cipher"] == "AES-256-GCM"
              and header["kdf"]["iterations"] >= 310_000)
        return ok, (f"{len(raw)} bytes, {header['cipher']}, PBKDF2 "
                    f"{header['kdf']['iterations']} επαναλήψεις, χωρίς απλό κείμενο={not leaks}")

    def s03_machine_key(self):
        from director import messages_store as ms
        stored = self.store.key_path.read_bytes()
        key = self.store._key
        if os.name == "nt":
            from shared.device_identity import _dpapi
            ok = stored != key and _dpapi(stored, unprotect=True) == key
            return ok, f"messages.key με DPAPI ({len(stored)} bytes, όχι το κλειδί)"
        mode = oct(self.store.key_path.stat().st_mode & 0o777)
        return stored == key and mode == "0o600" and not ms._WINDOWS, \
            f"Linux ανάπτυξης: κλειδί σε αρχείο {mode} (DPAPI μόνο στα Windows)"

    def s04_locked_wrong(self):
        page = self.page()
        if not page.locked:
            return False, "η σελίδα δεν ξεκίνησε κλειδωμένη"
        opened = self.unlock("lathos-kodikos")
        return (not opened and page.error.isVisible()
                and page.error.text() == "Λάθος κωδικός"), "«Λάθος κωδικός», μένει κλειδωμένη"

    def s05_unlock(self):
        opened = self.unlock(PASSWORD)
        page = self.window.messages_page
        tab = page.current_tab
        page.show_tab("Ρυθμίσεις")
        return opened and tab == "Εκπαιδευτικοί" and page.password.text() == "", \
            f"καρτέλα «{tab}», τελευταία αλλαγή {page.facts.values['changed'].text()}"

    def s06_idle_lock(self):
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtWidgets import QApplication
        page = self.window.messages_page
        self.clock.now += 3 * 60
        page.poll()
        still_open = not page.locked
        event = QMouseEvent(QEvent.Type.MouseMove, QPointF(40, 40), QPointF(40, 40),
                            Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                            Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(self.window, event)
        self.clock.now += 3 * 60
        page.poll()
        after_activity = not page.locked
        self.clock.now += 61
        page.poll()
        self.settle()
        return still_open and after_activity and page.locked, \
            "3′ ανοιχτή, κίνηση ποντικιού, +3′ ανοιχτή, +4′ χωρίς κίνηση κλειδωμένη"

    def s07_padlock(self):
        if not self.unlock(PASSWORD):
            return False, "δεν ξεκλείδωσε"
        page = self.window.messages_page
        page.lock_button.click()
        self.settle()
        return page.locked and page.password.text() == "", "«Κλείδωμα» → οθόνη κωδικού"

    def s08_change_password(self):
        self.unlock(PASSWORD)
        page = self.window.messages_page
        self.answers.append([PASSWORD, NEW_PASSWORD, NEW_PASSWORD])
        page.change_button.click()
        self.settle()
        page.lock()
        old = self.unlock(PASSWORD)
        new = self.unlock(NEW_PASSWORD)
        return (not old) and new, f"παλιός απορρίπτεται={not old}, νέος ανοίγει={new}"

    def s09_restart(self):
        self.open_window()
        auto = self.store.unlocked
        visible = self.window.nav_buttons["messages"].isVisible()
        page = self.page()
        return auto and visible and page.locked, \
            f"υπηρεσία ανοιχτή χωρίς κωδικό={auto}, μενού={visible}, σελίδα κλειδωμένη={page.locked}"

    def s10_tampered(self):
        from director.messages_store import MessagesStore
        copy_dir = self.base / "tampered"
        copy_dir.mkdir()
        shutil.copy2(self.store.path, copy_dir / self.store.path.name)
        shutil.copy2(self.store.key_path, copy_dir / self.store.key_path.name)
        target = copy_dir / self.store.path.name
        outer = json.loads(target.read_text(encoding="utf-8"))
        data = bytearray(outer["data"].encode())
        data[10] = ord("A") if data[10] != ord("A") else ord("B")
        outer["data"] = data.decode()
        target.write_text(json.dumps(outer), encoding="utf-8")
        other = MessagesStore(copy_dir)
        auto = other.auto_unlock()
        check = other.check_password(NEW_PASSWORD)
        return not auto and not check, "αλλοιωμένο αρχείο: δεν ανοίγει ούτε με κλειδί ούτε με κωδικό"

    def s11_disable_wrong(self):
        changed = self.toggle(False, "lathos-kodikos")
        error = self.dialogs[-1].error.text()
        return (not changed and self.store.unlocked
                and self.window.nav_buttons["messages"].isVisible()
                and error == "Λάθος κωδικός"), f"μένει ενεργό, «{error}»"

    def s12_disable(self):
        if not self.toggle(False, NEW_PASSWORD):
            return False, self.dialogs[-1].error.text()
        hidden = not self.window.nav_buttons["messages"].isVisible()
        data = self.store.path.is_file()
        key = self.store.key_path.exists()
        return hidden and data and not key and not self.store.unlocked, \
            f"κρυφό μενού={hidden}, δεδομένα μένουν={data}, κλειδί υπολογιστή σβήστηκε={not key}"

    def s13_restart_disabled(self):
        self.open_window()
        return (not self.store.unlocked and not self.window.nav_buttons["messages"].isVisible()
                and not self.window.settings_page.messages_check.isChecked()), \
            "μετά την επανεκκίνηση: ανενεργά, κλειστή υπηρεσία"

    def s14_reenable(self):
        before = len(self.dialogs)
        if not self.toggle(True, NEW_PASSWORD):
            return False, self.dialogs[-1].error.text()
        dialog = self.dialogs[before]
        existing = dialog.existing and len(dialog.edits) == 1
        changed = self.store.password_changed()
        return existing and self.store.unlocked and changed is not None, \
            f"ζητήθηκε ο υπάρχων κωδικός (1 πεδίο)={existing}, ίδια δεδομένα (αλλαγή κωδικού " \
            f"{changed:%d/%m %H:%M})"

    def s15_screens(self):
        """Στιγμιότυπα για οπτικό έλεγχο: Εμφάνιση, κλειδωμένη, ανοιχτή σελίδα."""
        screens = Path.home() / "sch-intercom-test-screens"
        screens.mkdir(exist_ok=True)
        saved = []
        self.window.show_page("settings")
        self.window.settings_page.show_tab("Εμφάνιση")
        self.settle(12)
        for name, prepare in (("minimata-emfanisi", lambda: None),
                              ("minimata-kleidomeno", lambda: self.page().lock()),
                              ("minimata-rythmiseis", lambda: (
                                  self.unlock(NEW_PASSWORD),
                                  self.window.messages_page.show_tab("Ρυθμίσεις")))):
            prepare()
            self.settle(12)
            path = screens / f"{name}.png"
            self.window.grab().save(str(path))
            saved.append(path.name)
        return all((screens / n).is_file() for n in saved), f"{screens}: {', '.join(saved)}"

    def run(self) -> int:
        from director.maintenance import MaintenanceModel
        from director.tls_identity import create_director_identity
        from shared.client_registry import SignedClientRegistry
        tls = self.folder / "tls"
        tls.mkdir()
        cert, key = tls / "director-tls.crt", tls / "director-tls.key"
        create_director_identity(cert, key)
        registry = self.folder / "clients-registry.json"
        SignedClientRegistry(registry, cert, key)
        self.maintenance = MaintenanceModel(registry, cert, key)
        self.open_window()
        steps = [
            ("Ενεργοποίηση από Ρυθμίσεις → Εμφάνιση με ορισμό κωδικού", self.s01_enable),
            ("Το αρχείο Μηνυμάτων είναι κρυπτογραφημένο (AES-256-GCM)", self.s02_encrypted),
            ("Κλειδί υπολογιστή για αυτόματο άνοιγμα (DPAPI στα Windows)", self.s03_machine_key),
            ("Σελίδα κλειδωμένη· λάθος κωδικός απορρίπτεται", self.s04_locked_wrong),
            ("Σωστός κωδικός ανοίγει τη σελίδα", self.s05_unlock),
            ("Αυτόματο κλείδωμα στα 4 λεπτά αδράνειας", self.s06_idle_lock),
            ("Κουμπί «Κλείδωμα»", self.s07_padlock),
            ("Αλλαγή κωδικού σελίδας", self.s08_change_password),
            ("Επανεκκίνηση: υπηρεσία ανοιχτή, σελίδα κλειδωμένη", self.s09_restart),
            ("Αλλοιωμένο αρχείο δεν ανοίγει", self.s10_tampered),
            ("Απενεργοποίηση με λάθος κωδικό απορρίπτεται", self.s11_disable_wrong),
            ("Απενεργοποίηση: κρύβεται, τα δεδομένα μένουν", self.s12_disable),
            ("Επανεκκίνηση με ανενεργά Μηνύματα", self.s13_restart_disabled),
            ("Επανενεργοποίηση με τον υπάρχοντα κωδικό", self.s14_reenable),
            ("Στιγμιότυπα για οπτικό έλεγχο", self.s15_screens),
        ]
        for name, action in steps:
            self.step(name, action)
        from director.qt_gui import release_window
        self.window.close()
        release_window(self.window)
        self.settle()
        passed = sum(ok for _, ok, _ in self.results)
        print(f"\nΣΥΝΟΛΟ: {passed}/{TOTAL} PASS", flush=True)
        for index, (name, ok, detail) in enumerate(self.results, 1):
            if not ok:
                print(f"  FAIL {index:02d}: {name} — {detail}")
        return 0 if passed == TOTAL else 1


def main() -> int:
    from shared.ui.offscreen import use_offscreen
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        use_offscreen()
    from director.qt_gui import create_application
    app = create_application()
    base = Path(tempfile.mkdtemp(prefix="sch-messages-test-"))
    print(f"Προσωρινός φάκελος: {base}", flush=True)
    try:
        return LiveTest(base, app).run()
    finally:
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
