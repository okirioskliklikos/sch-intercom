"""Αυτόματη πραγματική δοκιμή: Μηνύματα → Μαθητές και εισαγωγή από sch-apps / myschool.

Τρέχει στον υπολογιστή του Manager (κύριο σενάριο: Windows). Ανοίγει το πραγματικό
παράθυρο Director (PySide6), ενεργοποιεί τα Μηνύματα σε προσωρινό φάκελο και ελέγχει με
τα πραγματικά κουμπιά, μενού και διαλόγους:

- εισαγωγή μαθητών από CSV του myschool (Windows-1253, «Τμήμα:», μόνο 4 στήλες κρατιούνται),
- εισαγωγή από κρυπτογραφημένο .data του sch-apps (AES-256-GCM, PBKDF2 310.000) που μόνο
  διαβάζεται, με λάθος και σωστό κωδικό, προεπισκόπηση και «ένα κλικ» για όλη την ομάδα,
- χειροκίνητη προσθήκη / επεξεργασία / διαγραφή μαθητή και αναζήτηση σε όλο το σχολείο,
- εισαγωγή εκπαιδευτικών από .data και από CSV («Γενικά στοιχεία εργαζόμενων»), με λίστα
  αρχικών 8ψήφιων κωδικών και την ένδειξη «Τμήμα χωρίς εκπαιδευτικό»,
- επανεκκίνηση (κλειδί του υπολογιστή, DPAPI στα Windows) και κλείδωμα με ανοιχτό διάλογο,
- στιγμιότυπα για οπτικό έλεγχο (``%USERPROFILE%\\sch-intercom-test-screens``).

Μόνο προσωρινός φάκελος (``%TEMP%\\sch-students-test-*``) και φανταστικά ονόματα: η
πραγματική εγκατάσταση και το πραγματικό .data δεν αγγίζονται. Δεν χρειάζεται δίκτυο.

    Windows:  powershell -ExecutionPolicy Bypass -File tools\\students_live_test.ps1
    Linux:    tools/students_live_test.sh
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.messages_live_test import Clock, _Broadcaster, _stream  # noqa: E402

PASSWORD = "sxoleio-2026"
DATA_PASSWORD = "sch-apps-kodikos"
TOTAL = 16
HEAD = "Α/Α;Αριθμός μητρώου;Επώνυμο μαθητή;Όνομα μαθητή;Όνομα πατέρα;Διεύθυνση;Τηλέφωνο"
CSV_STUDENTS = {
    "Α1": [("101", "ΑΛΕΞΙΟΥ", "ΣΤΕΦΑΝΟΣ"), ("102", "ΒΛΑΧΟΥ", "ΙΩΑΝΝΑ"),
           ("103", "ΓΚΙΚΑΣ", "ΔΗΜΗΤΡΗΣ")],
    "Β2": [("201", "ΔΟΥΚΑΣ", "ΓΙΑΝΝΗΣ"), ("202", "ΖΑΦΕΙΡΙΟΥ", "ΦΩΤΕΙΝΗ")],
    "Στ1": [("301", "ΛΙΑΠΗ", "ΔΑΝΑΗ"), ("302", "ΧΑΤΖΗΣ", "ΓΙΑΝΝΗΣ")],
}
TEACHERS_CSV = """;;;;1/1;
1ο ΔΗΜΟΤΙΚΟ ΣΧΟΛΕΙΟ ΔΟΚΙΜΗΣ;;;;;
;;;;Σχολικό έτος;2026-2027
;;;;Ημ/νία;18/12/2026
Γενικά στοιχεία εργαζόμενων;;;;;
Α/Α;Επώνυμο;Όνομα;Όνομα πατέρα;;
1;ΑΘΑΝΑΣΙΟΥ;ΕΛΕΝΗ;ΚΩΝΣΤΑΝΤΙΝΟΣ;;
2;ΟΙΚΟΝΟΜΟΥ;ΣΤΕΛΙΟΣ;ΓΙΩΡΓΟΣ;;
"""
SECRET_COLUMNS = ("Οδός Δοκιμής 7", "2109999999")


def students_csv() -> bytes:
    rows = [";;;;1/1;", ";;;;Σχολικό έτος;2026-2027", "Γενικά στοιχεία μαθητών;;;;;"]
    for section, students in CSV_STUDENTS.items():
        rows += [f"Τμήμα: ;;;{section};;", HEAD]
        rows += [f"{n};{am};{last};{first};ΠΑΤΕΡΑΣ;{SECRET_COLUMNS[0]};{SECRET_COLUMNS[1]}"
                 for n, (am, last, first) in enumerate(students, 1)]
    return "\r\n".join(rows).encode("cp1253")


def schapps_payload() -> dict:
    """Φανταστικό .data: ο Δούκας πάει Γ1, η Λιάπη και ο Χατζής λείπουν, νέα η Ρήγα."""
    year = "2026-2027"
    classes = [{"id": "c1", "name": "Α1", "grade": "Α", "number": 1, "homeroomStaffId": "p1"},
               {"id": "c2", "name": "Β2", "grade": "Β", "number": 2, "homeroomStaffId": ""},
               {"id": "c3", "name": "Γ1", "grade": "Γ", "number": 1, "homeroomStaffId": "p2"},
               {"id": "c4", "name": "Στ1", "grade": "ΣΤ", "number": 1, "homeroomStaffId": "p3"}]
    students = [("101", "Αλεξίου", "Στέφανος", "c1"), ("102", "Βλάχου", "Ιωάννα", "c1"),
                ("103", "Γκίκας", "Δημήτρης", "c1"), ("201", "Δούκας", "Γιάννης", "c3"),
                ("202", "Ζαφειρίου", "Φωτεινή", "c2"), ("401", "Ρήγα", "Νεφέλη", "c4")]
    staff = [("p1", "Αθανασίου Ελένη", "classroom"), ("p2", "Ευαγγέλου Σοφία", "classroom"),
             ("p3", "Λαμπράκη Χριστίνα", "classroom"), ("p4", "Κυριακίδης Λευτέρης",
                                                        "specialty")]
    return {"format": "school-shared-data", "formatVersion": 1,
            "school": {"name": "Σχολείο δοκιμής", "year": year},
            "classesByYear": {year: {"classes": classes}},
            "studentsByYear": {year: {"students": [
                {"id": f"s{am}", "registryNumber": am, "lastName": last, "firstName": first,
                 "fatherName": "", "classId": cid, "adymDate": ""}
                for am, last, first, cid in students]}},
            "staffByYear": {year: [{"id": pid, "code": pid, "shortName": name.split()[0],
                                    "name": name, "role": "teacher", "serviceType": kind}
                                   for pid, name, kind in staff]},
            "calendarByYear": {year: {"note": "αλλάζει συχνά"}}}


class LiveTest:
    def __init__(self, base: Path, app):
        self.base = base
        self.app = app
        self.results: list[tuple[str, bool, str]] = []
        self.folder = base / "manager"
        self.folder.mkdir()
        self.files = base / "files"
        self.files.mkdir()
        self.settings = self.folder / "director-gui.json"
        self.clock = Clock()
        self.answers: list = []
        self.dialogs: list = []
        self.printed: list = []
        self.window = None
        self.store = None
        self.codes: dict[str, str] = {}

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
            messages=self.store,
            messages_options={"clock": self.clock, "dialog_hook": self.hook,
                              "import_options": {"printer": self.printer}})
        self.window.resize(1366, 900)
        self.window.show()
        self.settle()
        return self.window

    def printer(self, _parent, html: str) -> bool:
        self.printed.append(html)
        return True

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
        return not page.locked

    @property
    def panel(self):
        return self.window.messages_page.students_panel

    @property
    def teachers_panel(self):
        return self.window.messages_page.teachers_panel

    def students(self):
        from director.students import Students
        return Students(self.store)

    def teachers(self):
        from director.teachers import Teachers
        return Teachers(self.store)

    def names(self) -> set[tuple[str, str]]:
        return {(s.surname, s.section) for s in self.students().all()}

    def menu_action(self, button, index: int) -> None:
        button.menu().actions()[index].trigger()
        self.settle()

    # ------------------------------------------------------------ βήματα
    def s01_enable(self):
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
        texts = [b.text() for b in self.panel.empty_buttons]
        return (page.current_tab == "Μαθητές" and tabs == ["Μαθητές", "Εκπαιδευτικοί",
                                                           "Ρυθμίσεις"] and empty
                and len(texts) == 3), f"καρτέλες {tabs}, κενή κατάσταση: {texts}"

    def s02_csv_students(self):
        path = self.files / "mathites.csv"
        path.write_bytes(students_csv())
        seen = {}

        def csv_dialog(dialog):
            dialog.path.setText(str(path))
            dialog.chosen()
            seen["summary"] = dialog.summary.text()
            dialog.ok.click()

        def preview(dialog):
            seen["count"] = dialog.ok.text()
            dialog.ok.click()
        self.answers += [csv_dialog, preview]
        self.menu_action(self.panel.import_button, 1) if not self.panel.main.isHidden() \
            else self.panel.empty_buttons[1].click()
        self.settle()
        sections = [r.section for r in self.panel.section_rows]
        ok = (seen.get("summary") == "7 μαθητές σε 3 τμήματα · 2026-2027"
              and seen.get("count") == "Εισαγωγή (7)" and sections == ["Α1", "Β2", "ΣΤ1"]
              and self.panel.title.text() == "Α1 · 3 μαθητές")
        return ok, f"«{seen.get('summary')}», «{seen.get('count')}», τμήματα {sections}"

    def s03_only_four_columns(self):
        content = json.dumps(self.store.load(), ensure_ascii=False)
        leaked = [v for v in SECRET_COLUMNS + ("ΠΑΤΕΡΑΣ",) if v in content]
        raw = self.store.path.read_bytes()
        plain = [m for m in ("ΑΛΕΞΙΟΥ", "ΒΛΑΧΟΥ") if m.encode() in raw]
        keys = sorted(self.store.load()["students"][0])
        return not leaked and not plain and keys == ["am", "first_name", "id", "section",
                                                     "surname"], \
            f"πεδία {keys}, διεύθυνση/τηλέφωνο/πατέρας αποθηκεύτηκαν={bool(leaked)}, " \
            f"απλό κείμενο στο αρχείο={bool(plain)}"

    def s04_schapps_students(self):
        from director import school_import as si
        data = self.files / "sxoleio.data"
        data.write_text(json.dumps(si.encrypt_box(schapps_payload(), DATA_PASSWORD)),
                        encoding="utf-8")
        before = hashlib.sha256(data.read_bytes()).hexdigest()
        mtime = data.stat().st_mtime_ns
        seen = {}

        def data_dialog(dialog):
            dialog.path.setText(str(data))
            dialog.password.setText("lathos")
            dialog.ok.click()
            self.settle()
            seen["wrong"] = dialog.error.text()
            dialog.password.setText(DATA_PASSWORD)
            dialog.year.setText("2026-2027")
            dialog.ok.click()

        def preview(dialog):
            seen["groups"] = {k: len(g.items) for k, g in dialog.groups.items()}
            seen["before"] = dialog.ok.text()
            dialog.groups["missing"].check.click()     # ένα κλικ: κρατά όλους
            self.settle()
            seen["after"] = dialog.ok.text()
            dialog.ok.click()
        self.answers += [data_dialog, preview]
        self.menu_action(self.panel.import_button, 0)
        names = self.names()
        unchanged = (hashlib.sha256(data.read_bytes()).hexdigest() == before
                     and data.stat().st_mtime_ns == mtime)
        ok = (seen.get("wrong") == "Λάθος κωδικός αρχείου"
              and seen.get("groups") == {"new": 1, "moved": 1, "missing": 2}
              and (seen.get("before"), seen.get("after")) == ("Εισαγωγή (4)", "Εισαγωγή (2)")
              and ("Ρήγα", "ΣΤ1") in names and ("ΔΟΥΚΑΣ", "Γ1") in names
              and ("ΛΙΑΠΗ", "ΣΤ1") in names and unchanged)
        return ok, (f"λάθος κωδικός: «{seen.get('wrong')}», ομάδες {seen.get('groups')}, "
                    f"{seen.get('before')} → {seen.get('after')}, .data αμετάβλητο={unchanged}")

    def s05_reimport_offers_again(self):
        from director import school_import as si
        seen = {}

        def data_dialog(dialog):
            seen["path"] = Path(dialog.path.text()).name
            dialog.password.setText(DATA_PASSWORD)
            dialog.ok.click()

        def preview(dialog):
            seen["groups"] = {k: len(g.items) for k, g in dialog.groups.items()}
            seen["unchanged"] = dialog.unchanged.text()
            dialog.reject()
        self.answers += [data_dialog, preview]
        self.panel.run_import(si.SOURCE_SCHAPPS)
        ok = (seen.get("path") == "sxoleio.data" and seen.get("groups") == {"missing": 2}
              and seen.get("unchanged") == "Χωρίς αλλαγή: 6 μαθητές")
        return ok, f"θυμάται «{seen.get('path')}», {seen.get('groups')}, " \
                   f"«{seen.get('unchanged')}»"

    def s06_new_student(self):
        errors = {}

        def fill(surname, first, section, am, keep=None):
            def run(dialog):
                dialog.surname.setText(surname)
                dialog.first_name.setText(first)
                dialog.section.setText(section)
                dialog.am.setText(am)
                dialog.ok.click()
                self.settle()
                if keep is not None:
                    keep["error"] = dialog.error.text() if dialog.error.isVisible() else ""
            return run
        self.answers.append(fill("Αλεξίου", "ΣΤΕΦΑΝΟΣ", "Α1", "101", errors))
        self.panel.new_button.click()
        self.settle()
        before = len(self.students().all())
        self.answers.append(fill("Αντωνίου", "Ειρήνη", "α1", "101"))
        self.panel.new_button.click()
        self.settle()
        row = self.panel.row("Αντωνίου")
        ok = ("Υπάρχει ήδη" in errors.get("error", "") and before == 8
              and len(self.students().all()) == 9 and row.student.section == "Α1")
        return ok, f"ίδιος μαθητής: «{errors.get('error')}»· ίδιος ΑΜ με άλλο όνομα δεκτός"

    def s07_edit(self):
        def run(dialog):
            dialog.section.setText("Β2")
            dialog.ok.click()
        self.answers.append(run)
        self.panel.row("Αντωνίου").actions["edit"].trigger()
        self.settle()
        return (self.panel.selected == "Β2" and self.panel.row("Αντωνίου").student.section
                == "Β2"), f"⋮ Επεξεργασία…: τώρα στο {self.panel.selected}"

    def s08_delete(self):
        self.answers.append(None)
        self.panel.row("Αντωνίου").actions["delete"].trigger()
        self.settle()
        kept = len(self.students().all()) == 9
        self.answers.append(lambda d: d.ok.click())
        self.panel.row("Αντωνίου").actions["delete"].trigger()
        self.settle()
        return kept and len(self.students().all()) == 8, "«Άκυρο» κρατά, «Διαγραφή» σβήνει"

    def s09_search(self):
        self.panel.search.setText("ζαφει")
        self.settle()
        found = [(r.student.surname, r.student.section) for r in self.panel.rows]
        title = self.panel.title.text()
        self.panel.select("ΣΤ1")
        self.settle()
        cleared = self.panel.search.text() == ""
        return found == [("ΖΑΦΕΙΡΙΟΥ", "Β2")] and cleared, \
            f"«ζαφει» → {found} («{title}»), επιλογή τμήματος καθαρίζει την αναζήτηση"

    def s10_teachers_from_data(self):
        page = self.window.messages_page
        page.show_tab("Εκπαιδευτικοί")
        self.settle()
        seen = {}

        def data_dialog(dialog):
            dialog.password.setText(DATA_PASSWORD)
            dialog.ok.click()

        def preview(dialog):
            seen["count"] = dialog.ok.text()
            dialog.ok.click()

        def accounts(dialog):
            seen["accounts"] = [(a.username, a.code) for a in dialog.accounts]
            dialog.print_button.click()
            dialog.ok.click()
        self.answers += [data_dialog, preview, accounts]
        self.teachers_panel.empty_import[0].click()
        self.settle()
        self.codes = dict(seen.get("accounts", []))
        teachers = self.teachers()
        logins = all(teachers.authenticate(u, c) is not None for u, c in self.codes.items())
        ok = (seen.get("count") == "Εισαγωγή (4)" and len(self.codes) == 4
              and all(len(c) == 8 and c.isdigit() for c in self.codes.values()) and logins
              and teachers.section_holder("ΣΤ1").username == "clampraki"
              and bool(self.printed))
        return ok, f"«{seen.get('count')}», λογαριασμοί {sorted(self.codes)}, " \
                   f"σύνδεση με τον 8ψήφιο κωδικό={logins}, εκτύπωση={bool(self.printed)}"

    def s11_teachers_from_csv(self):
        path = self.files / "ekpaideutikoi.csv"
        path.write_bytes(TEACHERS_CSV.encode("cp1253"))
        seen = {}

        def csv_dialog(dialog):
            dialog.path.setText(str(path))
            dialog.chosen()
            seen["summary"] = dialog.summary.text()
            dialog.ok.click()

        def preview(dialog):
            plan = dialog.plan
            seen["groups"] = {"new": len(plan.new), "changed": len(plan.changed),
                              "missing": len(plan.missing)}
            seen["unchanged"] = dialog.unchanged.text()
            dialog.ok.click()

        def accounts(dialog):
            seen["accounts"] = [a.username for a in dialog.accounts]
            dialog.ok.click()
        self.answers += [csv_dialog, preview, accounts]
        self.menu_action(self.teachers_panel.import_button, 1)
        ok = (seen.get("summary") == "2 εκπαιδευτικοί · 2026-2027"
              and seen.get("groups") == {"new": 1, "changed": 0, "missing": 3}
              and seen.get("unchanged") == "Χωρίς αλλαγή: 1 εκπαιδευτικός"
              and seen.get("accounts") == ["soikonomou"]
              and len(self.teachers().all()) == 5)
        return ok, (f"«{seen.get('summary')}», ομάδες {seen.get('groups')}, "
                    f"νέοι {seen.get('accounts')} (ΑΘΑΝΑΣΙΟΥ = Αθανασίου, χωρίς διπλό)")

    def s12_no_teacher_warning(self):
        warning = self.teachers_panel.warning_text.text()
        shown = not self.teachers_panel.warning.isHidden()
        self.window.messages_page.show_tab("Μαθητές")
        self.settle()
        red = self.panel.section_row("Β2").teacher.text()
        return shown and warning == "Τμήμα χωρίς εκπαιδευτικό: Β2" and \
            red == "χωρίς εκπαιδευτικό", f"«{warning}», στα Τμήματα: «{red}»"

    def s13_restart(self):
        self.open_window()
        auto = self.store.unlocked
        locked = self.page().locked
        self.unlock()
        count = len(self.students().all())
        rows = len(self.panel.section_rows)
        return auto and locked and count == 8 and rows == 4, \
            f"υπηρεσία ανοιχτή={auto}, σελίδα κλειδωμένη={locked}, {count} μαθητές, " \
            f"{rows} τμήματα"

    def s14_lock_closes_import(self):
        from PySide6.QtWidgets import QDialog
        from director.qt_messages import LOCK_SECONDS
        page = self.window.messages_page
        seen = {}

        def data_dialog(dialog):
            dialog.password.setText(DATA_PASSWORD)
            self.clock.now += LOCK_SECONDS + 1
            page.poll()
            self.settle()
            seen["rejected"] = dialog.result() == QDialog.DialogCode.Rejected
            seen["cleared"] = dialog.password.text() == ""
        self.answers.append(data_dialog)
        done = self.panel.run_import("sch-apps")
        return (page.locked and not done and seen.get("rejected")
                and seen.get("cleared")), \
            "4 λεπτά αδράνειας: ο διάλογος κλείνει, ο κωδικός αρχείου σβήνει, τίποτα δεν εισάγεται"

    def s15_no_plain_files(self):
        leftovers = [p.name for p in self.folder.rglob("*") if p.is_file()
                     and p.suffix.lower() in (".csv", ".data", ".json")
                     and p.name != "director-gui.json" and "registry" not in p.name]
        return not leftovers, f"αρχεία στον φάκελο Manager: {leftovers or 'κανένα αντίγραφο'}"

    def s16_screens(self):
        from tools.security_demo import seed_students, seed_teachers
        screens = Path.home() / "sch-intercom-test-screens"
        screens.mkdir(exist_ok=True)
        self.unlock()
        content = self.store.load()
        content["students"], content["teachers"] = [], []
        self.store.save(content)
        page = self.window.messages_page
        saved = []

        def shot(name: str, widget=None) -> None:
            self.settle(12)
            path = screens / f"{name}.png"
            (widget or self.window).grab().save(str(path))
            saved.append(path.name)
        page.show_tab("Μαθητές")
        shot("mathites-keno")
        seed_teachers(self.store)
        seed_students(self.store)
        page.show_tab("Μαθητές")
        shot("mathites")
        shot("mathites-menou", self.panel.import_button.menu())

        def capture(name, fill=lambda d: None):
            def run(dialog):
                fill(dialog)
                self.settle(12)
                path = screens / f"{name}.png"
                dialog.grab().save(str(path))
                saved.append(path.name)
            return run
        self.answers.append(capture("mathites-neos", lambda d: (
            d.surname.setText("Αντωνίου"), d.first_name.setText("Ειρήνη"), d.am.setText("5622"))))
        self.panel.new()
        csv_path = self.files / "mathites.csv"
        def csv_then_continue(dialog):
            capture("mathites-csv", lambda d: (d.path.setText(str(csv_path)), d.chosen()))(dialog)
            dialog.ok.click()
        self.answers += [csv_then_continue, capture("mathites-proepiskopisi")]
        self.panel.run_import("myschool")
        page.show_tab("Εκπαιδευτικοί")
        shot("ekpaideutikoi-eisagogi")
        self.answers.append(capture("eisagogi-sch-apps", lambda d: d.password.setText("x")))
        self.teachers_panel.run_import("sch-apps")
        from director import school_import as si
        from director.qt_school_import import AccountsDialog
        dialog = AccountsDialog([si.NewAccount("Ραφαηλίδου Μαρίνα", "mrafailidou", "48207319"),
                                 si.NewAccount("Κυριακίδης Λευτέρης", "lkyriakidis",
                                               "91536048")], parent=self.window)
        self.answers.append(capture("eisagogi-kodikoi"))
        self.hook(dialog)
        expected = 9
        return all((screens / n).is_file() for n in saved) and len(saved) == expected, \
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
            ("Ενεργοποίηση: ανοίγει η καρτέλα «Μαθητές», κενή", self.s01_enable),
            ("Εισαγωγή μαθητών από myschool CSV (Windows-1253)", self.s02_csv_students),
            ("Κρατιούνται μόνο 4 στήλες, κρυπτογραφημένα", self.s03_only_four_columns),
            ("Εισαγωγή από sch-apps .data: κωδικός, προεπισκόπηση, ένα κλικ",
             self.s04_schapps_students),
            ("Νέα εισαγωγή: όσοι κρατήθηκαν προτείνονται ξανά", self.s05_reimport_offers_again),
            ("Νέος μαθητής: ΑΜ όχι μοναδικός, ίδιος μαθητής όχι", self.s06_new_student),
            ("⋮ Επεξεργασία… (αλλαγή τμήματος)", self.s07_edit),
            ("⋮ Διαγραφή… με επιβεβαίωση", self.s08_delete),
            ("Αναζήτηση σε όλο το σχολείο", self.s09_search),
            ("Εκπαιδευτικοί από .data: λίστα 8ψήφιων κωδικών", self.s10_teachers_from_data),
            ("Εκπαιδευτικοί από myschool CSV (κεφαλαία, χωρίς διπλούς)",
             self.s11_teachers_from_csv),
            ("«Τμήμα χωρίς εκπαιδευτικό»", self.s12_no_teacher_warning),
            ("Επανεκκίνηση: τα δεδομένα μένουν", self.s13_restart),
            ("Κλείδωμα με ανοιχτό διάλογο εισαγωγής", self.s14_lock_closes_import),
            ("Κανένα αντίγραφο .data/CSV στον φάκελο του Manager", self.s15_no_plain_files),
            ("Στιγμιότυπα για οπτικό έλεγχο", self.s16_screens),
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
    base = Path(tempfile.mkdtemp(prefix="sch-students-test-"))
    print(f"Προσωρινός φάκελος: {base}", flush=True)
    try:
        return LiveTest(base, app).run()
    finally:
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
