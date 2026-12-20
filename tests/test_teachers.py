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
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialog, QLineEdit
    from director.qt_gui import create_application
    from director import qt_messages as qm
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
        for bad in ("1234567", "123456789", "１２３４５６７８", "12345", "abc12", "123456!"):
            self.assertEqual(tm.code_problem(bad), tm.TEXT_CODE, bad)
        # Αυτός που γράφει ο διευθυντής μπορεί να έχει και γράμματα.
        for good in ("1234567a", "abc123", "Σχολείο1", "kalimera"):
            self.assertIsNone(tm.code_problem(good), good)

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

    def test_empty_buttons_restore_padding_after_resize(self):
        panel = self.panel
        panel.resize(900, 500)
        panel.show()
        width = panel.empty.minimumSizeHint().width()
        normal = panel.empty_button.sizeHint().width()
        panel.resize(width - 10, 500)
        self.app.processEvents()
        self.assertLess(panel.empty_button.sizeHint().width(), normal)
        panel.resize(width + 10, 500)
        self.app.processEvents()
        self.assertEqual(panel.empty_button.sizeHint().width(), normal)

    def test_empty_state_then_new_teacher(self):
        self.assertTrue(self.panel.card.isHidden())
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
        self.assertFalse(self.panel.card.isHidden())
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

    def test_toggle_active_save_error_is_shown(self):
        self.teachers.add("Αθανασίου", "Ελένη", "eathanasiou", "Α1", CODE)
        self.panel.refresh()
        with mock.patch.object(self.store, "save", side_effect=OSError("δίσκος γεμάτος")):
            self.assertFalse(self.panel.toggle_active(self.panel.row("eathanasiou").teacher.id))
        dialog = self.dialogs[-1]
        self.assertIsInstance(dialog, qt.ErrorDialog)
        self.assertIn("δίσκος γεμάτος", dialog.message.text())
        self.assertEqual(self.panel.row("eathanasiou").property("off"), "false")
        self.assertTrue(self.teachers.all()[0].active)


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@unittest.skipIf(QT_ERROR is not None, f"PySide6: {QT_ERROR}")
class LockClosesDialogsTests(unittest.TestCase):
    """Το αυτόματο κλείδωμα (4 λεπτά) ακυρώνει τους ανοιχτούς διαλόγους, και τους ένθετους,
    και αδειάζει τα πεδία τους. Οι διάλογοι τρέχουν με πραγματικό exec()."""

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
        self.clock = _Clock()
        self.page = qm.MessagesPage(self.store, clock=self.clock)
        self.addCleanup(self.page.deleteLater)
        self.page.resize(1100, 800)
        self.page.show()
        self.page.password.setText(PASSWORD)
        self.assertTrue(self.page.try_unlock())
        self.panel = self.page.teachers_panel
        self.teachers = self.page.teachers
        self.steps: list = []
        self.seen: list = []

    def later(self, *actions) -> None:
        """Εκτελεί τις ενέργειες μία-μία, η καθεμιά μέσα στο exec() του τρέχοντος διαλόγου."""
        self.steps = list(actions)

        def tick():
            modal = QApplication.activeModalWidget()
            if not self.steps:
                return
            if modal is None or modal in self.seen:
                QTimer.singleShot(10, tick)
                return
            self.seen.append(modal)
            action = self.steps.pop(0)
            if self.steps:      # πριν από την ενέργεια: μπορεί να ανοίξει ένθετο exec()
                QTimer.singleShot(10, tick)
            action(modal)
        QTimer.singleShot(10, tick)

    def idle_lock(self, _modal=None) -> None:
        self.clock.now += qm.LOCK_SECONDS + 1
        self.page.poll()

    def test_lock_cancels_new_code_dialog_and_clears_code(self):
        teacher = self.teachers.add("Αθανασίου", "Ελένη", "eathanasiou", "Α1", CODE)
        self.panel.refresh()
        holder = {}

        def look(dialog):
            holder["code"] = dialog.code.text()
            self.idle_lock()
        self.later(look)
        self.assertFalse(self.panel.new_code(teacher.id))
        dialog = self.panel.last_dialog
        self.assertTrue(self.page.locked)
        self.assertFalse(dialog.isVisible())
        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
        self.assertEqual(len(holder["code"]), 8)
        self.assertEqual(dialog.code.text(), "")
        # Ο κωδικός δεν άλλαξε.
        self.assertIsNotNone(self.teachers.authenticate("eathanasiou", CODE))

    def test_lock_cancels_nested_section_confirmation(self):
        self.teachers.add("Αθανασίου", "Ελένη", "eathanasiou", "Α1", CODE)
        other = self.teachers.add("Βασιλείου", "Γιώργος", "gvasileiou", "", CODE)
        self.panel.refresh()

        def fill(dialog):
            dialog.section.setText("Α1")
            dialog.ok.click()       # ανοίγει την ένθετη επιβεβαίωση (δικό της exec)
        self.later(fill, self.idle_lock)
        self.assertFalse(self.panel.edit(other.id))
        self.assertTrue(self.page.locked)
        outer = self.panel.last_dialog
        inner = outer.last_confirm
        self.assertIsInstance(inner, qt.SectionTakenDialog)
        for dialog in (outer, inner):
            self.assertFalse(dialog.isVisible())
            self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
        self.assertTrue(all(edit.text() == "" for edit in outer.findChildren(QLineEdit)))
        by_name = {t.username: t.section for t in self.teachers.all()}
        self.assertEqual(by_name, {"eathanasiou": "Α1", "gvasileiou": ""})

    def test_lock_cancels_new_and_delete_dialogs(self):
        teacher = self.teachers.add("Αθανασίου", "Ελένη", "eathanasiou", "Α1", CODE)
        self.panel.refresh()
        self.later(self.idle_lock)
        self.assertFalse(self.panel.delete(teacher.id))
        self.assertTrue(self.page.locked)
        self.assertEqual(len(self.teachers.all()), 1)
        self.page.password.setText(PASSWORD)
        self.page.try_unlock()
        self.later(self.idle_lock)
        self.assertFalse(self.panel.new())
        self.assertEqual(self.panel.last_dialog.code.text(), "")
        self.assertEqual(len(self.teachers.all()), 1)

    def test_lock_closes_open_row_menu_and_its_actions_do_nothing(self):
        """Το ⋮ (QMenu, όχι QDialog) κλείνει στο κλείδωμα· μια ενέργειά του που φτάνει μετά
        (π.χ. καθυστερημένο κλικ) δεν ανοίγει διάλογο ούτε αλλάζει τίποτα."""
        teacher = self.teachers.add("Αθανασίου", "Ελένη", "eathanasiou", "Α1", CODE)
        self.panel.refresh()
        row = self.panel.row("eathanasiou")
        menu = row.menu_button.menu()
        state = {}

        def while_open():
            state["open"] = menu.isVisible()
            self.idle_lock()
            state["after_lock"] = menu.isVisible()
            if menu.isVisible():          # μην κολλήσει το test αν δεν κλείσει
                menu.close()
        QTimer.singleShot(50, while_open)
        row.menu_button.showMenu()        # μπλοκάρει όσο είναι ανοιχτό (όπως στο κλικ)
        self.assertTrue(state["open"])
        self.assertTrue(self.page.locked)
        self.assertFalse(state["after_lock"])
        before = self.panel.last_dialog
        for name in ("edit", "code", "active", "delete"):
            row.actions[name].trigger()
        self.assertIs(self.panel.last_dialog, before)
        self.assertEqual(self.teachers.get(teacher.id).active, True)
        self.assertEqual(len(self.teachers.all()), 1)
        self.assertFalse(self.panel.new())
        self.assertFalse(self.panel.new_code(teacher.id))
        self.assertFalse(self.panel.toggle_active(teacher.id))
        self.assertFalse(self.panel.delete(teacher.id))
        self.assertIsNotNone(self.teachers.authenticate("eathanasiou", CODE))

    def test_unlock_always_opens_first_tab(self):
        self.page.show_tab(qm.TAB_SETTINGS)
        self.page.lock()
        self.page.password.setText(PASSWORD)
        self.assertTrue(self.page.try_unlock())
        self.assertEqual(self.page.current_tab, qm.TAB_CHATS)


if __name__ == "__main__":
    unittest.main()
