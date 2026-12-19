"""Μηνύματα → ρόλοι εκπαιδευτικών: director/teacher_roles.py, ρόλοι στους λογαριασμούς,
προτάσεις από sch-apps και η εμφάνιση (qt_teacher_roles, qt_teachers, qt_messages).
Mockup: project files roloi/v1 (εγκρίθηκε 19/12/2026)."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from shared.ui.offscreen import use_offscreen
use_offscreen()

from director import school_import as si  # noqa: E402
from director import teacher_roles as tr  # noqa: E402
from director import teachers as tm  # noqa: E402
from director.messages_store import MessagesError, MessagesStore  # noqa: E402
from director.teacher_roles import TeacherRoles  # noqa: E402
from director.teachers import Teachers  # noqa: E402

QT_ERROR = None
try:
    from PySide6.QtWidgets import QDialog, QLabel
    from director.qt_gui import create_application
    from director import qt_messages as qm
    from director import qt_school_import as qi
    from director import qt_teacher_roles as qr
    from director import qt_teachers as qt
    from director.qt_gui import px as px_
    from shared.ui import theme
except ImportError as exc:  # pragma: no cover
    QT_ERROR = exc

PASSWORD = "school-2026"
CODE = "12345678"
DATA = Path(__file__).resolve().parent / "data" / "schapps-demo.data"
DATA_PASSWORD = "sch-apps-2026"


def _fast():
    return mock.patch.object(tm, "HASH_ITERATIONS", 1000)


def staff(*rows):
    """Εκπαιδευτικοί sch-apps: (id, όνομα, serviceType, branch, role)."""
    return [{"id": sid, "code": sid, "shortName": name, "name": name, "role": role,
             "serviceType": service, "branch": branch}
            for sid, name, service, branch, role in rows]


class _StoreCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.store = MessagesStore(self.folder)
        self.store.create(PASSWORD)
        patch = _fast()
        patch.start()
        self.addCleanup(patch.stop)
        self.teachers = Teachers(self.store)
        self.roles = TeacherRoles(self.store)

    def add(self, surname, first, username, section="", roles=()):
        return self.teachers.add(surname, first, username, section, CODE, roles=roles)


class SuggestTests(unittest.TestCase):
    def test_service_type_branch_and_role(self):
        cases = [(("inclusion", "ΠΕ70.50", "teacher"), ["inclusion"]),
                 (("parallel", "ΠΕ70.50", "teacher"), ["parallel"]),
                 (("zep", "ΠΕ70", "teacher"), ["zep"]),
                 (("oloimero", "ΠΕ70", "teacher"), ["oloimero"]),
                 (("specialty", "ΠΕ06", "teacher"), ["english"]),
                 (("specialty", "PE06", "teacher"), ["english"]),       # λατινικά
                 (("specialty", "ΠΕ 05", "teacher"), ["french"]),
                 (("specialty", "ΠΕ79.01", "teacher"), ["music"]),
                 (("specialty", "ΠΕ91.01", "teacher"), ["theatre"]),
                 (("specialty", "ΠΕ86", "teacher"), ["informatics"]),
                 (("specialty", "ΠΕ11", "teacher"), ["physical"]),
                 (("specialty", "ΠΕ08", "teacher"), ["art"]),
                 (("specialty", "ΠΕ07", "teacher"), ["german"]),
                 (("classroom", "ΠΕ70", "deputy"), ["deputy"]),
                 (("oloimero", "ΠΕ70", "deputy"), ["oloimero", "deputy"]),
                 (("classroom", "ΠΕ70", "teacher"), []),
                 (("classroom", "ΠΕ70", "director"), []),
                 (("psychologist", "ΠΕ23", "teacher"), []),
                 (("", "", ""), [])]
        for args, wanted in cases:
            with self.subTest(args=args):
                self.assertEqual(tr.suggest(*args), wanted)

    def test_defaults_have_no_section_head(self):
        names = [name for _key, name in tr.DEFAULT_ROLES]
        self.assertEqual(len(names), 13)
        self.assertNotIn(tr.SECTION_HEAD, names)
        self.assertIn("Τμήμα Υποδοχής (ΖΕΠ)", names)


class RolesTests(_StoreCase):
    def test_defaults_then_add_rename_delete(self):
        self.assertEqual([r.name for r in self.roles.all()], [n for _k, n in tr.DEFAULT_ROLES])
        role = self.roles.add("  Υπεύθυνος   βιβλιοθήκης ")
        self.assertEqual(role.name, "Υπεύθυνος βιβλιοθήκης")
        self.assertEqual(self.roles.all()[-1], role)
        self.roles.rename("german", "Γερμανικών (ΠΕ07)")
        self.assertEqual(self.roles.names()["german"], "Γερμανικών (ΠΕ07)")
        # Όλα μέσα στο κρυπτογραφημένο αρχείο.
        raw = (self.folder / "messages.sicm").read_bytes()
        self.assertNotIn("βιβλιοθήκης".encode(), raw)
        self.assertNotIn("βιβλιοθήκης".encode("utf-16-le"), raw)
        reopened = MessagesStore(self.folder)
        reopened.unlock(PASSWORD)
        self.assertIn("Υπεύθυνος βιβλιοθήκης", TeacherRoles(reopened).names().values())

    def test_name_problems(self):
        for name, text in (("   ", tr.TEXT_NO_NAME), ("x" * 41, tr.TEXT_LONG),
                           ("υπευθυνος  τμηματος", tr.TEXT_RESERVED),
                           ("Υπεύθυνοι τμήματος", tr.TEXT_RESERVED),
                           ("αγγλικων", tr.TEXT_TAKEN.format("Αγγλικών"))):
            with self.subTest(name=name):
                with self.assertRaises(MessagesError) as caught:
                    self.roles.add(name)
                self.assertEqual(str(caught.exception), text)
        # Μετονομασία στο ίδιο όνομα (π.χ. μόνο τόνος) επιτρέπεται.
        self.assertEqual(self.roles.rename("english", "ΑΓΓΛΙΚΩΝ").name, "ΑΓΓΛΙΚΩΝ")
        with self.assertRaises(MessagesError):
            self.roles.rename("nope", "Κάτι")

    def test_teacher_roles_saved_cleaned_and_counted(self):
        a = self.add("Αθανασίου", "Ελένη", "eathanasiou", "Α1", ["deputy", "nope", "english"])
        self.assertEqual(a.roles, ("english", "deputy"))      # σειρά καταλόγου, χωρίς άγνωστους
        b = self.add("Βλάχου", "Ζωή", "zvlachou", "", ["english"])
        self.assertEqual(self.roles.counts()["english"], 2)
        self.teachers.set_active(b.id, False)
        self.assertEqual(self.roles.counts()["english"], 1)    # μόνο ενεργοί
        # roles=None: η επεξεργασία χωρίς ρόλους τους κρατά.
        self.teachers.update(a.id, "Αθανασίου", "Ελένη", "eathanasiou", "Α1")
        self.assertEqual(self.teachers.get(a.id).roles, ("english", "deputy"))
        self.teachers.update(a.id, "Αθανασίου", "Ελένη", "eathanasiou", "Α1", roles=["music"])
        self.assertEqual(self.teachers.get(a.id).roles, ("music",))

    def test_delete_removes_role_from_teachers(self):
        a = self.add("Αθανασίου", "Ελένη", "eathanasiou", "", ["music", "theatre"])
        self.roles.delete("music")
        self.assertEqual(self.teachers.get(a.id).roles, ("theatre",))
        self.assertNotIn("music", self.roles.names())
        with self.assertRaises(MessagesError):
            self.roles.delete("music")


class ImportRolesTests(_StoreCase):
    def data_file(self, people) -> Path:
        payload = copy.deepcopy(si.open_schapps(DATA, DATA_PASSWORD).payload)
        payload["staffByYear"]["2026-2027"] = people
        path = self.folder / "roles.data"
        path.write_text(json.dumps(si.encrypt_box(payload, "x", iterations=1000)),
                        encoding="utf-8")
        return path

    def test_source_reads_branch_and_role(self):
        path = self.data_file(staff(("s1", "Κυριακίδης Λευτέρης", "specialty", "ΠΕ06", "teacher"),
                                    ("s2", "Δημητρίου Νίκος", "classroom", "ΠΕ70", "deputy")))
        source = si.open_schapps(path, "x").source("2026-2027")
        self.assertEqual([(t.branch, t.staff_role, t.suggested_roles) for t in source.teachers],
                         [("ΠΕ06", "teacher", ["english"]), ("ΠΕ70", "deputy", ["deputy"])])

    def test_plan_adds_only_missing_roles_and_apply_keeps_manual_ones(self):
        tsakiri = self.add("Τσακίρη", "Φανή", "ftsakiri", "", ["parallel", "music"])
        mavridis = self.add("Μαυρίδης", "Αντώνης", "amavridis", "ΣΤ2")
        off = self.add("Παππά", "Ιουλία", "ipappa", "")
        self.teachers.set_active(off.id, False)
        same = self.add("Κυριακίδης", "Λευτέρης", "lkyriakidis", "", ["english"])
        self.roles.delete("german")
        path = self.data_file(staff(
            ("s1", "Τσακίρη Φανή", "inclusion", "ΠΕ70.50", "teacher"),
            ("s2", "Μαυρίδης Αντώνης", "oloimero", "ΠΕ70", "teacher"),
            ("s3", "Παππά Ιουλία", "specialty", "ΠΕ06", "teacher"),
            ("s4", "Κυριακίδης Λευτέρης", "specialty", "ΠΕ06", "teacher"),
            ("s5", "Πολυχρόνη Λένα", "specialty", "ΠΕ05", "teacher"),
            ("s6", "Βέρρα Άννα", "specialty", "ΠΕ07", "teacher")))
        source = si.open_schapps(path, "x").source("2026-2027")
        records = self.store.load()["teachers"]
        plan = si.plan_teachers(self.teachers.all(), records, source.teachers,
                                [r.id for r in self.roles.all()])
        added = {t.username: roles for t, roles in plan.roles}
        self.assertEqual(added, {"ftsakiri": ["inclusion"], "amavridis": ["oloimero"]})
        new = {item.full_name: plan.new_roles[id(item)] for item in plan.new}
        self.assertEqual(new, {"Πολυχρόνη Λένα": ["french"], "Βέρρα Άννα": []})  # σβησμένος ρόλος
        # Ο Μαυρίδης αλλάζει τμήμα (ΣΤ2 → χωρίς) ΚΑΙ παίρνει ρόλο: δύο ομάδες.
        self.assertIn(mavridis.id, [t.id for t, _i in plan.changed])
        self.assertEqual(plan.unchanged, 2)       # Παππά (ανενεργή), Κυριακίδης
        chosen_roles = [(t, r) for t, r in plan.roles if t.id == tsakiri.id]
        si.apply_teachers(self.store, plan, plan.new, [], chosen_roles, iterations=1000)
        self.assertEqual(self.teachers.get(tsakiri.id).roles, ("music", "inclusion", "parallel"))
        self.assertEqual(self.teachers.get(mavridis.id).roles, ())          # ξετσεκαρίστηκε
        self.assertEqual(self.teachers.get(same.id).roles, ("english",))
        by_name = {t.full_name: t for t in self.teachers.all()}
        self.assertEqual(by_name["Πολυχρόνη Λένα"].roles, ("french",))
        record = next(r for r in self.store.load()["teachers"] if r["id"] == tsakiri.id)
        self.assertEqual((record["branch"], record["staff_role"]), ("ΠΕ70.50", "teacher"))

    def test_csv_import_suggests_no_roles(self):
        self.add("Τσακίρη", "Φανή", "ftsakiri")
        plan = si.plan_teachers(self.teachers.all(), self.store.load()["teachers"],
                                [si.InTeacher("ΤΣΑΚΙΡΗ", "ΦΑΝΗ", None),
                                 si.InTeacher("ΝΕΑ", "ΓΙΑ", None)])
        self.assertEqual(plan.roles, [])
        self.assertEqual(plan.new_roles[id(plan.new[0])], [])


@unittest.skipIf(QT_ERROR is not None, f"PySide6: {QT_ERROR}")
class QtTests(_StoreCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_application()

    def setUp(self):
        super().setUp()
        self.answers: list = []
        self.dialogs: list = []

    def hook(self, dialog) -> int:
        self.dialogs.append(dialog)
        answer = self.answers.pop(0) if self.answers else None
        if answer is not None:
            answer(dialog)
        if dialog.result() != QDialog.DialogCode.Accepted:
            dialog.reject()
        return dialog.result()

    def panel(self):
        panel = qt.TeachersPanel(self.teachers, self.hook)
        self.addCleanup(panel.deleteLater)
        panel.resize(1100, 700)
        panel.refresh()
        return panel

    def test_cell_fits_real_width(self):
        cell = qr.roles_cell("", ["Μουσικής", "Θεατρικής Αγωγής"], width=px_(130))
        self.assertEqual([p.text() for p in cell.pills], ["Μουσικής"])
        self.assertEqual((cell.more.text(), cell.more.toolTip()), ("+1", "Θεατρικής Αγωγής"))
        self.assertEqual(cell.section.text(), qt.NO_SECTION)
        self.assertTrue(cell.section.isHidden())
        wide = qr.roles_cell("", ["Μουσικής", "Θεατρικής Αγωγής"], width=px_(400))
        self.assertEqual(len(wide.pills), 2)
        self.assertIsNone(wide.more)
        # Όνομα 40 χαρακτήρων: κόβεται με «…» στο πραγματικό πλάτος, πλήρες στο tooltip.
        long = "Συντονιστής Περιβαλλοντικών Προγραμμάτων"
        self.assertEqual(len(long), 40)
        for section in ("", "Α1"):
            cell = qr.roles_cell(section, [long, "Μουσικής"])
            cell.adjustSize()
            pill = cell.pills[0]
            self.assertTrue(pill.text().endswith("…"), pill.text())
            self.assertEqual(pill.toolTip(), long)
            self.assertEqual(cell.more.text(), "+1")
            self.assertLessEqual(cell.sizeHint().width(), px_(qr.CELL_WIDTH))

    def test_new_roles_shown_before_existing(self):
        existing = ["Μουσικής", "Καλλιτεχνικών", "Θεατρικής Αγωγής", "Παράλληλη Στήριξη"]
        cell = qr.roles_cell("", existing, new=["Τμήμα Ένταξης"], width=px_(200))
        self.assertEqual(cell.pills[0].text(), "+ Τμήμα Ένταξης")
        self.assertEqual(cell.pills[0].objectName(), "roleNew")
        hidden = cell.more.toolTip().split(", ")
        self.assertNotIn("+ Τμήμα Ένταξης", hidden)
        self.assertEqual(hidden, existing[len(cell.pills) - 1:])

    def test_role_checks_elide_and_scroll(self):
        long = "Συντονιστής Περιβαλλοντικών Προγραμμάτων"
        roles = [tr.Role(f"r{i}", long if i == 0 else f"Ρόλος {i}") for i in range(60)]
        checks = qr.RoleChecks(roles, ["r0"])
        self.addCleanup(checks.deleteLater)
        self.assertTrue(checks.checks["r0"].text().endswith("…"))
        self.assertEqual(checks.checks["r0"].toolTip(), long)
        self.assertEqual(checks.value(), ["r0"])
        self.assertLessEqual(checks.sizeHint().height(), checks.cap_height)
        self.assertLessEqual(checks.sizeHint().width(),
                             px_(theme.TEACHER_DIALOG_WIDTH) - 2 * px_(15))
        few = qr.RoleChecks(roles[1:4])
        self.addCleanup(few.deleteLater)
        self.assertLess(few.sizeHint().height(), few.cap_height)

    def test_roles_dialog_fits_small_screen(self):
        for index in range(47):
            self.roles.add(f"Ρόλος δοκιμής {index}")
        with mock.patch.object(qr, "screen_height", return_value=728):   # 1366×768
            dialog = qr.RolesDialog(self.roles, self.hook, heads=lambda: 0)
            self.addCleanup(dialog.deleteLater)
            dialog.adjustSize()
            self.assertEqual(len(dialog.rows), 60)
            self.assertLessEqual(dialog.sizeHint().height(), 728)
            self.assertLessEqual(dialog.height(), 728)
            self.assertGreater(dialog.rows_host.sizeHint().height(),
                               dialog.scroll.sizeHint().height())       # κυλά
            dialog.start_new()
            self.assertLessEqual(dialog.sizeHint().height(), 728)
        few = TeacherRoles(self.store)
        for role in few.all()[13:]:
            few.delete(role.id)
        dialog = qr.RolesDialog(few, self.hook, heads=lambda: 0)
        self.addCleanup(dialog.deleteLater)
        self.assertLess(dialog.scroll.sizeHint().height(), dialog.list_cap())

    def test_delete_note_counts_inactive(self):
        self.assertEqual(qr.delete_note(0, 0), "Δεν τον έχει κανένας εκπαιδευτικός.")
        self.assertEqual(qr.delete_note(1, 0), "Αφαιρείται από 1 εκπαιδευτικό.")
        self.assertEqual(qr.delete_note(0, 1),
                         "Αφαιρείται από 1 εκπαιδευτικό (απενεργοποιημένο).")
        self.assertEqual(qr.delete_note(2, 1),
                         "Αφαιρείται από 3 εκπαιδευτικούς (1 απενεργοποιημένος).")
        off = self.add("Παππά", "Ιουλία", "ipappa", "", ["music"])
        self.teachers.set_active(off.id, False)
        self.assertEqual(self.roles.holders("music"), (0, 1))
        self.assertEqual(self.roles.counts()["music"], 0)        # το φίλτρο: μόνο ενεργοί
        seen = {}

        def confirm(dialog):
            seen["note"] = dialog.note.text()
            dialog.ok.click()
        dialog = qr.RolesDialog(self.roles, self.hook, heads=lambda: 0)
        self.addCleanup(dialog.deleteLater)
        self.answers.append(confirm)
        self.assertTrue(dialog.delete("music"))
        self.assertEqual(seen["note"], "Αφαιρείται από 1 εκπαιδευτικό (απενεργοποιημένο).")
        self.assertEqual(self.teachers.get(off.id).roles, ())

    def test_column_and_filter(self):
        self.add("Αθανασίου", "Ελένη", "eathanasiou", "Α1")
        self.add("Δημητρίου", "Νίκος", "ndimitriou", "Β2", ["deputy"])
        self.add("Χριστοδούλου", "Άρης", "achristodoulou", "", ["music", "theatre"])
        off = self.add("Παππά", "Ιουλία", "ipappa", "", ["music"])
        self.teachers.set_active(off.id, False)
        panel = self.panel()
        row = panel.row("ndimitriou")
        self.assertEqual((row.section.text(), row.role_names), ("Β2", ["Υποδιευθυντής"]))
        self.assertEqual(panel.title.text(), "Εκπαιδευτικοί (4)")
        menu = {a.text().split("\t")[0]: (a.text().split("\t")[1], a.isEnabled())
                for a in panel.role_filter.menu.actions() if a.text()}
        self.assertEqual(menu["Όλοι"], ("4", True))
        self.assertEqual(menu["Υπεύθυνοι τμήματος"], ("2", True))
        self.assertEqual(menu["Μουσικής"], ("1", True))        # η ανενεργή δεν μετρά
        self.assertEqual(menu["Γαλλικών"], ("0", False))
        panel.role_filter.actions_by_key["music"].trigger()
        self.assertEqual([r.teacher.username for r in panel.rows], ["achristodoulou"])
        self.assertEqual(panel.title.text(), "Εκπαιδευτικοί (1 από 4)")
        self.assertEqual((panel.role_filter.text(), panel.role_filter.property("set")),
                         ("Μουσικής", "true"))
        panel.set_filter(qr.FILTER_SECTION)
        self.assertEqual(sorted(r.teacher.username for r in panel.rows),
                         ["eathanasiou", "ndimitriou"])
        panel.set_filter(None)
        self.assertEqual(len(panel.rows), 4)
        self.assertEqual(panel.role_filter.text(), qr.ALL_TEXT)

    def test_dialog_saves_roles_and_shows_section_hint(self):
        panel = self.panel()
        seen = {}

        def new(dialog):
            dialog.surname.setText("Δημητρίου")
            dialog.first_name.setText("Νίκος")
            dialog._suggest()
            dialog.section.setText("β2")
            seen["hint"] = (dialog.section_hint.isHidden(), dialog.section_hint.text())
            dialog.roles.checks["deputy"].setChecked(True)
            dialog.roles.checks["oloimero"].setChecked(True)
            dialog.ok.click()
        self.answers.append(new)
        self.assertTrue(panel.new())
        self.assertEqual(seen["hint"], (False, "Υπεύθυνος τμήματος Β2: από το πεδίο «Τμήμα»."))
        teacher = panel.row("ndimitriou").teacher
        self.assertEqual(teacher.roles, ("oloimero", "deputy"))

        def edit(dialog):
            seen["checked"] = dialog.roles.value()
            dialog.section.setText("")
            seen["hidden"] = dialog.section_hint.isHidden()
            dialog.roles.checks["oloimero"].setChecked(False)
            dialog.ok.click()
        self.answers.append(edit)
        self.assertTrue(panel.edit(teacher.id))
        self.assertEqual(seen["checked"], ["oloimero", "deputy"])
        self.assertTrue(seen["hidden"])
        self.assertEqual(self.teachers.get(teacher.id).roles, ("deputy",))

    def test_roles_dialog_add_rename_delete(self):
        self.add("Χριστοδούλου", "Άρης", "achristodoulou", "Β1", ["music"])
        dialog = qr.RolesDialog(self.roles, self.hook, heads=lambda: 1)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(len(dialog.rows), 13)
        self.assertEqual(dialog.heads_label.text(), "από το «Τμήμα» · 1")
        self.assertEqual(dialog.row("Μουσικής").count.text(), "1 εκπαιδευτικός")
        self.assertEqual(dialog.row("Γαλλικών").count.text(), "0 εκπαιδευτικοί")
        dialog.new_button.click()
        self.assertFalse(dialog.new_row.isHidden())
        dialog.new_name.setText("μουσικής")
        self.assertFalse(dialog.add())
        self.assertEqual(dialog.error.text(), tr.TEXT_TAKEN.format("Μουσικής"))
        dialog.new_name.setText("Υπεύθυνος βιβλιοθήκης")
        self.assertTrue(dialog.add())
        self.assertTrue(dialog.new_row.isHidden())
        self.assertEqual(dialog.rows[-1].role.name, "Υπεύθυνος βιβλιοθήκης")

        def rename(d):
            d.name.setText("Βιβλιοθήκη")
            d.ok.click()
        self.answers.append(rename)
        dialog.row("Υπεύθυνος βιβλιοθήκης").actions["rename"].trigger()
        self.assertEqual(dialog.rows[-1].role.name, "Βιβλιοθήκη")
        seen = {}

        def delete(d):
            seen["note"] = d.note.text()
            d.ok.click()
        self.answers.append(delete)
        dialog.row("Μουσικής").actions["delete"].trigger()
        self.assertEqual(seen["note"], "Αφαιρείται από 1 εκπαιδευτικό.")
        self.assertNotIn("Μουσικής", [r.role.name for r in dialog.rows])
        self.assertEqual(self.teachers.all()[0].roles, ())
        self.answers.append(None)                     # «Άκυρο»: μένει
        dialog.row("Γαλλικών").actions["delete"].trigger()
        self.assertIn("Γαλλικών", [r.role.name for r in dialog.rows])
        self.assertTrue(dialog.changed)

    def test_settings_card_and_lock_closes_roles_dialog(self):
        page = qm.MessagesPage(self.store, dialog_hook=lambda d: None)
        self.addCleanup(page.deleteLater)
        page.password.setText(PASSWORD)
        self.assertTrue(page.try_unlock())
        page.show_tab(qm.TAB_SETTINGS)
        self.assertEqual([p.text() for p in page.roles_card.pills],
                         [n for _k, n in tr.DEFAULT_ROLES])
        page.teachers_panel.set_filter(qr.FILTER_SECTION)

        def manage(dialog):
            self.assertIsInstance(dialog, qr.RolesDialog)
            dialog.new_button.click()
            dialog.new_name.setText("Βιβλιοθήκη")
            dialog.add()
            page.lock()                       # κλείδωμα όσο ήταν ανοιχτός
            seen["visible"] = dialog.isVisible()
            seen["allowed"] = dialog.allowed()
        seen = {}
        page.dialog_hook = manage
        page.manage_roles()
        self.assertEqual(seen, {"visible": False, "allowed": False})
        self.assertIsNone(page.teachers_panel.role_filter.value)
        page.password.setText(PASSWORD)
        self.assertTrue(page.try_unlock())
        page.show_tab(qm.TAB_SETTINGS)
        self.assertEqual(page.roles_card.pills[-1].text(), "Βιβλιοθήκη")
        page.lock()
        self.assertFalse(page.manage_roles())

    def test_import_preview_groups_roles(self):
        self.add("Τσακίρη", "Φανή", "ftsakiri", "", ["parallel"])
        payload = copy.deepcopy(si.open_schapps(DATA, DATA_PASSWORD).payload)
        payload["staffByYear"]["2026-2027"] = staff(
            ("s1", "Τσακίρη Φανή", "inclusion", "ΠΕ70.50", "teacher"),
            ("s2", "Πολυχρόνη Λένα", "specialty", "ΠΕ05", "teacher"))
        source = si.SchAppsFile(DATA, payload).source("2026-2027")
        dialog = qi.TeacherPreviewDialog(self.store, source, iterations=1000)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(set(dialog.groups), {"new", "roles"})
        self.assertEqual(dialog.ok.text(), "Εισαγωγή (2)")
        cells = [w for w in dialog.inner.findChildren(QLabel) if w.objectName() == "roleNew"]
        self.assertEqual([c.text() for c in cells], ["+ Τμήμα Ένταξης"])
        dialog.run()
        self.assertEqual(self.teachers.all()[1].roles, ("inclusion", "parallel"))
        self.assertEqual(self.teachers.all()[0].roles, ("french",))


if __name__ == "__main__":
    unittest.main()
