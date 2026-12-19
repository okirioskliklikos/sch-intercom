"""Αυτόματη πραγματική δοκιμή: Μηνύματα → Εκπαιδευτικοί (2ο κομμάτι).

Τρέχει στον υπολογιστή του Manager (κύριο σενάριο: Windows). Ανοίγει το πραγματικό
παράθυρο Director (PySide6), ενεργοποιεί τα Μηνύματα σε προσωρινό φάκελο και ελέγχει,
με τα πραγματικά κουμπιά, μενού ⋮ και διαλόγους της καρτέλας «Εκπαιδευτικοί»:

- νέο λογαριασμό με αυτόματο όνομα χρήστη (πρώτο γράμμα ονόματος + επώνυμο) και τυχαίο
  8ψήφιο αρχικό κωδικό, αποθηκευμένο μόνο ως hash μέσα στο κρυπτογραφημένο αρχείο,
- επανεκκίνηση (αυτόματο άνοιγμα με το κλειδί του υπολογιστή, DPAPI στα Windows),
- έναν εκπαιδευτικό ανά τμήμα, μοναδικό όνομα χρήστη, επεξεργασία, νέο κωδικό,
  απενεργοποίηση/ενεργοποίηση και διαγραφή,
- στιγμιότυπα για οπτικό έλεγχο (``%USERPROFILE%\\sch-intercom-test-screens``).

Μόνο προσωρινός φάκελος (``%TEMP%\\sch-teachers-test-*``): η πραγματική εγκατάσταση δεν
αγγίζεται. Δεν χρειάζεται δίκτυο ή Client. Τα ονόματα είναι φανταστικά.

    Windows:  powershell -ExecutionPolicy Bypass -File tools\\teachers_live_test.ps1
    Linux:    tools/teachers_live_test.sh
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import sys
import tempfile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.messages_live_test import Clock, _Broadcaster, _stream  # noqa: E402

PASSWORD = "sxoleio-2026"
TOTAL = 13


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
        self.code = ""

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

    def hook(self, dialog) -> int:
        """Διάλογοι: η επόμενη απάντηση είναι λίστα κωδικών (διάλογοι κωδικού σελίδας)
        ή συνάρτηση που συμπληρώνει τον διάλογο· None = Άκυρο."""
        from PySide6.QtWidgets import QDialog
        self.dialogs.append(dialog)
        dialog.show()
        self.settle()
        answer = self.answers.pop(0) if self.answers else None
        if callable(answer):
            answer(dialog)
            self.settle()
        elif answer is not None:
            for edit, value in zip(dialog.edits, answer):
                edit.setText(value)
            self.settle()
            dialog.ok.click()
            self.settle()
        if dialog.result() != QDialog.DialogCode.Accepted:
            dialog.reject()
        return dialog.result()

    def open_window(self):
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

    def page(self):
        self.window.show_page("messages")
        self.settle()
        return self.window.messages_page

    def unlock(self) -> bool:
        page = self.page()
        if page.locked:
            page.password.setText(PASSWORD)
            page.unlock_button.click()
            self.settle()
            # Το ξεκλείδωμα ανοίγει τους «Μαθητές» (πρώτη καρτέλα από το PR 140).
            page.show_tab("Εκπαιδευτικοί")
            self.settle()
        return not page.locked

    @property
    def panel(self):
        return self.window.messages_page.teachers_panel

    @property
    def teachers(self):
        return self.window.messages_page.teachers

    @staticmethod
    def fill(surname: str, first: str, section: str = "", username: str | None = None,
             keep: dict | None = None):
        def run(dialog):
            dialog.surname.setText(surname)
            dialog.surname.textEdited.emit(surname)
            dialog.first_name.setText(first)
            dialog.first_name.textEdited.emit(first)
            if username is not None:
                dialog.username.setText(username)
                dialog.username.textEdited.emit(username)
            dialog.section.setText(section)
            if keep is not None:
                keep["username"] = dialog.username.text()
                keep["code"] = dialog.code.text() if dialog.code is not None else ""
            dialog.ok.click()
        return run

    def menu(self, username: str, action: str) -> None:
        self.panel.row(username).actions[action].trigger()
        self.settle()

    # ------------------------------------------------------------ βήματα
    def s01_enable_empty(self):
        self.answers.append([PASSWORD, PASSWORD])
        self.window.show_page("settings")
        self.window.settings_page.show_tab("Εμφάνιση")
        self.window.settings_page.messages_check.setChecked(True)
        self.settle()
        if not self.unlock():
            return False, "η σελίδα δεν ξεκλείδωσε"
        page = self.window.messages_page
        tabs = list(page.tab_buttons)
        empty = not self.panel.empty.isHidden()
        return (page.current_tab == "Εκπαιδευτικοί"
                and tabs == ["Μαθητές", "Εκπαιδευτικοί", "Ρυθμίσεις"] and empty), f"καρτέλες {tabs}, ανοίγει «{page.current_tab}», κενή κατάσταση={empty}"

    def s02_new(self):
        keep: dict = {}
        self.answers.append(self.fill("Αθανασίου", "Ελένη", "α1", keep=keep))
        self.panel.new_button.click()
        self.settle()
        accepted = self.panel.last_dialog.result() == 1
        self.code = keep.get("code", "")
        row = self.panel.row("eathanasiou")
        ok = (accepted and keep.get("username") == "eathanasiou" and len(self.code) == 8
              and self.code.isdigit() and row.section.text() == "Α1"
              and self.panel.title.text() == "Εκπαιδευτικοί (1)")
        return ok, (f"όνομα χρήστη «{keep.get('username')}», αρχικός κωδικός {len(self.code)} "
                    f"ψηφία, τμήμα «{row.section.text()}» (γράφτηκε «α1»)")

    def s03_encrypted(self):
        from director.teachers import verify_password
        raw = self.store.path.read_bytes()
        leaks = [m for m in (b"eathanasiou", self.code.encode(), "Αθανασίου".encode())
                 if m in raw]
        record = self.store.load()["teachers"][0]
        hashed = (self.code not in str(record)
                  and verify_password(self.code, record["password"]) and record["must_change"])
        return not leaks and hashed, \
            f"χωρίς απλό κείμενο στο αρχείο={not leaks}, κωδικός μόνο ως hash={hashed}, " \
            f"αλλαγή στην πρώτη σύνδεση={record['must_change']}"

    def s04_restart(self):
        self.open_window()
        auto = self.store.unlocked
        locked = self.page().locked
        self.unlock()
        names = [row.teacher.username for row in self.panel.rows]
        return auto and locked and names == ["eathanasiou"], \
            f"υπηρεσία ανοιχτή={auto}, σελίδα κλειδωμένη={locked}, λογαριασμοί {names}"

    def s05_section_taken(self):
        from director.qt_teachers import SectionTakenDialog
        before = len(self.dialogs)
        self.answers += [self.fill("Βασιλείου", "Γιώργος", "Α1"), None]
        self.panel.new_button.click()
        self.settle()
        asked = isinstance(self.dialogs[before + 1], SectionTakenDialog)
        unchanged = len(self.teachers.all()) == 1
        self.answers += [self.fill("Βασιλείου", "Γιώργος", "Α1"), lambda d: d.ok.click()]
        self.panel.new_button.click()
        self.settle()
        moved = (self.panel.row("gvasileiou").section.text() == "Α1"
                 and self.panel.row("eathanasiou").section.text() == "—")
        return asked and unchanged and moved, \
            f"επιβεβαίωση={asked}, «Άκυρο» δεν αλλάζει τίποτα={unchanged}, το Α1 πέρασε={moved}"

    def s06_unique_username(self):
        errors = {}

        def run(dialog):
            self.fill("Αθανασίου", "Ειρήνη", "", username="EAthanasiou")(dialog)
            errors["text"] = dialog.error.text() if dialog.error.isVisible() else ""
        self.answers.append(run)
        self.panel.new_button.click()
        self.settle()
        count = len(self.teachers.all())
        return "υπάρχει ήδη" in errors.get("text", "") and count == 2, \
            f"«{errors.get('text')}», λογαριασμοί {count}"

    def s07_suggest_number(self):
        keep: dict = {}
        self.answers.append(self.fill("Αθανασίου", "Ειρήνη", "Β1", keep=keep))
        self.panel.new_button.click()
        self.settle()
        return keep.get("username") == "eathanasiou2", f"πρόταση «{keep.get('username')}»"

    def s08_edit(self):
        def run(dialog):
            ok = dialog.code is None and dialog.username.text() == "eathanasiou2"
            dialog.username.setText("eirini")
            dialog.section.setText("Β2")
            dialog.ok.click()
            run.ok = ok
        self.answers.append(run)
        self.menu("eathanasiou2", "edit")
        row = self.panel.row("eirini")
        return run.ok and row.section.text() == "Β2", \
            f"⋮ Επεξεργασία…: «eirini», τμήμα «{row.section.text()}»"

    def s09_new_code(self):
        holder: dict = {}
        teacher = self.panel.row("eathanasiou").teacher
        self.teachers.set_own_password(teacher.id, "dikos-kodikos1")

        def run(dialog):
            holder["code"] = dialog.code.text()
            dialog.ok.click()
        self.answers.append(run)
        self.menu("eathanasiou", "code")
        new = self.teachers.authenticate("eathanasiou", holder.get("code", ""))
        old = self.teachers.authenticate("eathanasiou", "dikos-kodikos1")
        return (new is not None and old is None and new.must_change
                and len(holder.get("code", "")) == 8), \
            "⋮ Νέος κωδικός…: ο παλιός απορρίπτεται, ο νέος 8ψήφιος ισχύει, αλλαγή στην επόμενη"

    def s10_disable(self):
        self.menu("gvasileiou", "active")
        row = self.panel.row("gvasileiou")
        last = self.panel.rows[-1].teacher.username == "gvasileiou"
        blocked = self.teachers.authenticate("gvasileiou", "x") is None
        ok = (row.property("off") == "true" and row.tag is not None
              and row.section.text() == "—" and last and blocked
              and row.actions["active"].text() == "Ενεργοποίηση")
        self.menu("gvasileiou", "active")
        again = self.panel.row("gvasileiou")
        ok = ok and again.property("off") == "false" and again.section.text() == "—"
        return ok, "γκρι με «Απενεργοποιημένος», τελευταίος, χωρίς τμήμα· «Ενεργοποίηση» " \
                   "χωρίς να επιστρέψει το τμήμα"

    def s11_delete(self):
        self.answers.append(None)
        self.menu("eirini", "delete")
        kept = len(self.teachers.all()) == 3
        self.answers.append(lambda d: d.ok.click())
        self.menu("eirini", "delete")
        names = sorted(row.teacher.username for row in self.panel.rows)
        return kept and names == ["eathanasiou", "gvasileiou"], \
            f"«Άκυρο» κρατά={kept}, μετά τη διαγραφή {names}"

    def s12_lock(self):
        page = self.window.messages_page
        page.lock_button.click()
        self.settle()
        hidden = not self.panel.isVisible()
        reopened = self.unlock() and page.current_tab == "Εκπαιδευτικοί"
        return page.locked is False and hidden and reopened, \
            "με «Κλείδωμα» ο πίνακας δεν φαίνεται· μετά τον κωδικό ξανά στους Εκπαιδευτικούς"

    def s13_screens(self):
        from tools.security_demo import seed_teachers
        screens = Path.home() / "sch-intercom-test-screens"
        screens.mkdir(exist_ok=True)
        for row in list(self.panel.rows):
            self.teachers.delete(row.teacher.id)
        self.panel.refresh()
        saved = []

        def shot(name: str, widget=None) -> None:
            self.settle(12)
            path = screens / f"{name}.png"
            (widget or self.window).grab().save(str(path))
            saved.append(path.name)

        shot("ekpaideutikoi-keno")
        seed_teachers(self.store)
        self.panel.refresh()
        shot("ekpaideutikoi")
        menu = self.panel.row("ndimitriou").menu_button.menu()
        shot("ekpaideutikoi-menou", menu)
        for name, opener, fill in (
                ("ekpaideutikoi-neos", self.panel.new,
                 lambda d: (d.surname.setText("Ραφαηλίδου"), d.surname.textEdited.emit(""),
                            d.first_name.setText("Μαρίνα"), d.first_name.textEdited.emit(""),
                            d.section.setText("Ε2"))),
                ("ekpaideutikoi-kodikos",
                 lambda: self.panel.new_code(self.panel.row("ndimitriou").teacher.id),
                 lambda d: None)):
            def capture(dialog, name=name, fill=fill):
                fill(dialog)
                self.settle(12)
                path = screens / f"{name}.png"
                dialog.grab().save(str(path))
                saved.append(path.name)
            self.answers.append(capture)
            opener()
        return all((screens / n).is_file() for n in saved) and len(saved) == 5, \
            f"{screens}: {', '.join(saved)}"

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
            ("Ενεργοποίηση: ανοίγει η καρτέλα «Εκπαιδευτικοί», κενή", self.s01_enable_empty),
            ("Νέος εκπαιδευτικός: αυτόματο όνομα χρήστη, 8ψήφιος κωδικός", self.s02_new),
            ("Κρυπτογραφημένο αρχείο, κωδικός μόνο ως hash", self.s03_encrypted),
            ("Επανεκκίνηση: ο λογαριασμός υπάρχει", self.s04_restart),
            ("Ένας εκπαιδευτικός ανά τμήμα, με επιβεβαίωση", self.s05_section_taken),
            ("Όνομα χρήστη που υπάρχει απορρίπτεται", self.s06_unique_username),
            ("Πρόταση ονόματος με αριθμό όταν υπάρχει", self.s07_suggest_number),
            ("⋮ Επεξεργασία…", self.s08_edit),
            ("⋮ Νέος κωδικός…", self.s09_new_code),
            ("⋮ Απενεργοποίηση / Ενεργοποίηση", self.s10_disable),
            ("⋮ Διαγραφή… με επιβεβαίωση", self.s11_delete),
            ("Κλείδωμα σελίδας και ξανά άνοιγμα", self.s12_lock),
            ("Στιγμιότυπα για οπτικό έλεγχο", self.s13_screens),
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
    base = Path(tempfile.mkdtemp(prefix="sch-teachers-test-"))
    print(f"Προσωρινός φάκελος: {base}", flush=True)
    try:
        return LiveTest(base, app).run()
    finally:
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
