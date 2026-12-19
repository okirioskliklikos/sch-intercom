"""Αυτόματη πραγματική δοκιμή: Μηνύματα → ρόλοι εκπαιδευτικών (4ο κομμάτι).

Τρέχει στον υπολογιστή του Manager (κύριο σενάριο: Windows). Ανοίγει το πραγματικό
παράθυρο Director (PySide6), ενεργοποιεί τα Μηνύματα σε προσωρινό φάκελο και ελέγχει,
με τα πραγματικά κουμπιά, μενού και διαλόγους (mockup roloi v1):

- την κάρτα «Ρόλοι εκπαιδευτικών» στις Ρυθμίσεις με τους 13 προεπιλεγμένους ρόλους,
- ρόλους στους διαλόγους «Νέος εκπαιδευτικός» / «Επεξεργασία» και τη στήλη
  «Τμήμα · Ρόλοι» (με «+N»), κρυπτογραφημένα και μετά από επανεκκίνηση,
- το φίλτρο «Όλοι οι ρόλοι ▾» (ρόλος, Υπεύθυνοι τμήματος, ✕),
- «Διαχείριση ρόλων…»: νέος, διπλό/δεσμευμένο όνομα, μετονομασία, διαγραφή,
- προτάσεις ρόλων στην εισαγωγή από sch-apps (.data), που μόνο προσθέτουν,
- κλείδωμα με ανοιχτή τη «Διαχείριση ρόλων», και στιγμιότυπα
  (``%USERPROFILE%\\sch-intercom-test-screens\\roloi*.png``).

Μόνο προσωρινός φάκελος (``%TEMP%\\sch-roles-test-*``): η πραγματική εγκατάσταση δεν
αγγίζεται. Δεν χρειάζεται δίκτυο ή Client. Τα ονόματα είναι φανταστικά.

    Windows:  powershell -ExecutionPolicy Bypass -File tools\\roles_live_test.ps1
    Linux:    tools/roles_live_test.sh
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

from tools import students_live_test as base_test  # noqa: E402
from tools.students_live_test import PASSWORD, schapps_payload  # noqa: E402

DATA_PASSWORD = "sch-apps-roloi"
TOTAL = 15


def roles_payload() -> dict:
    """Το φανταστικό .data του students_live_test με Κλάδο/Είδος/Ιδιότητα για ρόλους."""
    payload = schapps_payload()
    year = "2026-2027"
    payload["staffByYear"][year] = [
        {"id": "p1", "code": "p1", "shortName": "Αθανασίου", "name": "Αθανασίου Ελένη",
         "role": "teacher", "serviceType": "classroom", "branch": "ΠΕ70"},
        {"id": "p5", "code": "p5", "shortName": "Δημητρίου", "name": "Δημητρίου Νίκος",
         "role": "deputy", "serviceType": "oloimero", "branch": "ΠΕ70"},
        {"id": "p6", "code": "p6", "shortName": "Πολυχρόνη", "name": "Πολυχρόνη Λένα",
         "role": "teacher", "serviceType": "specialty", "branch": "ΠΕ05"}]
    return payload


class LiveTest(base_test.LiveTest):
    def result(self, name: str, ok: bool, detail: str = "") -> None:
        self.results.append((name, ok, detail))
        text = f"{'PASS' if ok else 'FAIL'} {len(self.results):02d}/{TOTAL}: {name}"
        print(f"\n=== {text}" + (f" — {detail}" if detail else "") + "\n", flush=True)

    @property
    def panel(self):
        return self.window.messages_page.teachers_panel

    def to_teachers(self) -> None:
        self.unlock()
        self.window.messages_page.show_tab("Εκπαιδευτικοί")
        self.settle()

    def roles(self):
        from director.teacher_roles import TeacherRoles
        return TeacherRoles(self.store)

    def by_user(self, username: str):
        return next(t for t in self.teachers().all() if t.username == username)

    def manage(self, *answers) -> dict:
        """Ανοίγει τη «Διαχείριση ρόλων» από την κάρτα των Ρυθμίσεων και τρέχει μέσα της
        τις ``answers`` (συναρτήσεις με όρισμα τον διάλογο)."""
        page = self.window.messages_page
        page.show_tab("Ρυθμίσεις")
        self.settle()
        seen: dict = {}

        def run(dialog):
            seen["dialog"] = dialog
            for answer in answers:
                answer(dialog)
                self.settle()
            if dialog.isVisible():
                dialog.close_button.click()
        self.answers.append(run)
        page.roles_card.manage_button.click()
        self.settle()
        return seen

    @staticmethod
    def teacher_fill(surname, first, section, roles, keep=None):
        def run(dialog):
            dialog.surname.setText(surname)
            dialog.surname.textEdited.emit(surname)
            dialog.first_name.setText(first)
            dialog.first_name.textEdited.emit(first)
            dialog.section.setText(section)
            for key in roles:
                dialog.roles.checks[key].setChecked(True)
            if keep is not None:
                keep["hint"] = (dialog.section_hint.isVisible(), dialog.section_hint.text())
                keep["count"] = len(dialog.roles.checks)
            dialog.ok.click()
        return run

    # ------------------------------------------------------------ βήματα
    def s01_enable_defaults(self):
        self.answers.append([PASSWORD, PASSWORD])
        self.window.show_page("settings")
        self.window.settings_page.show_tab("Εμφάνιση")
        self.window.settings_page.messages_check.setChecked(True)
        self.settle()
        if not self.unlock():
            return False, "η σελίδα δεν ξεκλείδωσε"
        page = self.window.messages_page
        page.show_tab("Ρυθμίσεις")
        self.settle()
        chips = [p.text() for p in page.roles_card.pills]
        return (len(chips) == 13 and chips[0] == "Αγγλικών" and chips[-1] == "Υποδιευθυντής"
                and "Υπεύθυνος τμήματος" not in chips), f"{len(chips)} ρόλοι: {', '.join(chips)}"

    def s02_new_with_section_and_role(self):
        self.to_teachers()
        keep: dict = {}
        self.answers.append(self.teacher_fill("Δημητρίου", "Νίκος", "β2", ["deputy"], keep))
        self.panel.new_button.click()
        self.settle()
        row = self.panel.row("ndimitriou")
        return (row.section.text() == "Β2" and row.role_names == ["Υποδιευθυντής"]
                and keep.get("hint") == (True, "Υπεύθυνος τμήματος Β2: από το πεδίο «Τμήμα».")
                and keep.get("count") == 13), \
            f"στήλη {row.section.text()} + {row.role_names}, ένδειξη {keep.get('hint')}"

    def s03_two_roles_plus_more(self):
        # Το «+N» μετρά το πραγματικό πλάτος (QFontMetrics): τρεις ρόλοι δεν χωρούν.
        self.answers.append(self.teacher_fill("Χριστοδούλου", "Άρης", "",
                                              ["music", "art", "theatre"]))
        self.panel.new_button.click()
        self.settle()
        row = self.panel.row("achristodoulou")
        cell = row.roles_box
        shown = [p.text() for p in cell.pills]
        more = (cell.more.text(), cell.more.toolTip()) if cell.more else None
        names = ["Μουσικής", "Καλλιτεχνικών", "Θεατρικής Αγωγής"]
        hidden = more[1].split(", ") if more else []
        return (len(shown) < 3 and shown == names[:len(shown)] and hidden == names[len(shown):]
                and more[0] == f"+{len(hidden)}"), f"φαίνονται {shown}, {more}"

    def s04_encrypted_and_restart(self):
        raw = self.store.path.read_bytes()
        plain = [w for w in ("Υποδιευθυντής", "Μουσικής", "deputy", "music")
                 if w.encode() in raw or w.encode("utf-16-le") in raw]
        self.open_window()
        self.to_teachers()
        roles = self.panel.row("achristodoulou").teacher.roles
        return not plain and roles == ("music", "art", "theatre"), \
            f"απλό κείμενο στο αρχείο: {plain}, μετά την επανεκκίνηση {roles}"

    def s05_filter(self):
        self.answers.append(self.teacher_fill("Αθανασίου", "Ελένη", "Α1", []))
        self.panel.new_button.click()
        self.settle()
        f = self.panel.role_filter
        f.actions_by_key["music"].trigger()
        self.settle()
        music = ([r.teacher.username for r in self.panel.rows], self.panel.title.text(),
                 f.text(), f.property("set"))
        f.actions_by_key["__section__"].trigger()
        self.settle()
        heads = sorted(r.teacher.username for r in self.panel.rows)
        french = f.actions_by_key["french"].isEnabled()
        f.choose(None)
        self.settle()
        everyone = (len(self.panel.rows), f.text())
        ok = (music == (["achristodoulou"], "Εκπαιδευτικοί (1 από 3)", "Μουσικής", "true")
              and heads == ["eathanasiou", "ndimitriou"] and not french
              and everyone == (3, "Όλοι οι ρόλοι"))
        return ok, f"Μουσικής {music}, Υπεύθυνοι {heads}, Γαλλικών ενεργό={french}, {everyone}"

    def s06_edit_roles(self):
        seen = {}

        def edit(dialog):
            seen["before"] = dialog.roles.value()
            dialog.roles.checks["theatre"].setChecked(False)
            dialog.roles.checks["art"].setChecked(False)
            dialog.roles.checks["informatics"].setChecked(True)
            dialog.ok.click()
        self.answers.append(edit)
        self.panel.row("achristodoulou").actions["edit"].trigger()
        self.settle()
        after = self.by_user("achristodoulou").roles
        return seen.get("before") == ["music", "art", "theatre"] and after == ("informatics", "music"), \
            f"πριν {seen.get('before')}, μετά {after}"

    def s07_disabled_not_counted(self):
        self.panel.row("achristodoulou").actions["active"].trigger()
        self.settle()
        f = self.panel.role_filter
        music = f.actions_by_key["music"].text()
        self.panel.row("achristodoulou").actions["active"].trigger()
        self.settle()
        again = f.actions_by_key["music"].text()
        return music == "Μουσικής\t0" and again == "Μουσικής\t1", \
            f"απενεργοποιημένος: «{music}», ξανά ενεργός: «{again}»"

    def s08_new_role(self):
        def add(dialog):
            dialog.new_button.click()
            dialog.new_name.setText("Υπεύθυνος βιβλιοθήκης")
            dialog.add()
        seen = self.manage(add)
        page = self.window.messages_page
        chips = [p.text() for p in page.roles_card.pills]
        names = self.roles().names()
        return chips[-1] == "Υπεύθυνος βιβλιοθήκης" and len(names) == 14, \
            f"κάρτα: …{chips[-1]}, {len(names)} ρόλοι, αλλαγή={seen['dialog'].changed}"

    def s09_bad_names(self):
        errors = []

        def bad(dialog):
            for name in ("μουσικης", "Υπεύθυνος  τμήματος", "   "):
                dialog.new_button.click()
                dialog.new_name.setText(name)
                dialog.add()
                errors.append(dialog.error.text() if not dialog.error.isHidden() else "")
        self.manage(bad)
        ok = (errors[0] == "Ο ρόλος «Μουσικής» υπάρχει ήδη."
              and errors[1] == "Ο Υπεύθυνος τμήματος ορίζεται από το πεδίο «Τμήμα»."
              and len(self.roles().names()) == 14)
        return ok, f"μηνύματα {errors[:2]}, κενό όνομα κλείνει τη γραμμή"

    def s10_rename(self):
        def rename(dialog):
            def name(d):
                d.name.setText("Πληροφορική")
                d.ok.click()
            self.answers.append(name)
            dialog.row("Πληροφορικής").actions["rename"].trigger()
        self.manage(rename)
        self.to_teachers()
        row = self.panel.row("achristodoulou")
        return row.role_names == ["Πληροφορική", "Μουσικής"], f"στήλη {row.role_names}"

    def s11_delete(self):
        # Ο εκπαιδευτικός είναι απενεργοποιημένος: η επιβεβαίωση πρέπει να τον μετρά.
        seen = {}
        self.to_teachers()
        self.panel.row("achristodoulou").actions["active"].trigger()
        self.settle()

        def delete(dialog):
            def confirm(d):
                seen["note"] = d.note.text()
                d.ok.click()
            self.answers.append(confirm)
            dialog.row("Μουσικής").actions["delete"].trigger()
            seen["rows"] = [r.role.name for r in dialog.rows]
        self.manage(delete)
        roles = self.by_user("achristodoulou").roles
        self.to_teachers()
        self.panel.row("achristodoulou").actions["active"].trigger()
        self.settle()
        active = self.by_user("achristodoulou").active
        return (seen.get("note") == "Αφαιρείται από 1 εκπαιδευτικό (απενεργοποιημένο)." and active
                and "Μουσικής" not in seen.get("rows", []) and roles == ("informatics",)), \
            f"«{seen.get('note')}», ρόλοι του εκπαιδευτικού {roles}"

    def s12_import_suggests(self):
        from director import school_import as si
        data = self.files / "roloi.data"
        data.write_text(json.dumps(si.encrypt_box(roles_payload(), DATA_PASSWORD)),
                        encoding="utf-8")
        self.to_teachers()
        seen = {}

        def data_dialog(dialog):
            dialog.path.setText(str(data))
            dialog.password.setText(DATA_PASSWORD)
            dialog.year.setText("2026-2027")
            dialog.ok.click()

        def preview(dialog):
            seen["groups"] = {k: len(g.items) for k, g in dialog.groups.items()}
            from PySide6.QtWidgets import QLabel
            seen["new"] = [w.text() for w in dialog.inner.findChildren(QLabel)
                           if w.objectName() == "roleNew"]
            dialog.ok.click()

        def accounts(dialog):
            dialog.ok.click()
        self.answers += [data_dialog, preview, accounts]
        self.panel.run_import(si.SOURCE_SCHAPPS)
        self.settle()
        dimitriou = self.by_user("ndimitriou").roles
        lena = self.by_user("lpolychroni").roles
        ok = (seen.get("groups", {}).get("roles") == 1 and seen.get("new") == ["+ Ολοήμερο"]
              and dimitriou == ("oloimero", "deputy") and lena == ("french",))
        return ok, (f"ομάδες {seen.get('groups')}, νέοι ρόλοι {seen.get('new')}, "
                    f"Δημητρίου {dimitriou}, Πολυχρόνη {lena}")

    def s13_lock_closes_manage(self):
        page = self.window.messages_page
        self.to_teachers()
        self.panel.set_filter("deputy")
        self.settle()

        def lock(dialog):
            self.clock.now += 5 * 60
            page.poll()
        seen = self.manage(lock)
        dialog = seen["dialog"]
        closed = not dialog.isVisible() and page.locked
        no_more = not dialog.allowed() and not dialog.add()
        self.to_teachers()
        cleared = self.panel.role_filter.value is None
        return closed and no_more and cleared, \
            f"έκλεισε={closed}, ενέργειες μπλοκαρισμένες={no_more}, φίλτρο καθαρό={cleared}"

    def s13b_many_long_roles(self):
        """60 ρόλοι και όνομα 40 χαρακτήρων: η «Διαχείριση ρόλων» χωρά σε 1366×768 με
        κύλιση, τα κουτάκια του εκπαιδευτικού κυλούν, το όνομα κόβεται με «…»."""
        from unittest import mock
        from director import qt_teacher_roles as qr
        screens = Path.home() / "sch-intercom-test-screens"
        screens.mkdir(exist_ok=True)
        roles = self.roles()
        long = "Συντονιστής Περιβαλλοντικών Προγραμμάτων"
        before = len(roles.all())
        added = [roles.add(long)]
        while len(roles.all()) < 60:
            added.append(roles.add(f"Ρόλος δοκιμής {len(roles.all())}"))
        self.to_teachers()
        teacher = self.by_user("achristodoulou")
        self.teachers().update(teacher.id, teacher.surname, teacher.first_name,
                               teacher.username, teacher.section,
                               roles=[added[0].id])
        self.panel.refresh()
        self.settle()
        cell = self.panel.row("achristodoulou").roles_box
        first = cell.pills[0]
        elided = first.text().endswith("…") and first.toolTip() == long
        fits = cell.sizeHint().width() <= qr.px(qr.CELL_WIDTH)
        seen = {}

        def checks(dialog):
            self.settle(6)
            grid = dialog.roles
            seen["checks"] = (grid.sizeHint().height() <= grid.cap_height,
                              grid.checks[added[0].id].toolTip() == long,
                              dialog.sizeHint().height())
            dialog.grab().save(str(screens / "roloi-polloi-epexergasia.png"))
        self.answers.append(checks)
        self.panel.row("achristodoulou").actions["edit"].trigger()
        self.settle()

        def measure(dialog):
            self.settle(6)
            seen["dialog"] = (len(dialog.rows), dialog.height(), dialog.sizeHint().height(),
                              dialog.rows_host.sizeHint().height()
                              > dialog.scroll.height())
            dialog.grab().save(str(screens / "roloi-polloi-diaxeirisi.png"))
        with mock.patch.object(qr, "screen_height", return_value=728):   # 1366×768
            self.manage(measure)
        rows, height, hint, scrolls = seen.get("dialog", (0, 0, 0, False))
        grid_ok, grid_tip, edit_height = seen.get("checks", (False, False, 0))
        # Επαναφορά: οι πρόσθετοι ρόλοι σβήνουν (και από τον εκπαιδευτικό).
        for role in added:
            roles.delete(role.id)
        self.teachers().update(teacher.id, teacher.surname, teacher.first_name,
                               teacher.username, teacher.section, roles=teacher.roles)
        self.to_teachers()
        self.panel.refresh()
        self.settle()
        ok = (elided and fits and rows == 60 and max(height, hint) <= 728 and scrolls
              and grid_ok and grid_tip and edit_height <= 728 and len(roles.all()) == before)
        return ok, (f"κομμένο={elided} «{first.text()}», χωρά={fits}; Διαχείριση: {rows} ρόλοι, "
                    f"ύψος {height}/{hint} ≤ 728, κύλιση={scrolls}; Επεξεργασία: κύλιση "
                    f"κουτακιών={grid_ok}, tooltip={grid_tip}, ύψος {edit_height}")

    def s14_screens(self):
        screens = Path.home() / "sch-intercom-test-screens"
        screens.mkdir(exist_ok=True)
        from tools.security_demo import DEMO_TEACHERS
        from director.teachers import random_code, suggest_username
        teachers = self.teachers()
        for row in list(teachers.all()):
            teachers.delete(row.id)
        for surname, first, section, _login, roles in DEMO_TEACHERS:
            roles = [r for r in roles if r in self.roles().names()]
            teacher = teachers.add(surname, first,
                                   suggest_username(first, surname, teachers.usernames()),
                                   section, random_code(), roles=roles)
            if surname == "Παππά":
                teachers.set_active(teacher.id, False)
        saved = []

        def shot(name: str, widget=None) -> None:
            self.settle(12)
            path = screens / f"{name}.png"
            (widget or self.window).grab().save(str(path))
            saved.append(path.name)

        self.to_teachers()
        self.panel.refresh()
        shot("roloi-ekpaideutikoi")
        shot("roloi-filtro", self.panel.role_filter.menu)
        self.panel.set_filter("parallel")
        shot("roloi-filtro-energo")
        self.panel.set_filter(None)

        def capture(name):
            def run(dialog):
                self.settle(12)
                path = screens / f"{name}.png"
                dialog.grab().save(str(path))
                saved.append(path.name)
            return run
        self.answers.append(capture("roloi-epexergasia"))
        self.panel.row("ndimitriou").actions["edit"].trigger()
        self.settle()
        page = self.window.messages_page
        page.show_tab("Ρυθμίσεις")
        shot("roloi-rythmiseis")
        self.manage(capture("roloi-diaxeirisi"))
        expected = 6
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
            ("Ενεργοποίηση: κάρτα «Ρόλοι εκπαιδευτικών» με 13 ρόλους",
             self.s01_enable_defaults),
            ("Νέος εκπαιδευτικός με τμήμα και ρόλο (στήλη «Τμήμα · Ρόλοι»)",
             self.s02_new_with_section_and_role),
            ("Τρεις ρόλοι: όσοι δεν χωρούν γίνονται «+N»", self.s03_two_roles_plus_more),
            ("Κρυπτογραφημένα και μετά από επανεκκίνηση", self.s04_encrypted_and_restart),
            ("Φίλτρο ρόλων: ρόλος, Υπεύθυνοι τμήματος, Όλοι", self.s05_filter),
            ("⋮ Επεξεργασία…: αλλαγή ρόλων", self.s06_edit_roles),
            ("Απενεργοποιημένος δεν μετρά στο φίλτρο", self.s07_disabled_not_counted),
            ("Διαχείριση ρόλων: νέος ρόλος", self.s08_new_role),
            ("Διπλό ή δεσμευμένο όνομα απορρίπτεται", self.s09_bad_names),
            ("Μετονομασία ρόλου φαίνεται στη στήλη", self.s10_rename),
            ("Διαγραφή ρόλου τον αφαιρεί από τους εκπαιδευτικούς", self.s11_delete),
            ("Εισαγωγή από .data: προτάσεις ρόλων, μόνο προσθήκη", self.s12_import_suggests),
            ("Κλείδωμα με ανοιχτή τη «Διαχείριση ρόλων»", self.s13_lock_closes_manage),
            ("60 ρόλοι, όνομα 40 χαρακτήρων: χωρά σε 1366×768", self.s13b_many_long_roles),
            ("Στιγμιότυπα για οπτικό έλεγχο", self.s14_screens),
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
    base = Path(tempfile.mkdtemp(prefix="sch-roles-test-"))
    print(f"Προσωρινός φάκελος: {base}", flush=True)
    try:
        return LiveTest(base, app).run()
    finally:
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
