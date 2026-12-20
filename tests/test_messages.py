"""Μηνύματα, 1ο κομμάτι: κρυπτογραφημένο αρχείο, διακόπτης, κλείδωμα σελίδας
(docs/anafores.md §5, §7· mockups minimata/v1–v5)."""
from __future__ import annotations

import base64
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from shared.ui.offscreen import use_offscreen
use_offscreen()

from director import messages_store as ms  # noqa: E402
from director.messages_store import MessagesError, MessagesStore, WrongPassword  # noqa: E402

QT_ERROR = None
try:
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication, QDialog
    from director.gui import DirectorMicrophone
    from director.qt_gui import DirectorWindow, create_application, release_window
    from director import qt_messages as qm
except ImportError as exc:  # pragma: no cover
    QT_ERROR = exc

PASSWORD = "school-2026"
FAST = 1000   # λιγότερες επαναλήψεις PBKDF2 στα tests (η μορφή δέχεται ≥100.000 μόνο στο read)


class StoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.store = MessagesStore(self.folder)

    def test_create_encrypts_and_remembers_key(self):
        self.assertFalse(self.store.exists())
        self.store.create(PASSWORD)
        self.assertTrue(self.store.exists() and self.store.unlocked)
        raw = self.store.path.read_bytes()
        self.assertNotIn(b"password_changed", raw)
        self.assertNotIn(PASSWORD.encode(), raw)
        outer = json.loads(raw)
        self.assertEqual(outer["header"]["kdf"]["iterations"], ms.ITERATIONS)
        self.assertEqual(outer["header"]["cipher"], "AES-256-GCM")
        self.assertTrue(self.store.key_path.is_file())
        self.assertIn("password_changed", self.store.load())

    def test_short_password_and_existing_file_refused(self):
        with self.assertRaises(MessagesError):
            self.store.create("1234567")
        self.assertFalse(self.store.exists())
        self.store.create(PASSWORD)
        with self.assertRaises(MessagesError):
            self.store.create(PASSWORD)
        self.assertEqual(ms.password_problem("12345678", "12345679"), ms.TEXT_MISMATCH)
        self.assertIsNone(ms.password_problem("12345678", "12345678"))

    def test_check_password_and_auto_unlock(self):
        self.store.create(PASSWORD)
        self.assertTrue(self.store.check_password(PASSWORD))
        self.assertFalse(self.store.check_password("wrong-password"))
        other = MessagesStore(self.folder)
        self.assertFalse(other.unlocked)
        self.assertTrue(other.auto_unlock())
        self.assertEqual(other.load()["version"], ms.VERSION)

    def test_save_roundtrip(self):
        self.store.create(PASSWORD)
        data = self.store.load()
        data["teachers"] = [{"name": "Αθανασίου Ελένη"}]
        self.store.save(data)
        other = MessagesStore(self.folder)
        other.auto_unlock()
        self.assertEqual(other.load()["teachers"][0]["name"], "Αθανασίου Ελένη")
        self.assertNotIn("Αθανασίου".encode(), self.store.path.read_bytes())

    def test_tampered_data_or_header_is_refused(self):
        self.store.create(PASSWORD)
        outer = json.loads(self.store.path.read_text())
        data = bytearray(base64.b64decode(outer["data"]))
        data[3] ^= 1
        outer["data"] = base64.b64encode(bytes(data)).decode()
        self.store.path.write_text(json.dumps(outer))
        with self.assertRaises(WrongPassword):
            self.store.load()
        self.assertFalse(self.store.check_password(PASSWORD))

        store = MessagesStore(self.folder / "b")
        store.create(PASSWORD)
        outer = json.loads(store.path.read_text())
        outer["header"]["note"] = "x"                # αλλαγή στο associated data
        store.path.write_text(json.dumps(outer))
        self.assertFalse(store.check_password(PASSWORD))

    def test_garbage_file_is_an_error_not_a_crash(self):
        self.store.path.write_text("not json")
        with self.assertRaises(MessagesError):
            self.store.check_password(PASSWORD)
        self.assertFalse(self.store.auto_unlock())

    def test_low_iterations_refused(self):
        self.store.create(PASSWORD)
        outer = json.loads(self.store.path.read_text())
        outer["header"]["kdf"]["iterations"] = 10
        self.store.path.write_text(json.dumps(outer))
        with self.assertRaises(MessagesError):
            self.store.check_password(PASSWORD)

    def test_damaged_file_variants_fail_safely(self):
        """Αλλοιωμένη κεφαλίδα, άκυρο nonce/salt, λάθος τύποι: MessagesError, ποτέ crash."""
        self.store.create(PASSWORD)
        good = json.loads(self.store.path.read_text())

        def variants():
            yield {"header": "x", "nonce": good["nonce"], "data": good["data"]}
            yield {**good, "header": {**good["header"], "kdf": "x"}}
            yield {**good, "header": {**good["header"], "kdf": {**good["header"]["kdf"],
                                                               "salt": "!!"}}}
            yield {**good, "header": {**good["header"], "kdf": {**good["header"]["kdf"],
                                                               "salt": 5}}}
            yield {**good, "header": {**good["header"], "kdf": {**good["header"]["kdf"],
                                                               "iterations": True}}}
            yield {**good, "header": {**good["header"], "cipher": "other"}}
            yield {**good, "nonce": base64.b64encode(b"123").decode()}
            yield {**good, "nonce": ""}
            yield {**good, "data": base64.b64encode(b"short").decode()}
            yield {**good, "data": None}
            yield ["not", "an", "object"]
            yield {"header": good["header"]}

        for outer in variants():
            with self.subTest(outer=str(outer)[:60]):
                self.store.path.write_text(json.dumps(outer))
                with self.assertRaises(MessagesError):
                    self.store.check_password(PASSWORD)
                other = MessagesStore(self.folder)
                self.assertFalse(other.auto_unlock())
                self.assertFalse(other.unlocked)
        self.store.path.write_bytes(b"\xff\xfe garbage")
        with self.assertRaises(MessagesError):
            self.store.check_password(PASSWORD)
        self.assertFalse(MessagesStore(self.folder).auto_unlock())

    def test_truncated_or_bad_key_file_keeps_locked(self):
        self.store.create(PASSWORD)
        for stored in (self.store.key_path.read_bytes()[:7], b"", b"x" * 40):
            with self.subTest(size=len(stored)):
                self.store.key_path.write_bytes(stored)
                other = MessagesStore(self.folder)
                self.assertFalse(other.auto_unlock())
                self.assertFalse(other.unlocked)
        with mock.patch.object(ms, "_unprotect", side_effect=RuntimeError("dpapi")):
            self.assertFalse(MessagesStore(self.folder).auto_unlock())
        other = MessagesStore(self.folder)
        other.unlock(PASSWORD)                       # ο κωδικός ξαναγράφει σωστό κλειδί
        self.assertTrue(MessagesStore(self.folder).auto_unlock())

    def test_startup_with_damaged_files_does_not_crash(self):
        from director.qt_gui import open_messages_store
        self.store.create(PASSWORD)
        settings = self.folder / "director-gui.json"
        settings.write_text(json.dumps({"messages_enabled": True}))
        self.store.key_path.write_bytes(b"cut")
        outer = json.loads(self.store.path.read_text())
        outer["nonce"] = "AAAA"
        self.store.path.write_text(json.dumps(outer))
        store = open_messages_store(self.folder, settings)
        self.assertFalse(store.unlocked)

    def test_change_password_rolls_back_when_key_write_fails(self):
        self.store.create(PASSWORD)
        before_data = self.store.path.read_bytes()
        before_key = self.store.key_path.read_bytes()
        real = ms._write_atomic

        def failing(path, content, *, private=False):
            if path == self.store.key_path:
                raise OSError("disk full")
            return real(path, content, private=private)

        with mock.patch.object(ms, "_write_atomic", failing):
            with self.assertRaises(OSError):
                self.store.change_password(PASSWORD, "another-pass")
        self.assertEqual(self.store.path.read_bytes(), before_data)
        self.assertEqual(self.store.key_path.read_bytes(), before_key)
        self.assertTrue(self.store.check_password(PASSWORD))
        self.assertFalse(self.store.check_password("another-pass"))
        self.store.load()                             # η μνήμη ταιριάζει με το αρχείο
        self.assertTrue(MessagesStore(self.folder).auto_unlock())

    def test_change_password_when_rollback_also_fails_follows_new_password(self):
        self.store.create(PASSWORD)
        real = ms._write_atomic
        state = {"data_writes": 0}

        def failing(path, content, *, private=False):
            if path == self.store.key_path:
                raise OSError("disk full")
            state["data_writes"] += 1
            if state["data_writes"] > 1:
                raise OSError("still full")
            return real(path, content, private=private)

        with mock.patch.object(ms, "_write_atomic", failing):
            with self.assertRaises(MessagesError):
                self.store.change_password(PASSWORD, "another-pass")
        self.assertTrue(self.store.check_password("another-pass"))
        self.store.load()                             # η μνήμη ακολουθεί το αρχείο
        self.assertFalse(MessagesStore(self.folder).auto_unlock())
        other = MessagesStore(self.folder)
        other.unlock("another-pass")
        self.assertTrue(MessagesStore(self.folder).auto_unlock())

    def test_change_password_dpapi_failure_changes_nothing(self):
        self.store.create(PASSWORD)
        before = self.store.path.read_bytes()
        with mock.patch.object(ms, "_protect", side_effect=OSError("dpapi")):
            with self.assertRaises(OSError):
                self.store.change_password(PASSWORD, "another-pass")
        self.assertEqual(self.store.path.read_bytes(), before)
        self.store.load()

    def test_create_rolls_back_when_key_write_fails(self):
        with mock.patch.object(MessagesStore, "_remember", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.store.create(PASSWORD)
        self.assertFalse(self.store.exists())
        self.assertFalse(self.store.unlocked)
        self.store.create(PASSWORD)

    def test_change_password(self):
        self.store.create(PASSWORD)
        before = self.store.path.read_bytes()
        with self.assertRaises(WrongPassword):
            self.store.change_password("wrong-password", "another-pass")
        with self.assertRaises(MessagesError):
            self.store.change_password(PASSWORD, "short")
        self.assertEqual(self.store.path.read_bytes(), before)
        self.store.change_password(PASSWORD, "another-pass")
        self.assertFalse(self.store.check_password(PASSWORD))
        self.assertTrue(self.store.check_password("another-pass"))
        other = MessagesStore(self.folder)
        self.assertTrue(other.auto_unlock())   # το κλειδί του υπολογιστή ενημερώθηκε
        self.assertIsNotNone(other.password_changed())

    def test_forget_keeps_data_and_unlock_restores(self):
        self.store.create(PASSWORD)
        self.store.forget()
        self.assertFalse(self.store.unlocked)
        self.assertFalse(self.store.key_path.exists())
        self.assertTrue(self.store.exists())
        with self.assertRaises(MessagesError):
            self.store.load()
        other = MessagesStore(self.folder)
        self.assertFalse(other.auto_unlock())
        with self.assertRaises(WrongPassword):
            other.unlock("wrong-password")
        other.unlock(PASSWORD)
        self.assertTrue(MessagesStore(self.folder).auto_unlock())

    def test_key_file_uses_dpapi_on_windows(self):
        calls = []

        def fake_dpapi(data, *, unprotect):
            calls.append(unprotect)
            return data[::-1]

        with mock.patch.object(ms, "_WINDOWS", True), \
                mock.patch("shared.device_identity._dpapi", fake_dpapi):
            self.store.create(PASSWORD)
            stored = self.store.key_path.read_bytes()
            self.assertEqual(calls, [False])
            other = MessagesStore(self.folder)
            self.assertTrue(other.auto_unlock())
            self.assertEqual(calls, [False, True])
        self.assertNotEqual(stored, other._key)

    def test_not_in_backup(self):
        from director import backup
        source = Path(backup.__file__).read_text(encoding="utf-8")
        self.assertNotIn(ms.FILE_NAME, source)
        self.assertNotIn(ms.KEY_NAME, source)


class FakeBroadcaster:
    def status_snapshot(self):
        return []

    def set_targets(self, **_kwargs):
        pass

    def publish(self, *_args):
        pass


def fake_stream(_gate, *, stop, ready_callback, level_callback, **_kwargs):
    ready_callback()
    while not stop.wait(0.05):
        level_callback(0.0)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@unittest.skipIf(QT_ERROR is not None, f"PySide6 δεν είναι διαθέσιμο: {QT_ERROR}")
class QtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_application(base_pt=12)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.settings = self.root / "director-gui.json"
        self.store = MessagesStore(self.root)
        self.clock = Clock()
        self.dialogs: list = []
        self.answers: list = []   # callable(dialog) για κάθε διάλογο, με τη σειρά
        self.window = None

    def tearDown(self):
        if self.window is not None:
            self.window.close()
            release_window(self.window)
        self.app.processEvents()

    def settle(self):
        for _ in range(4):
            self.app.processEvents()

    def hook(self, dialog):
        self.dialogs.append(dialog)
        if self.answers:
            self.answers.pop(0)(dialog)
        else:
            dialog.reject()

    def make_window(self, store=None):
        from tests.test_maintenance import Manager
        if not hasattr(self, "manager"):
            self.manager = Manager(self.root / "pc")
        manager = self.manager
        broadcaster = FakeBroadcaster()
        self.mic = DirectorMicrophone(fake_stream, broadcaster)
        self.window = DirectorWindow(
            broadcaster, self.mic, maintenance=manager.model, layout_settings=self.settings,
            maintenance_options={"dialog_hook": self.hook, "layout_settings": self.settings},
            messages=store or self.store,
            messages_options={"clock": self.clock, "dialog_hook": self.hook})
        self.window.resize(1366, 900)
        self.window.show()
        self.settle()
        return self.window

    @staticmethod
    def fill(*values, click=True):
        def answer(dialog):
            for edit, value in zip(dialog.edits, values):
                edit.setText(value)
            if click:
                dialog.ok.click()
            if dialog.result() != QDialog.DialogCode.Accepted:
                dialog.reject()
        return answer

    def enable(self, window, *values):
        self.answers.append(self.fill(*values))
        window.show_page("settings")
        window.settings_page.messages_check.setChecked(True)
        self.settle()

    def test_disabled_by_default_and_hidden(self):
        window = self.make_window()
        self.assertFalse(window.nav_buttons["messages"].isVisible())
        window.show_page("messages")
        self.assertNotEqual(window.current_page, "messages")
        check = window.settings_page.messages_check
        self.assertFalse(check.isChecked())
        self.assertEqual(window.settings_page.messages_card.findChildren(
            type(check))[0].text(), qm.SWITCH_TEXT)

    def test_enable_sets_password_and_shows_locked_page(self):
        window = self.make_window()
        # Ακύρωση: το κουτάκι γυρίζει πίσω, τίποτα δεν δημιουργείται.
        window.show_page("settings")
        window.settings_page.messages_check.setChecked(True)
        self.settle()
        self.assertFalse(window.settings_page.messages_check.isChecked())
        self.assertFalse(self.store.exists())
        # Διαφορετικοί κωδικοί: μένει ανοιχτός με μήνυμα.
        self.answers.append(self.fill("abcdefgh", "abcdefgX"))
        window.settings_page.messages_check.setChecked(True)
        self.settle()
        self.assertEqual(self.dialogs[-1].error.text(), ms.TEXT_MISMATCH)
        self.assertFalse(window.settings_page.messages_check.isChecked())
        self.enable(window, PASSWORD, PASSWORD)
        self.assertTrue(window.settings_page.messages_check.isChecked())
        self.assertTrue(self.store.exists() and self.store.unlocked)
        self.assertTrue(window.nav_buttons["messages"].isVisible())
        self.assertTrue(json.loads(self.settings.read_text())["messages_enabled"])
        window.show_page("messages")
        self.assertEqual(window.page_title.text(), qm.PAGE_TITLE)
        self.assertTrue(window.messages_page.locked)

    def test_locked_card_at_reference_scale(self):
        window = self.make_window()
        self.enable(window, PASSWORD, PASSWORD)
        window.show_page("messages")
        self.settle()
        page = window.messages_page
        card = page.password.parentWidget()
        self.assertEqual(card.width(), 440)
        self.assertEqual(page.password.height(), 38)
        self.assertEqual(page.unlock_button.height(), 38)
        self.assertEqual(page.password.width(), page.unlock_button.width())
        self.assertIs(window.focusWidget(), page.password)
        from PySide6.QtWidgets import QToolButton
        eye = page.password.findChild(QToolButton)
        self.assertLessEqual(abs(eye.geometry().center().y() - page.password.rect().center().y()), 1)
        for expected in (True, False):
            eye.click()
            self.assertEqual(page.password.echoMode() == page.password.EchoMode.Normal, expected)

    def test_empty_directories_align(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QLabel

        window = self.make_window()
        self.enable(window, PASSWORD, PASSWORD)
        window.show_page("messages")
        page = window.messages_page
        page.password.setText(PASSWORD)
        page.unlock_button.click()
        for width, height in ((1366, 900), (1712, 1039)):
            window.resize(width, height)
            positions = []
            for tab, panel in ((qm.TAB_STUDENTS, page.students_panel),
                               (qm.TAB_TEACHERS, page.teachers_panel)):
                page.show_tab(tab)
                self.settle()
                circle = panel.empty.findChild(QLabel, "lockCircle")
                self.assertTrue(circle.isVisible())
                positions.append(circle.mapTo(window, QPoint()))
            self.assertEqual(positions[0], positions[1])

    def test_unlock_wrong_and_right_password(self):
        window = self.make_window()
        self.enable(window, PASSWORD, PASSWORD)
        window.show_page("messages")
        page = window.messages_page
        page.password.setText("wrong-password")
        self.assertFalse(page.try_unlock())
        self.assertTrue(page.locked)
        self.assertEqual(page.error.text(), ms.TEXT_WRONG)
        page.password.setText(PASSWORD)
        page.unlock_button.click()
        self.assertFalse(page.locked)
        self.assertEqual(page.password.text(), "")
        # Πρώτη υλοποιημένη καρτέλα κατά TAB_ORDER: «Συζητήσεις» (6ο κομμάτι).
        self.assertEqual(page.current_tab, qm.TAB_CHATS)
        page.show_tab(qm.TAB_SETTINGS)
        self.assertNotEqual(page.facts.values["changed"].text(), "—")

    def test_idle_lock_after_four_minutes_and_activity_resets(self):
        window = self.make_window()
        self.enable(window, PASSWORD, PASSWORD)
        window.show_page("messages")
        page = window.messages_page
        page.password.setText(PASSWORD)
        page.try_unlock()
        self.clock.now += 200
        page.poll()
        self.assertFalse(page.locked)
        event = QMouseEvent(QEvent.Type.MouseMove, QPointF(5, 5), QPointF(5, 5),
                            Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                            Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(window, event)   # δραστηριότητα οπουδήποτε στο παράθυρο
        self.clock.now += 200
        page.poll()
        self.assertFalse(page.locked)
        self.clock.now += qm.LOCK_SECONDS
        page.poll()
        self.assertTrue(page.locked)

    def test_padlock_locks(self):
        window = self.make_window()
        self.enable(window, PASSWORD, PASSWORD)
        window.show_page("messages")
        page = window.messages_page
        page.password.setText(PASSWORD)
        page.try_unlock()
        page.lock_button.click()
        self.assertTrue(page.locked)
        self.assertEqual(page.lock_button.text(), qm.TEXT_LOCK)

    def test_change_password_dialog(self):
        window = self.make_window()
        self.enable(window, PASSWORD, PASSWORD)
        page = window.messages_page
        page.password.setText(PASSWORD)
        page.try_unlock()
        self.answers.append(self.fill("wrong-password", "new-password", "new-password"))
        self.assertFalse(page.change_password())
        self.assertEqual(self.dialogs[-1].error.text(), "Λάθος τρέχων κωδικός")
        self.answers.append(self.fill(PASSWORD, "new-password", "new-passwor"))
        self.assertFalse(page.change_password())
        self.assertEqual(self.dialogs[-1].error.text(), ms.TEXT_MISMATCH)
        self.answers.append(self.fill(PASSWORD, "new-password", "new-password"))
        self.assertTrue(page.change_password())
        self.assertTrue(self.store.check_password("new-password"))
        self.assertFalse(self.store.check_password(PASSWORD))
        self.assertTrue(all(not e.text() for e in self.dialogs[-1].edits))

    def test_disable_needs_password_and_keeps_data(self):
        window = self.make_window()
        self.enable(window, PASSWORD, PASSWORD)
        window.show_page("messages")
        check = window.settings_page.messages_check
        self.answers.append(self.fill("wrong-password"))
        check.setChecked(False)
        self.settle()
        self.assertTrue(check.isChecked())
        self.assertEqual(self.dialogs[-1].error.text(), ms.TEXT_WRONG)
        self.assertTrue(self.store.unlocked)
        self.answers.append(self.fill(PASSWORD))
        check.setChecked(False)
        self.settle()
        self.assertFalse(check.isChecked())
        self.assertFalse(window.nav_buttons["messages"].isVisible())
        self.assertNotEqual(window.current_page, "messages")
        self.assertFalse(self.store.unlocked)
        self.assertTrue(self.store.exists())
        self.assertFalse(json.loads(self.settings.read_text())["messages_enabled"])
        # Επανενεργοποίηση: ζητά τον υπάρχοντα κωδικό (ένα πεδίο), όχι νέο.
        self.answers.append(self.fill(PASSWORD))
        check.setChecked(True)
        self.settle()
        self.assertTrue(self.dialogs[-1].existing)
        self.assertEqual(len(self.dialogs[-1].edits), 1)
        self.assertTrue(check.isChecked() and self.store.unlocked)

    def test_new_window_starts_locked_with_service_open(self):
        window = self.make_window()
        self.enable(window, PASSWORD, PASSWORD)
        window.close()
        release_window(window)
        self.window = None
        store = MessagesStore(self.root)
        self.assertTrue(store.auto_unlock())
        window = self.make_window(store)
        self.assertTrue(window.nav_buttons["messages"].isVisible())
        self.assertTrue(window.settings_page.messages_check.isChecked())
        window.show_page("messages")
        self.assertTrue(window.messages_page.locked)

    def test_unlock_reopens_service_when_key_file_lost(self):
        window = self.make_window()
        self.enable(window, PASSWORD, PASSWORD)
        self.store.key_path.unlink()
        self.store._key = None
        page = window.messages_page
        page.password.setText(PASSWORD)
        self.assertTrue(page.try_unlock())
        self.assertTrue(self.store.unlocked and self.store.key_path.is_file())

    def test_nav_order(self):
        from director.qt_gui import NAV_ITEMS
        keys = [key for key, _ in NAV_ITEMS]
        self.assertEqual(keys.index("messages"), keys.index("scenarios") + 1)
        self.assertEqual(qm.TAB_ORDER[-1], qm.TAB_SETTINGS)


if __name__ == "__main__":
    unittest.main()
