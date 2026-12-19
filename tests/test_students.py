"""Μηνύματα → Μαθητές και εισαγωγή από sch-apps (.data) / myschool (CSV).

director/students.py, director/school_import.py, director/qt_students.py,
director/qt_school_import.py (αποφάσεις χρήστη 18/12/2026).
"""
from __future__ import annotations

from pathlib import Path
import json
import tempfile
import unittest
from unittest import mock

from shared.ui.offscreen import use_offscreen
use_offscreen()

from director import school_import as si  # noqa: E402
from director import students as sm  # noqa: E402
from director import teachers as tm  # noqa: E402
from director.messages_store import MessagesError, MessagesStore  # noqa: E402
from director.students import Students  # noqa: E402
from director.teachers import Teachers  # noqa: E402

QT_ERROR = None
try:
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QDialog
    from director.qt_gui import create_application
    from director import qt_messages as qm
    from director import qt_school_import as qi
    from director import qt_students as qs
except ImportError as exc:  # pragma: no cover
    QT_ERROR = exc

PASSWORD = "school-2026"
DATA = Path(__file__).resolve().parent / "data" / "schapps-demo.data"
#: Το tests/data/schapps-demo.data το έφτιαξε ο ίδιος ο κώδικας του sch-apps
#: (SchoolDataCodec.encode του index.html, σε Node) με αυτόν τον κωδικό.
DATA_PASSWORD = "sch-apps-2026"
STUDENT_HEAD = "Α/Α;Αριθμός μητρώου;Επώνυμο μαθητή;Όνομα μαθητή;Όνομα πατέρα;Διεύθυνση;Τηλέφωνο"
TEACHERS_CSV = """;;;;1/1;
1ο ΔΗΜΟΤΙΚΟ ΣΧΟΛΕΙΟ ΔΟΚΙΜΗΣ;;;;;
ΟΔΟΣ 1 - 00000;;;;;
Τηλέφωνο: 2100000000;;;;;
;;;;Σχολικό έτος;2026-2027
;;;;Ημ/νία;18/12/2026
Γενικά στοιχεία εργαζόμενων;;;;;
Α/Α;Επώνυμο;Όνομα;Όνομα πατέρα;;
1;ΑΘΑΝΑΣΙΟΥ;ΕΛΕΝΗ;ΚΩΝΣΤΑΝΤΙΝΟΣ;;
2;ΚΥΡΙΑΚΙΔΗΣ;ΛΕΥΤΕΡΗΣ;ΓΙΩΡΓΟΣ;;
"""


def students_csv(*blocks, year="2026-2027") -> bytes:
    """CSV «Γενικά στοιχεία μαθητών» σε Windows-1253: blocks = (τμήμα, [(ΑΜ, επ, όν)])."""
    rows = [";;;;1/1;", f";;;;Σχολικό έτος;{year}", "Γενικά στοιχεία μαθητών;;;;;"]
    for section, students in blocks:
        rows += [f"Τμήμα: ;;;{section};;", STUDENT_HEAD]
        rows += [f"{n};{am};{last};{first};ΠΑΤΕΡΑΣ;Οδός 1;2100000000"
                 for n, (am, last, first) in enumerate(students, 1)]
    return "\r\n".join(rows).encode("cp1253")


def _fast():
    return mock.patch.object(tm, "HASH_ITERATIONS", 1000)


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
        self.students = Students(self.store)
        self.teachers = Teachers(self.store)

    def write(self, name: str, data: bytes) -> Path:
        path = self.folder / name
        path.write_bytes(data)
        return path


class RulesTests(unittest.TestCase):
    def test_same_student_ignores_accents_case_and_spaces(self):
        self.assertEqual(sm.student_key("Αντωνιάδης", "Ιωάννης", " 270"),
                         sm.student_key("ΑΝΤΩΝΙΑΔΗΣ", "ιωαννης", "270"))
        self.assertNotEqual(sm.student_key("Α", "Β", "270"), sm.student_key("Α", "Γ", "270"))
        self.assertEqual(sm.name_key("Παπάς"), sm.name_key("ΠΑΠΑΣ"))

    def test_section_order_follows_grades(self):
        self.assertEqual(sm.sort_sections(["ΣΤ1", "Α10", "Β1", "Α2", "Ε1", "ΤΑ", "Α1"]),
                         ["Α1", "Α2", "Α10", "Β1", "Ε1", "ΣΤ1", "ΤΑ"])

    def test_class_names_become_sections(self):
        self.assertEqual([si.class_section(n) for n in
                          ("Στ1", "στ 2", "Β'1", "α1", "Ε1-Γαλ", "Τμήμα Ένταξης", "ΖΕΠ")],
                         ["ΣΤ1", "ΣΤ2", "Β1", "Α1", "", "", "ΖΕΠ"])

    def test_split_full_name(self):
        self.assertEqual(si.split_name("Αθανασίου  Ελένη"), ("Αθανασίου", "Ελένη"))
        self.assertEqual(si.split_name("Παπαδοπούλου Μαρία Ελένη"),
                         ("Παπαδοπούλου", "Μαρία Ελένη"))
        self.assertEqual(si.split_name("Μόνο"), ("Μόνο", ""))

    def test_decode_utf8_and_windows_1253(self):
        text = "Επώνυμο;Όνομα"
        for data in (text.encode("cp1253"), text.encode("utf-8"),
                     b"\xef\xbb\xbf" + text.encode("utf-8")):
            self.assertEqual(si.decode_text(data), text)

    def test_csv_delimiter_detection(self):
        self.assertEqual(si.csv_rows("α,β,\"γ;δ\"\n1,2,3"), [["α", "β", "γ;δ"], ["1", "2", "3"]])
        self.assertEqual(si.csv_rows("α\tβ\n1\t2"), [["α", "β"], ["1", "2"]])

    def test_student_problems(self):
        self.assertEqual(sm.student_problem("", "Β", "Α1", ""), sm.TEXT_NO_SURNAME)
        self.assertEqual(sm.student_problem("Α", " ", "Α1", ""), sm.TEXT_NO_FIRST)
        self.assertEqual(sm.student_problem("Α", "Β", "", ""), sm.TEXT_NO_SECTION)
        self.assertEqual(sm.student_problem("Α", "Β", "Α1", "12-3"), sm.TEXT_AM)
        self.assertIsNone(sm.student_problem("Α", "Β", "α1", ""))

    def test_school_year_switches_in_september(self):
        from datetime import date
        self.assertEqual(qi.current_school_year(date(2026, 12, 18)), "2026-2027")
        self.assertEqual(qi.current_school_year(date(2027, 6, 30)), "2026-2027")
        self.assertEqual(qi.current_school_year(date(2027, 9, 1)), "2027-2028")


class StudentsTests(_StoreCase):
    def test_add_update_delete_inside_encrypted_file(self):
        student = self.students.add("Αλεξίου", "Στέφανος", "α1", "4847")
        self.assertEqual((student.section, student.am), ("Α1", "4847"))
        self.assertNotIn("Αλεξίου".encode(), self.store.path.read_bytes())
        moved = self.students.update(student.id, "Αλεξίου", "Στέφανος", "Β2", "4847")
        self.assertEqual(moved.section, "Β2")
        self.assertEqual(self.students.sections(), ["Β2"])
        self.students.delete(student.id)
        self.assertEqual(self.students.all(), [])
        with self.assertRaises(MessagesError):
            self.students.delete(student.id)

    def test_am_is_not_unique_but_same_student_is_rejected(self):
        self.students.add("Αλεξίου", "Στέφανος", "Α1", "100")
        self.students.add("Βλάχου", "Ιωάννα", "Α1", "100")   # ίδιος ΑΜ, άλλο όνομα: δεκτό
        with self.assertRaises(MessagesError) as caught:
            self.students.add("ΑΛΕΞΙΟΥ", "ΣΤΕΦΑΝΟΣ", "Β1", "100")
        self.assertEqual(str(caught.exception), sm.TEXT_SAME)
        self.assertEqual(list(self.students.duplicate_ams()), ["100"])

    def test_sorted_by_section_then_name_and_counts(self):
        for row in (("Γκίκας", "Δ", "Β1", "3"), ("Αλεξίου", "Σ", "Β1", "1"),
                    ("Ζαφειρίου", "Φ", "Α2", "2")):
            self.students.add(*row)
        self.assertEqual([s.surname for s in self.students.all()],
                         ["Ζαφειρίου", "Αλεξίου", "Γκίκας"])
        self.assertEqual(self.students.counts(), {"Α2": 1, "Β1": 2})

    def test_teacher_sections_include_student_sections(self):
        self.students.add("Αλεξίου", "Σ", "Ε2", "1")
        self.teachers.add("Αθανασίου", "Ελένη", "eathanasiou", "Α1", "12345678")
        self.assertEqual(self.teachers.sections(), ["Α1", "Ε2"])
        self.assertEqual(self.teachers.sections_without_teacher(), ["Ε2"])


class CsvTests(_StoreCase):
    def test_students_csv_like_sch_apps(self):
        data = students_csv(("Β1", [("10", "ΠΑΠΑΣ", "ΝΙΚΟΣ"), ("11", "ΑΛΦΑ", "ΜΑΡΙΑ")]),
                            ("Στ2", [("10", "Παπάς", "Νίκος"), ("11", "ΒΗΤΑ", "ΕΛΕΝΗ")]),
                            year="2025-2026")
        source = si.read_students_csv(self.write("m.csv", data))
        self.assertEqual(source.year, "2025-2026")
        self.assertEqual([(s.surname, s.section) for s in source.students],
                         [("ΠΑΠΑΣ", "Β1"), ("ΑΛΦΑ", "Β1"), ("ΒΗΤΑ", "ΣΤ2")])
        self.assertTrue(any("δύο φορές" in w for w in source.warnings))
        self.assertTrue(any("ΑΜ 11" in w for w in source.warnings))
        kept = [name for name, keep in source.columns if keep]
        dropped = [name for name, keep in source.columns if not keep]
        self.assertEqual(kept, ["Επώνυμο μαθητή", "Όνομα μαθητή", "Τμήμα", "Αριθμός μητρώου"])
        self.assertEqual(dropped, ["Όνομα πατέρα", "Διεύθυνση", "Τηλέφωνο"])

    def test_bad_section_and_missing_am(self):
        data = students_csv(("Ε1-Γαλ", [("10", "Χ", "Υ")]),
                            ("Α1", [("", "ΧΩΡΙΣ", "ΑΜ"), ("5", "ΜΕ", "ΑΜ")]))
        source = si.parse_students_csv(data)
        self.assertEqual([s.surname for s in source.students], ["ΜΕ"])
        self.assertTrue(any("δεν είναι τμήμα" in w for w in source.warnings))
        self.assertTrue(any("δεν έχει αριθμό μητρώου" in w for w in source.warnings))

    def test_not_a_students_csv(self):
        with self.assertRaises(si.ImportProblem) as caught:
            si.parse_students_csv("α;β;γ\r\n1;2;3".encode("utf-8"))
        self.assertEqual(str(caught.exception), si.TEXT_NO_STUDENTS_CSV)
        with self.assertRaises(si.ImportProblem):
            si.read_students_csv(self.folder / "missing.csv")

    def test_teachers_csv_from_myschool(self):
        source = si.read_teachers_csv(self.write("t.csv", TEACHERS_CSV.encode("cp1253")))
        self.assertEqual(source.year, "2026-2027")
        self.assertEqual([(t.surname, t.first_name, t.section) for t in source.teachers],
                         [("ΑΘΑΝΑΣΙΟΥ", "ΕΛΕΝΗ", None), ("ΚΥΡΙΑΚΙΔΗΣ", "ΛΕΥΤΕΡΗΣ", None)])
        self.assertEqual(source.columns, [("Επώνυμο", True), ("Όνομα", True),
                                          ("Όνομα πατέρα", False)])

    def test_teachers_csv_with_section_column(self):
        text = "Επώνυμο,Όνομα,Τμήμα,ΑΦΜ\nΑθανασίου,Ελένη,Α1,1\nΚυριακίδης,Λευτέρης,,2\n"
        source = si.parse_teachers_csv(text.encode("utf-8"))
        self.assertEqual([t.section for t in source.teachers], ["Α1", ""])
        self.assertEqual(source.teachers_with_section, 1)
        with self.assertRaises(si.ImportProblem):
            si.parse_teachers_csv(b"a;b\n1;2\n")


class SchAppsTests(_StoreCase):
    def test_file_made_by_sch_apps_opens_read_only(self):
        before = DATA.read_bytes()
        file = si.open_schapps(DATA, DATA_PASSWORD)
        self.assertEqual(DATA.read_bytes(), before)
        self.assertEqual((file.years, file.default_year), (["2026-2027", "2025-2026"],
                                                           "2026-2027"))
        source = file.source("2026-2027")
        self.assertEqual([(s.surname, s.section, s.am) for s in source.students],
                         [("Αλεξίου", "Α1", "4847"), ("Βλάχου", "Α1", "4884"),
                          ("Σταμάτης", "ΣΤ2", "5402")])
        self.assertTrue(any("Τμήμα Ένταξης" in w for w in source.warnings))
        self.assertEqual([(t.surname, t.first_name, t.section, t.service_type)
                          for t in source.teachers],
                         [("Αθανασίου", "Ελένη", "Α1", "classroom"),
                          ("Ραφαηλίδου", "Μαρίνα", "ΣΤ2", "classroom"),
                          ("Κυριακίδης", "Λευτέρης", "", "specialty")])

    def test_wrong_or_missing_password(self):
        for password, text in (("λάθος", si.TEXT_WRONG_FILE_PASSWORD),
                               ("", si.TEXT_NEEDS_PASSWORD)):
            with self.assertRaises(si.WrongFilePassword) as caught:
                si.open_schapps(DATA, password)
            self.assertEqual(str(caught.exception), text)

    def test_round_trip_and_unencrypted_file(self):
        payload = json.loads(json.dumps(si.open_schapps(DATA, DATA_PASSWORD).payload))
        box = si.encrypt_box(payload, "άλλος", iterations=1000)
        self.assertEqual(si.decrypt_box(box, "άλλος"), payload)
        plain = self.write("plain.data", json.dumps(si.encrypt_box(payload, "")).encode())
        self.assertEqual(si.open_schapps(plain, "").years, ["2026-2027", "2025-2026"])

    def test_not_a_data_file(self):
        for content in (b"not json", b'{"app": "Other"}',
                        json.dumps({"app": "SchoolSharedData", "encryption": "AES-256-GCM",
                                    "kdf": "PBKDF2-SHA-256", "iterations": 5,
                                    "salt": "AA==", "iv": "AA==",
                                    "ciphertext": "AA=="}).encode()):
            with self.assertRaises(si.ImportProblem):
                si.open_schapps(self.write("x.data", content), "x")


class PlanTests(_StoreCase):
    def source(self, *rows, kind=si.SOURCE_MYSCHOOL):
        return si.Source(kind, "", "2026-2027", students=[si.InStudent(*r) for r in rows])

    def test_student_plan_and_apply_only_chosen(self):
        keep = self.students.add("Αλεξίου", "Στέφανος", "Α1", "1")
        move = self.students.add("Ντόκος", "Βασίλης", "Γ1", "2")
        gone = self.students.add("Λιάπη", "Δανάη", "Ε1", "3")
        stay = self.students.add("Χατζής", "Γιάννης", "Α2", "4")
        source = self.source(("ΑΛΕΞΙΟΥ", "ΣΤΕΦΑΝΟΣ", "Α1", "1"), ("Ντόκος", "Βασίλης", "Γ2", "2"),
                             ("Ρήγα", "Νεφέλη", "Β2", "5"))
        plan = si.plan_students(self.students.all(), source.students)
        self.assertEqual([s.surname for s in plan.new], ["Ρήγα"])
        self.assertEqual([(s.id, sec) for s, sec in plan.moved], [(move.id, "Γ2")])
        self.assertEqual({s.id for s in plan.missing}, {gone.id, stay.id})
        self.assertEqual(plan.unchanged, 1)
        # Ο χρήστης ξετσεκάρει τον Χατζή: μένει.
        changed = si.apply_students(self.store, source, plan.new, plan.moved,
                                    [s for s in plan.missing if s.id == gone.id])
        self.assertEqual(changed, 3)
        names = {(s.surname, s.section) for s in self.students.all()}
        self.assertEqual(names, {("Αλεξίου", "Α1"), ("Ντόκος", "Γ2"), ("Ρήγα", "Β2"),
                                 ("Χατζής", "Α2")})
        self.assertEqual(self.students.get(keep.id).surname, "Αλεξίου")   # όπως γράφτηκε
        self.assertEqual(self.students.meta()["source"], si.SOURCE_MYSCHOOL)
        self.assertEqual(self.students.year(), "2026-2027")
        # Ξανά το ίδιο αρχείο: ο Χατζής προτείνεται πάλι για διαγραφή, τίποτε άλλο.
        again = si.plan_students(self.students.all(), source.students)
        self.assertEqual(([s.surname for s in again.missing], again.new, again.moved),
                         (["Χατζής"], [], []))

    def test_teacher_plan_matches_names_and_source_ids(self):
        old = self.teachers.add("Αθανασίου", "Ελένη", "eathanasiou", "Β1", "12345678")
        other = self.teachers.add("Νικολάου", "Δήμητρα", "dnikolaou", "", "12345678")
        source = si.open_schapps(DATA, DATA_PASSWORD).source("2026-2027")
        records = self.store.load()["teachers"]
        plan = si.plan_teachers(self.teachers.all(), records, source.teachers)
        self.assertEqual([t.surname for t in plan.new], ["Ραφαηλίδου", "Κυριακίδης"])
        self.assertEqual([(t.id, i.section) for t, i in plan.changed], [(old.id, "Α1")])
        self.assertEqual([t.id for t in plan.missing], [other.id])
        usernames = si.plan_usernames(self.teachers.usernames(), plan.new)
        self.assertEqual(usernames, ["mrafailidou", "lkyriakidis"])
        accounts = si.apply_teachers(self.store, plan, plan.new[1:], plan.changed,
                                     usernames=usernames, iterations=1000)
        self.assertEqual([(a.username, len(a.code)) for a in accounts], [("lkyriakidis", 8)])
        teacher = self.teachers.authenticate("lkyriakidis", accounts[0].code)
        self.assertTrue(teacher is not None and teacher.must_change)
        self.assertEqual(self.teachers.get(old.id).section, "Α1")
        record = next(r for r in self.store.load()["teachers"] if r["id"] == old.id)
        self.assertEqual((record["schapps_id"], record["service_type"]), ("st-1", "classroom"))
        # Επόμενη εισαγωγή: ταιριάζει με το id του sch-apps ακόμη κι αν άλλαξε το όνομα.
        self.teachers.update(old.id, "Αθανασίου-Παππά", "Ελένη", "eathanasiou", "Α1")
        records = self.store.load()["teachers"]
        plan = si.plan_teachers(self.teachers.all(), records, source.teachers)
        self.assertEqual([t.surname for t in plan.new], ["Ραφαηλίδου"])
        self.assertEqual(plan.unchanged, 2)

    def test_csv_teachers_keep_sections_and_match_uppercase(self):
        self.teachers.add("Αθανασίου", "Ελένη", "eathanasiou", "Α1", "12345678")
        source = si.parse_teachers_csv(TEACHERS_CSV.encode("cp1253"))
        plan = si.plan_teachers(self.teachers.all(), self.store.load()["teachers"],
                                source.teachers)
        self.assertEqual(([t.surname for t in plan.new], plan.changed, plan.unchanged),
                         (["ΚΥΡΙΑΚΙΔΗΣ"], [], 1))

    def test_new_teacher_takes_section_from_holder(self):
        holder = self.teachers.add("Παππά", "Ιουλία", "ipappa", "ΣΤ2", "12345678")
        source = si.open_schapps(DATA, DATA_PASSWORD).source("2026-2027")
        plan = si.plan_teachers(self.teachers.all(), self.store.load()["teachers"],
                                source.teachers)
        si.apply_teachers(self.store, plan, plan.new, [], iterations=1000)
        self.assertEqual(self.teachers.get(holder.id).section, "")
        self.assertEqual(self.teachers.section_holder("ΣΤ2").surname, "Ραφαηλίδου")

    def test_accounts_text_for_copy(self):
        text = si.accounts_text([si.NewAccount("Ραφαηλίδου Μαρίνα", "mrafailidou",
                                               "48207319")])
        self.assertEqual(text.splitlines()[1], "Ραφαηλίδου Μαρίνα\tmrafailidou\t48207319")


@unittest.skipIf(QT_ERROR is not None, f"PySide6: {QT_ERROR}")
class PanelTests(_StoreCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_application()

    def setUp(self):
        super().setUp()
        self.answers: list = []
        self.dialogs: list = []
        self.printed: list = []
        self.importer = qi.ImportFlow(self.store, self.hook, iterations=1000,
                                      printer=lambda w, html: self.printed.append(html) or True)
        self.panel = qs.StudentsPanel(self.store, self.hook, self.importer)
        self.addCleanup(self.panel.deleteLater)
        self.panel.resize(1100, 700)
        self.panel.refresh()

    def hook(self, dialog) -> int:
        self.dialogs.append(dialog)
        answer = self.answers.pop(0) if self.answers else None
        if answer is not None:
            answer(dialog)
        if dialog.result() != QDialog.DialogCode.Accepted:
            dialog.reject()
        return dialog.result()

    @staticmethod
    def fill(surname, first, section, am=""):
        def run(dialog):
            dialog.surname.setText(surname)
            dialog.first_name.setText(first)
            dialog.section.setText(section)
            dialog.am.setText(am)
            dialog.ok.click()
        return run

    def test_empty_state_then_manual_student(self):
        self.assertFalse(self.panel.empty.isHidden())
        self.assertTrue(self.panel.main.isHidden())
        self.answers.append(self.fill("Αντωνίου", "Ειρήνη", "α1", "5622"))
        self.assertTrue(self.panel.new())
        self.assertFalse(self.panel.main.isHidden())
        self.assertEqual(self.panel.title.text(), "Α1 · 1 μαθητής")
        self.assertEqual(self.panel.row("Αντωνίου").am.text(), "5622")
        self.assertEqual(self.panel.section_row("Α1").teacher.text(), qs.NO_TEACHER)

    def test_sections_show_teacher_and_counts_and_select(self):
        self.teachers.add("Αθανασίου", "Ελένη", "eathanasiou", "Α1", "12345678")
        for row in (("Αλεξίου", "Σ", "Α1", "1"), ("Βλάχου", "Ι", "Α1", "2"),
                    ("Ρήγα", "Ν", "Β2", "3")):
            self.students.add(*row)
        self.panel.refresh()
        self.assertEqual([r.section for r in self.panel.section_rows], ["Α1", "Β2"])
        self.assertEqual(self.panel.section_row("Α1").teacher.text(), "Αθανασίου Ε.")
        self.assertEqual(self.panel.section_row("Α1").count.text(), "2")
        self.assertEqual(self.panel.section_row("Β2").teacher.text(), qs.NO_TEACHER)
        self.assertEqual(self.panel.section_row("Α1").property("selected"), "true")
        self.panel.select("Β2")
        self.assertEqual([r.student.surname for r in self.panel.rows], ["Ρήγα"])
        self.assertEqual(self.panel.title.text(), "Β2 · 1 μαθητής")

    def test_search_whole_school_with_section_column(self):
        for row in (("Αλεξίου", "Στέφανος", "Α1", "4847"), ("Ρήγα", "Νεφέλη", "Β2", "5328"),
                    ("Ρήγας", "Άγγελος", "Γ1", "5330")):
            self.students.add(*row)
        self.panel.refresh()
        self.panel.search.setText("ρηγα")
        self.assertEqual([r.student.surname for r in self.panel.rows], ["Ρήγα", "Ρήγας"])
        self.assertEqual(self.panel.title.text(), "Αναζήτηση · 2 μαθητές")
        self.assertFalse(self.panel.section_head.isHidden())
        self.panel.search.setText("4847")
        self.assertEqual([r.student.surname for r in self.panel.rows], ["Αλεξίου"])
        self.panel.search.setText("κανείς")
        self.assertFalse(self.panel.no_match.isHidden())
        self.panel.select("Γ1")
        self.assertEqual(self.panel.search.text(), "")
        self.assertEqual([r.student.surname for r in self.panel.rows], ["Ρήγας"])

    def test_edit_and_delete_from_row_menu(self):
        student = self.students.add("Δούκας", "Γιάννης", "Α1", "4958")
        self.panel.refresh()
        self.answers.append(self.fill("Δούκας", "Γιάννης", "Β1", "4958"))
        self.panel.row("Δούκας").actions["edit"].trigger()
        self.assertEqual(self.students.get(student.id).section, "Β1")
        self.assertEqual(self.panel.selected, "Β1")
        self.answers.append(None)
        self.panel.row("Δούκας").actions["delete"].trigger()
        self.assertEqual(len(self.students.all()), 1)
        self.assertIn("Δούκας Γιάννης", self.dialogs[-1].findChildren(qs.QLabel)[0].text())
        self.answers.append(lambda d: d.ok.click())
        self.panel.row("Δούκας").actions["delete"].trigger()
        self.assertEqual(self.students.all(), [])
        self.assertFalse(self.panel.empty.isHidden())

    def test_dialog_errors_stay_open(self):
        self.students.add("Αλεξίου", "Στέφανος", "Α1", "1")
        texts = {}

        def run(dialog):
            self.fill("ΑΛΕΞΙΟΥ", "στεφανος", "Β1", "1")(dialog)
            texts["error"] = dialog.error.text()
        self.answers.append(run)
        self.assertFalse(self.panel.new())
        self.assertEqual(texts["error"], sm.TEXT_SAME)

    def test_csv_import_flow_with_group_toggle(self):
        old = self.students.add("Χατζής", "Γιάννης", "Α2", "9")
        self.students.add("Λιάπη", "Δανάη", "Ε1", "8")
        self.students.add("Ντόκος", "Βασίλης", "Γ1", "2")
        path = self.write("m.csv", students_csv(
            ("Α1", [("1", "ΑΛΕΞΙΟΥ", "ΣΤΕΦΑΝΟΣ"), ("5", "ΡΗΓΑ", "ΝΕΦΕΛΗ")]),
            ("Γ2", [("2", "ΝΤΟΚΟΣ", "ΒΑΣΙΛΗΣ")])))
        seen = {}

        def csv_dialog(dialog):
            self.assertIsInstance(dialog, qi.CsvDialog)
            dialog.path.setText(str(path))
            dialog.chosen()
            seen["summary"] = dialog.summary.text()
            seen["pills"] = [(p.text(), p.objectName()) for p in dialog.findChildren(qs.QLabel)
                             if p.objectName() in ("columnKept", "columnDropped")]
            dialog.ok.click()

        def preview(dialog):
            self.assertIsInstance(dialog, qi.StudentPreviewDialog)
            seen["before"] = dialog.ok.text()
            group = dialog.groups["missing"]
            group.check.click()                       # ένα κλικ: κανένας δεν διαγράφεται
            seen["after"] = dialog.ok.text()
            seen["state"] = group.check.checkState()
            group.items[0][0].setChecked(True)
            seen["partial"] = group.check.checkState()
            group.check.click()                       # μερικώς → όλοι
            seen["all"] = group.check.checkState()
            group.check.click()
            dialog.ok.click()
        self.answers += [csv_dialog, preview]
        self.assertTrue(self.panel.run_import(si.SOURCE_MYSCHOOL))
        self.assertEqual(seen["summary"], "3 μαθητές σε 2 τμήματα · 2026-2027")
        self.assertIn(("Αριθμός μητρώου", "columnKept"), seen["pills"])
        self.assertIn(("Τηλέφωνο", "columnDropped"), seen["pills"])
        self.assertEqual((seen["before"], seen["after"]), ("Εισαγωγή (5)", "Εισαγωγή (3)"))
        from PySide6.QtCore import Qt
        self.assertEqual((seen["state"], seen["partial"], seen["all"]),
                         (Qt.CheckState.Unchecked, Qt.CheckState.PartiallyChecked,
                          Qt.CheckState.Checked))
        names = {(s.surname, s.section) for s in self.students.all()}
        self.assertEqual(names, {("ΑΛΕΞΙΟΥ", "Α1"), ("ΡΗΓΑ", "Α1"), ("Ντόκος", "Γ2"),
                                 ("Χατζής", "Α2"), ("Λιάπη", "Ε1")})
        self.assertEqual(self.students.get(old.id).section, "Α2")
        self.assertIn("τελευταία εισαγωγή από myschool", self.panel.subtitle.text())

    def test_schapps_import_wrong_password_then_year(self):
        seen = {}

        def data_dialog(dialog):
            self.assertIsInstance(dialog, qi.SchAppsDialog)
            dialog.path.setText(str(DATA))
            dialog.password.setText("λάθος")
            dialog.ok.click()
            seen["wrong"] = dialog.error.text()
            dialog.password.setText(DATA_PASSWORD)
            dialog.year.setText("2019-2020")
            dialog.ok.click()
            seen["year"] = dialog.error.text()
            seen["default"] = dialog.year.text()
            seen["password_cleared"] = dialog.password.text() == ""
            # Χωρίς να ξαναγραφτεί ο κωδικός: ξαναχρησιμοποιείται το ανοιγμένο αρχείο.
            opened = dialog.file
            with mock.patch.object(si, "open_schapps", wraps=si.open_schapps) as spy:
                dialog.ok.click()
            seen["reused"] = (spy.call_count == 0, dialog.file is opened)

        def preview(dialog):
            seen["title"] = dialog.windowTitle()
            seen["warnings"] = dialog.warnings.text() if dialog.warnings else ""
            dialog.ok.click()
        self.answers += [data_dialog, preview]
        self.assertTrue(self.panel.run_import(si.SOURCE_SCHAPPS))
        self.assertEqual(seen["wrong"], si.TEXT_WRONG_FILE_PASSWORD)
        self.assertIn("δεν έχει το σχολικό έτος 2019-2020", seen["year"])
        self.assertEqual(seen["default"], "2026-2027")
        self.assertTrue(seen["password_cleared"])
        self.assertEqual(seen["reused"], (True, True))
        self.assertEqual(seen["title"], "Εισαγωγή μαθητών · 2026-2027")
        self.assertIn("Τμήμα Ένταξης", seen["warnings"])
        self.assertEqual(len(self.students.all()), 3)
        self.assertEqual(si.schapps_path(self.store), str(DATA))
        self.assertEqual(self.panel.year.text(), "2026-2027")
        # Η επόμενη εισαγωγή θυμάται τη διαδρομή.
        self.answers.append(lambda d: seen.update(path=d.path.text()))
        self.assertFalse(self.panel.run_import(si.SOURCE_SCHAPPS))
        self.assertEqual(seen["path"], str(DATA))

    def test_teachers_import_shows_codes_once(self):
        from director import qt_teachers as qt
        panel = qt.TeachersPanel(self.teachers, self.hook, importer=self.importer)
        self.addCleanup(panel.deleteLater)
        self.students.add("Φωτίου", "Ζωή", "Ε2", "1")
        panel.refresh()
        self.assertTrue(panel.empty_import and panel.warning.isHidden())
        seen = {}

        def data_dialog(dialog):
            dialog.path.setText(str(DATA))
            dialog.password.setText(DATA_PASSWORD)
            dialog.ok.click()

        def preview(dialog):
            self.assertIsInstance(dialog, qi.TeacherPreviewDialog)
            seen["count"] = dialog.ok.text()
            dialog.ok.click()

        def accounts(dialog):
            self.assertIsInstance(dialog, qi.AccountsDialog)
            seen["rows"] = [(a.username, len(a.code)) for a in dialog.accounts]
            dialog.copy.click()
            seen["clip"] = QGuiApplication.clipboard().text()
            dialog.print_button.click()
            dialog.ok.click()
            seen["cleared"] = dialog.accounts == [] and dialog.code_labels[0].text() == ""
        self.answers += [data_dialog, preview, accounts]
        self.assertTrue(panel.run_import(si.SOURCE_SCHAPPS))
        self.assertEqual(seen["count"], "Εισαγωγή (3)")
        self.assertEqual(seen["rows"], [("eathanasiou", 8), ("mrafailidou", 8),
                                        ("lkyriakidis", 8)])
        self.assertIn("mrafailidou", seen["clip"])
        self.assertIn("mrafailidou", self.printed[0])
        self.assertTrue(seen["cleared"])
        self.assertEqual(panel.title.text(), "Εκπαιδευτικοί (3)")
        self.assertEqual(panel.warning_text.text(), "Τμήμα χωρίς εκπαιδευτικό: Ε2")
        self.assertFalse(panel.warning.isHidden())
        self.assertEqual(self.teachers.section_holder("ΣΤ2").username, "mrafailidou")

    def test_lock_blocks_import_and_closes_dialogs(self):
        page = qm.MessagesPage(self.store, dialog_hook=lambda d: None,
                               import_options={"iterations": 1000})
        self.addCleanup(page.deleteLater)
        page.password.setText(PASSWORD)
        self.assertTrue(page.try_unlock())
        self.assertEqual(page.current_tab, qm.TAB_CHATS)
        self.assertEqual(list(page.tab_buttons), [qm.TAB_CHATS, qm.TAB_STUDENTS, qm.TAB_TEACHERS,
                                                  qm.TAB_SETTINGS])
        page.lock()
        self.assertFalse(page.students_panel.run_import(si.SOURCE_MYSCHOOL))
        self.assertFalse(page.teachers_panel.run_import(si.SOURCE_SCHAPPS))
        self.assertFalse(page.students_panel.new())


if __name__ == "__main__":
    unittest.main()
