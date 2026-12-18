"""Μηνύματα → Εκπαιδευτικοί: λογαριασμοί (director/teachers.py) και καρτέλα (qt_teachers)."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from shared.ui.offscreen import use_offscreen
use_offscreen()

from director import teachers as tm  # noqa: E402
from director.messages_store import MessagesError, MessagesStore  # noqa: E402
from director.teachers import Teachers  # noqa: E402

QT_ERROR = None
try:
    from PySide6.QtWidgets import QDialog
    from director.qt_gui import create_application
    from director import qt_teachers as qt
except ImportError as exc:  # pragma: no cover
    QT_ERROR = exc

PASSWORD = "school-2026"
CODE = "12345678"


def _fast():
    """Λιγότερες επαναλήψεις PBKDF2 στους κωδικούς εκπαιδευτικών (μόνο στα tests)."""
    return mock.patch.object(tm, "HASH_ITERATIONS", 1000)


class RulesTests(unittest.TestCase):
    def test_random_code_is_eight_digits(self):
        codes = {tm.random_code() for _ in range(200)}
        self.assertGreater(len(codes), 190)
        for code in codes:
            self.assertEqual(len(code), 8)
            self.assertTrue(code.isdigit())
            self.assertIsNone(tm.code_problem(code))
        for bad in ("1234567", "123456789", "1234567a", "１２３４５６７８"):
            self.assertEqual(tm.code_problem(bad), tm.TEXT_CODE, bad)

    def test_teacher_password_needs_six_and_a_letter(self):
        self.assertEqual(tm.teacher_password_problem("ab123"), tm.TEXT_PW_SHORT)
        self.assertEqual(tm.teacher_password_problem("123456"), tm.TEXT_PW_LETTER)
        self.assertEqual(tm.teacher_password_problem("12345!"), tm.TEXT_PW_LETTER)
        self.assertIsNone(tm.teacher_password_problem("12345a"))
        self.assertIsNone(tm.teacher_password_problem("σχολείο"))

    def test_username_is_first_letter_plus_surname(self):
        cases = [("Ελένη", "Αθανασίου", "eathanasiou"),
                 ("Σοφία", "Ευαγγέλου", "sevangelou"),
                 ("Αντώνης", "Μαυρίδης", "amavridis"),
                 ("Κώστας", "Ζαχαρίου", "kzachariou"),
                 ("Ιουλία", "Παππά", "ipappa"),
                 ("Χρήστος", "Μπαλτάς", "cbaltas"),
                 ("Ευτυχία", "Ψαρρά", "epsarra"),
                 ("Maria", "Smith", "msmith")]
        for first, surname, expected in cases:
            self.assertEqual(tm.suggest_username(first, surname), expected)

    def test_username_gets_number_when_taken(self):
        taken = {"eathanasiou", "eathanasiou2"}
        self.assertEqual(tm.suggest_username("Ελένη", "Αθανασίου", taken), "eathanasiou3")

    def test_section_normalized(self):
        self.assertEqual(tm.normalize_section(" α1 "), "Α1")
        self.assertEqual(tm.normalize_section("A1"), "Α1")      # λατινικό A → ελληνικό
        self.assertEqual(tm.normalize_section("στ2"), "ΣΤ2")
        self.assertEqual(tm.normalize_section("Ά 1"), "Α1")
        self.assertIsNone(tm.section_problem("ΣΤ2"))
        self.assertEqual(tm.section_problem("Α-1"), tm.TEXT_SECTION)

    def test_password_hash_verifies(self):
        record = tm.hash_password("12345a", iterations=1000)
        self.assertNotIn("12345a", str(record))
        self.assertTrue(tm.verify_password("12345a", record))
        self.assertFalse(tm.verify_password("12345b", record))
        self.assertFalse(tm.verify_password("12345a", {"kdf": "md5"}))
        self.assertFalse(tm.verify_password("12345a", None))

    def test_last_login_text(self):
        now = datetime(2026, 12, 18, 12, 0)
        self.assertEqual(tm.last_login_text(None, now), "—")
        self.assertEqual(tm.last_login_text(
            {"at": "2026-12-18T08:12:00", "room": "Α1", "pc": "Board1"}, now),
            "σήμερα 08:12 · Α1 · Board1")
        self.assertEqual(tm.last_login_text({"at": "2026-12-17T12:41:00", "room": "Β1"}, now),
                         "χθες 12:41 · Β1")
        self.assertEqual(tm.last_login_text({"at": "2026-12-15T13:00:00"}, now), "Τρίτη 15/12")
        self.assertEqual(tm.last_login_text({"at": "χάλια"}, now), "—")


class TeachersTests(unittest.TestCase):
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

    def add(self, surname="Αθανασίου", first="Ελένη", username="eathanasiou", section="Α1",
            code=CODE):
        return self.teachers.add(surname, first, username, section, code)

    def test_add_stores_hash_inside_encrypted_file(self):
        teacher = self.add()
        self.assertEqual((teacher.section, teacher.active, teacher.must_change),
                         ("Α1", True, True))
        raw = self.store.path.read_bytes()
        for secret in (b"eathanasiou", CODE.encode(), "Αθανασίου".encode()):
            self.assertNotIn(secret, raw)
        record = self.store.load()["teachers"][0]
        self.assertNotIn(CODE, str(record))
        self.assertTrue(tm.verify_password(CODE, record["password"]))
        # Μετά από επανεκκίνηση (νέο store με το κλειδί του υπολογιστή) υπάρχει ακόμη.
        again = MessagesStore(self.folder)
        self.assertTrue(again.auto_unlock())
        self.assertEqual([t.username for t in Teachers(again).all()], ["eathanasiou"])

    def test_validation(self):
        with self.assertRaisesRegex(MessagesError, "επώνυμο"):
            self.add(surname=" ")
        with self.assertRaisesRegex(MessagesError, "όνομα\\."):
            self.add(first="")
        with self.assertRaises(MessagesError):
            self.add(username="Ελένη")
        with self.assertRaises(MessagesError):
            self.add(code="1234")
        self.add()
        with self.assertRaisesRegex(MessagesError, "υπάρχει ήδη"):
            self.add(surname="Άλλη", username="EAthanasiou", section="")
        self.assertEqual(len(self.teachers.all()), 1)

    def test_one_teacher_per_section(self):
        first = self.add()
        self.assertEqual(self.teachers.section_holder("α1").id, first.id)
        second = self.add("Βασιλείου", "Γιώργος", "gvasileiou", "a1")
        by_name = {t.username: t for t in self.teachers.all()}
        self.assertEqual(by_name["gvasileiou"].section, "Α1")
        self.assertEqual(by_name["eathanasiou"].section, "")
        # Επεξεργασία: το τμήμα επιστρέφει στον πρώτο, ο δεύτερος μένει χωρίς.
        self.teachers.update(first.id, "Αθανασίου", "Ελένη", "eathanasiou", "Α1")
        by_name = {t.username: t for t in self.teachers.all()}
        self.assertEqual((by_name["eathanasiou"].section, by_name["gvasileiou"].section),
                         ("Α1", ""))
        self.assertIsNone(self.teachers.section_holder("Α1", first.id))
        self.assertEqual(self.teachers.sections(), ["Α1"])
        del second

    def test_update_keeps_username_unique(self):
        first = self.add()
        self.add("Βασιλείου", "Γιώργος", "gvasileiou", "Α2")
        with self.assertRaisesRegex(MessagesError, "υπάρχει ήδη"):
            self.teachers.update(first.id, "Αθανασίου", "Ελένη", "gvasileiou", "Α1")
        updated = self.teachers.update(first.id, "Αθανασίου-Νίκου", "Ελένη", "eathanasiou", "")
        self.assertEqual((updated.surname, updated.section), ("Αθανασίου-Νίκου", ""))

    def test_new_code_forces_change(self):
        teacher = self.add()
        self.teachers.set_own_password(teacher.id, "dikos-1")
        self.assertFalse(self.teachers.get(teacher.id).must_change)
        self.assertIsNotNone(self.teachers.authenticate("eathanasiou", "dikos-1"))
        self.teachers.set_code(teacher.id, "87654321")
        self.assertTrue(self.teachers.get(teacher.id).must_change)
        self.assertIsNone(self.teachers.authenticate("eathanasiou", "dikos-1"))
        self.assertIsNotNone(self.teachers.authenticate("EAthanasiou", "87654321"))
        with self.assertRaises(MessagesError):
            self.teachers.set_own_password(teacher.id, "123456")

    def test_disable_drops_section_and_blocks_login(self):
        teacher = self.add()
        self.teachers.set_active(teacher.id, False)
        disabled = self.teachers.get(teacher.id)
        self.assertEqual((disabled.active, disabled.section), (False, ""))
        self.assertIsNone(self.teachers.authenticate("eathanasiou", CODE))
        self.teachers.set_active(teacher.id, True)
        enabled = self.teachers.get(teacher.id)
        self.assertEqual((enabled.active, enabled.section), (True, ""))
        self.assertIsNotNone(self.teachers.authenticate("eathanasiou", CODE))

    def test_order_active_first_then_alphabetical(self):
        a = self.add("Ζαχαρίου", "Κώστας", "kzachariou", "")
        self.add("Άλφα", "Ζωή", "zalfa", "")
        self.add("αλφα", "Άννα", "aalfa", "")
        self.teachers.set_active(a.id, False)
        self.add("Ωμέγα", "Νίκος", "nomega", "")
        self.assertEqual([t.username for t in self.teachers.all()],
                         ["aalfa", "zalfa", "nomega", "kzachariou"])

    def test_delete_and_record_login(self):
        teacher = self.add()
        self.teachers.record_login(teacher.id, "Α1", "Board1", datetime(2026, 12, 18, 8, 12))
        self.assertEqual(self.teachers.get(teacher.id).last_login["pc"], "Board1")
        self.teachers.delete(teacher.id)
        self.assertEqual(self.teachers.all(), [])
        with self.assertRaises(MessagesError):
            self.teachers.delete(teacher.id)

    def test_locked_store_refuses(self):
        self.store.forget()
        with self.assertRaises(MessagesError):
            Teachers(self.store).all()


@unittest.skipIf(QT_ERROR is not None, f"PySide6: {QT_ERROR}")
class PanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_application()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = MessagesStore(Path(tmp.name))
        self.store.create(PASSWORD)
        patch = _fast()
        patch.start()
        self.addCleanup(patch.stop)
        self.teachers = Teachers(self.store)
        self.answers: list = []
        self.dialogs: list = []
        self.panel = qt.TeachersPanel(self.teachers, self.hook,
                                      now=lambda: datetime(2026, 12, 18, 12, 0))
        self.addCleanup(self.panel.deleteLater)
        self.panel.refresh()

    def hook(self, dialog) -> int:
        """Συμπληρώνει τον διάλογο με την επόμενη απάντηση (callable) ή τον ακυρώνει."""
        self.dialogs.append(dialog)
        answer = self.answers.pop(0) if self.answers else None
        if answer is not None:
            answer(dialog)
        if dialog.result() != QDialog.DialogCode.Accepted:
            dialog.reject()
        return dialog.result()

    @staticmethod
    def fill(surname, first, section="", username=None):
        def run(dialog):
            dialog.surname.setText(surname)
            dialog._suggest()
            dialog.first_name.setText(first)
            dialog._suggest()
            if username is not None:
                dialog.username.setText(username)
            dialog.section.setText(section)
            dialog.ok.click()
        return run

    def test_empty_state_then_new_teacher(self):
        self.assertFalse(self.panel.empty.isHidden())
        self.assertTrue(self.panel.head_row.isHidden())
        self.answers.append(self.fill("Αθανασίου", "Ελένη", "α1"))
        self.assertTrue(self.panel.new())
        dialog = self.dialogs[-1]
        self.assertEqual(dialog.username.text(), "eathanasiou")
        self.assertEqual(len(dialog.code.text()), 8)
        row = self.panel.row("eathanasiou")
        self.assertEqual(row.section.text(), "Α1")
        self.assertEqual(row.login.full_text, "—")
        self.assertTrue(self.panel.empty.isHidden())
        self.assertEqual(self.panel.title.text(), "Εκπαιδευτικοί (1)")
        code = dialog.code.text()
        self.assertIsNotNone(self.teachers.authenticate("eathanasiou", code))

    def test_manual_username_is_kept(self):
        self.answers.append(self.fill("Αθανασίου", "Ελένη", username="elena"))
        self.panel.new()
        self.panel.row("elena")

    def test_random_button_and_bad_code(self):
        def bad(dialog):
            dialog.surname.setText("Αθανασίου")
            dialog.first_name.setText("Ελένη")
            dialog._suggest()
            dialog.code.setText("1234")
            dialog.ok.click()
            self.assertEqual(dialog.error.text(), tm.TEXT_CODE)
            button = next(b for b in dialog.findChildren(type(dialog.ok))
                          if b.text() == qt.RANDOM_TEXT)
            button.click()
            self.assertIsNone(tm.code_problem(dialog.code.text()))
            dialog.ok.click()
        self.answers.append(bad)
        self.assertTrue(self.panel.new())

    def test_section_taken_asks_confirmation(self):
        self.teachers.add("Αθανασίου", "Ελένη", "eathanasiou", "Α1", CODE)
        self.panel.refresh()
        # Πρώτα «Άκυρο» στην επιβεβαίωση: τίποτα δεν αλλάζει, ο διάλογος μένει ανοιχτός.
        self.answers += [self.fill("Βασιλείου", "Γιώργος", "Α1"), None]
        self.assertFalse(self.panel.new())
        self.assertIsInstance(self.dialogs[1], qt.SectionTakenDialog)
        self.assertEqual(len(self.teachers.all()), 1)
        # Μετά «Αλλαγή τμήματος».
        self.answers += [self.fill("Βασιλείου", "Γιώργος", "Α1"),
                         lambda dialog: dialog.ok.click()]
        self.assertTrue(self.panel.new())
        self.assertEqual(self.panel.row("gvasileiou").section.text(), "Α1")
        self.assertEqual(self.panel.row("eathanasiou").section.text(), qt.NO_SECTION)

    def test_menu_actions(self):
        teacher = self.teachers.add("Αθανασίου", "Ελένη", "eathanasiou", "Α1", CODE)
        self.panel.refresh()
        row = self.panel.row("eathanasiou")
        texts = [a.text() for a in row.menu_button.menu().actions() if not a.isSeparator()]
        self.assertEqual(texts, ["Επεξεργασία…", "Νέος κωδικός…", "Απενεργοποίηση",
                                 "Διαγραφή…"])
        # Επεξεργασία: αλλαγή ονόματος χρήστη.
        def edit(dialog):
            self.assertEqual(dialog.username.text(), "eathanasiou")
            self.assertIsNone(dialog.code)
            dialog.username.setText("elena")
            dialog.ok.click()
        self.answers.append(edit)
        row.actions["edit"].trigger()
        row = self.panel.row("elena")
        # Νέος κωδικός.
        holder = {}
        def code(dialog):
            holder["code"] = dialog.code.text()
            dialog.ok.click()
        self.answers.append(code)
        row.actions["code"].trigger()
        self.assertIsNotNone(self.teachers.authenticate("elena", holder["code"]))
        self.assertTrue(self.teachers.get(teacher.id).must_change)
        # Απενεργοποίηση: γκρι με ετικέτα, χωρίς τμήμα, «Ενεργοποίηση» στο μενού.
        row.actions["active"].trigger()
        row = self.panel.row("elena")
        self.assertEqual(row.property("off"), "true")
        self.assertIsNotNone(row.tag)
        self.assertEqual(row.section.text(), qt.NO_SECTION)
        self.assertEqual(row.actions["active"].text(), "Ενεργοποίηση")
        # Διαγραφή: «Άκυρο» κρατά, «Διαγραφή» σβήνει.
        self.answers.append(None)
        row.actions["delete"].trigger()
        self.assertEqual(len(self.teachers.all()), 1)
        self.answers.append(lambda dialog: dialog.ok.click())
        self.panel.row("elena").actions["delete"].trigger()
        self.assertEqual(self.teachers.all(), [])
        self.assertFalse(self.panel.empty.isHidden())


if __name__ == "__main__":
    unittest.main()
