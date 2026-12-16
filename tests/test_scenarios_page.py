"""Σενάρια κομμάτι 5: σελίδα «Σενάρια» (βιβλιοθήκη, επεξεργαστής, παύση) στον Manager."""
from datetime import date
from pathlib import Path
import shutil
import tempfile
import unittest

from director import scenarios_view as sv
from shared.default_sounds import default_path

try:
    from shared.ui.offscreen import use_offscreen
    use_offscreen()
    import PySide6.QtWidgets as _qt_widgets
    del _qt_widgets
    QT_ERROR = None
except Exception as exc:  # noqa: BLE001
    QT_ERROR = exc

TODAY = date(2026, 12, 9)


class FakeRunner:
    def __init__(self, store):
        self.store = store
        self.current = None
        self.started = []
        self.stopped = 0

    def status(self):
        return self.current

    def start(self, scenario_id, *, source="manual"):
        from tools.scenarios_demo import DemoRunner
        self.started.append((scenario_id, source))
        demo = DemoRunner(self.store)
        self.current = demo.start(scenario_id)
        return self.current

    def stop(self, *, reason=""):
        self.stopped += 1
        self.current = None
        return True


class ViewModelTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        from tools.scenarios_demo import build_store
        self.store = build_store(self.dir, TODAY)

    def test_library_rows_manual_first_with_mockup_columns(self):
        rows = sv.library_rows(self.store, today=TODAY)
        self.assertEqual([r["mode"] for r in rows][:5], ["manual"] * 5)
        quake = rows[0]
        self.assertEqual((quake["name"], quake["steps"], quake["color"]),
                         ("Άσκηση σεισμού", 5, "orange"))
        trip = next(r for r in rows if r["name"] == "Ενημέρωση εκδρομής")
        # Στα tests η «σήμερα» είναι εκτός 2026-27 (tests/__init__.py): πλήρη ονόματα.
        self.assertEqual(trip["rooms"], "C2627-Γ1, C2627-Γ2")
        bell = next(r for r in rows if r["name"] == "Κουδούνι λήξης μαθήματος")
        self.assertEqual(bell["schedule"], "Δευ–Παρ · 7 φορές")

    def test_paused_row_until_date(self):
        bell = self.store.find("Κουδούνι λήξης μαθήματος")
        self.store.set_paused(bell["id"], "2026-12-15")
        row = next(r for r in sv.library_rows(self.store, today=TODAY) if r["id"] == bell["id"])
        self.assertTrue(row["paused"])
        self.assertEqual(row["schedule"], "Σε παύση έως 15/12")
        later = sv.library_rows(self.store, today=date(2026, 12, 16))
        self.assertFalse(next(r for r in later if r["id"] == bell["id"])["paused"])

    def test_step_lines_like_editor_mockup(self):
        quake = self.store.find("Άσκηση σεισμού")
        lines = sv.step_lines(quake["steps"], self.store.doc()["files"],
                              self.store.sound_seconds())
        self.assertEqual([line["number"] for line in lines],
                         ["1", "", "2", "", "", "", "3", "", "4", "", "", "5", ""])
        self.assertEqual(lines[2]["detail"], " · σεισμός-έναρξη.mp3")
        self.assertEqual(lines[2]["span"], "0:03 → 0:45")
        self.assertEqual(lines[3]["span"], "")          # «Μαζί με το προηγούμενο»
        self.assertEqual(lines[8]["span"], "")          # στιγμιαίο (καθαρισμός)
        self.assertEqual(lines[0]["span"], "✋ → 0:03")
        # «Τέλος βήματος»: γραμμή-σημάδι χωρίς Έναρξη/διάστημα, στο κέντρο.
        self.assertEqual((lines[1]["title"], lines[1]["marker"], lines[1]["start"],
                          lines[1]["span"]), ("-- Τέλος βήματος --", True, "", ""))
        # Από το Βήμα 2 το «Με την εκτέλεση» μετρά από την αρχή του βήματος.
        self.assertEqual(lines[8]["start"], "Με την αρχή του βήματος")
        self.assertEqual(lines[0]["start"], "Με την εκτέλεση")

    def test_missing_text(self):
        self.assertEqual(sv.missing_text(["Γ2"]), "Λείπουν αρχεία στην αίθουσα Γ2")
        self.assertEqual(sv.missing_text(["Γ1", "Γ2"]), "Λείπουν αρχεία στις αίθουσες Γ1, Γ2")

    def test_new_step_defaults(self):
        text = sv.new_step("text")
        self.assertEqual((text["size"], text["halign"], text["start"]), (100, "center", "with"))
        self.assertEqual(sv.new_step("audio", first=True)["start"], "run")
        self.assertIsNone(sv.new_step("clear")["area"])


@unittest.skipIf(QT_ERROR is not None, f"PySide6 μη διαθέσιμο: {QT_ERROR}")
class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from director.qt_gui import create_application
        cls.app = create_application()

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        from tools.scenarios_demo import build_store
        self.store = build_store(self.dir, TODAY)
        self.runner = FakeRunner(self.store)
        self.dialogs = []
        self.answers = []
        self.opened_files = []
        self.saved_to = None
        self.titles = []

    def hook(self, dialog):
        self.dialogs.append(dialog)
        answer = self.answers.pop(0) if self.answers else 0
        if callable(answer):
            return answer(dialog)
        return answer

    def page(self, **extra):
        from director.qt_scenarios import ScenariosPage
        options = dict(runner=self.runner, dialog_hook=self.hook, today=lambda: TODAY,
                       set_title=self.titles.append,
                       choose_open=lambda _p, _f: self.opened_files.pop(0),
                       choose_save=lambda _p, name: self.dir / "out" / name,
                       rooms=lambda: ["C2627-Γ1", "C2627-Γ2"])
        options.update(extra)
        page = ScenariosPage(self.store, **options)
        page.timer.stop()
        page.resize(1100, 800)
        self.addCleanup(page.deleteLater)
        return page

    def row(self, page, name):
        return next(r for r in page.library.rows if r.row["name"] == name)

    def test_library_renders_rows_and_expands_steps(self):
        page = self.page()
        self.assertEqual(len(page.library.rows), 10)
        quake = self.row(page, "Άσκηση σεισμού")
        quake.clicked.emit()
        self.assertEqual(page.library.opened, quake.row["id"])
        self.assertEqual(page.dump()["view"], "library")

    def test_run_and_stop_with_confirmation(self):
        page = self.page()
        self.row(page, "Εθνικός ύμνος").action.click()
        self.assertEqual(self.runner.started[0][1], "manual")
        running = self.row(page, "Εθνικός ύμνος")
        self.assertTrue(running.row["running"])
        self.assertEqual(running.schedule.text(), "Βήμα 1/1")
        # Κανένα άλλο «Εκτέλεση» όσο τρέχει.
        self.assertFalse(self.row(page, "Άσκηση σεισμού").action.isEnabled())
        self.answers = [0]                       # Άκυρο
        running.action.click()
        self.assertEqual(self.runner.stopped, 0)
        self.assertEqual(self.dialogs[-1].confirm_title, "Διακοπή σεναρίου")
        self.answers = [1]
        self.row(page, "Εθνικός ύμνος").action.click()
        self.assertEqual(self.runner.stopped, 1)

    def test_pause_and_resume_scheduled(self):
        from director.qt_scenario_dialogs import PauseDialog
        page = self.page()
        bell = self.store.find("Κουδούνι λήξης μαθήματος")["id"]

        def forever(dialog):
            self.assertIsInstance(dialog, PauseDialog)
            self.assertEqual(dialog.value(), "2026-12-16")     # προεπιλογή: μία εβδομάδα
            dialog.forever.setChecked(True)
            return 1
        self.answers = [forever]
        page.ask_pause(bell)
        self.assertEqual(self.store.get(bell)["schedule"]["paused"], "forever")
        row = self.row(page, "Κουδούνι λήξης μαθήματος")
        self.assertTrue(row.row["paused"])
        self.assertFalse(row.toggle.isChecked())               # διακόπτης «ανενεργό»
        self.assertEqual((row.action.text(), row.action.toolTip()), ("", "Εκτέλεση"))
        row.toggle.click()                                     # ενεργό ξανά, χωρίς διάλογο
        self.assertIsNone(self.store.get(bell)["schedule"]["paused"])
        row = self.row(page, "Κουδούνι λήξης μαθήματος")
        self.assertTrue(row.toggle.isChecked())
        # Κλείσιμο του διακόπτη → διάλογος παύσης· «Άκυρο» τον αφήνει ενεργό.
        self.answers = [0]
        row.toggle.click()
        self.assertIsNone(self.store.get(bell)["schedule"]["paused"])
        self.assertTrue(self.row(page, "Κουδούνι λήξης μαθήματος").toggle.isChecked())
        self.assertIsNone(self.row(page, "Εθνικός ύμνος").toggle)   # χειροκίνητο: χωρίς διακόπτη

    def test_duplicate_delete_export_import(self):
        page = self.page()
        anthem = self.store.find("Εθνικός ύμνος")["id"]
        page.duplicate(anthem)
        self.assertIsNotNone(self.store.find("Εθνικός ύμνος – αντίγραφο"))
        (self.dir / "out").mkdir()
        page.export(anthem)
        exported = self.dir / "out" / "Εθνικός ύμνος.sics"
        self.assertTrue(exported.is_file())
        self.answers = [1]
        page.ask_delete(anthem)
        self.assertIsNone(self.store.get(anthem))
        self.opened_files = [exported]
        page.import_file()
        self.assertIsNotNone(self.store.find("Εθνικός ύμνος"))

    def test_new_scenario_with_steps_saved(self):
        page = self.page()
        page.edit(None)
        editor = page.editor
        self.assertEqual(page.dump()["view"], "editor")
        self.assertEqual(self.titles[-1], "Νέο σενάριο")
        editor.save()
        self.assertEqual(editor.error, "Δώστε όνομα στο σενάριο.")
        editor.name.setText("Δοκιμή")
        editor.add_step("chime_start")
        self.opened_files = [default_path("end")]
        editor.add_step("audio")
        editor.add_step("text")
        self.assertEqual([s["type"] for s in editor.steps], ["chime_start", "audio", "text"])
        self.assertEqual(editor.steps[1]["title"], "σεισμός-λήξη")   # ίδιο αρχείο ήδη
        self.assertIn(2, editor.forms)                   # το νέο βήμα ανοίγει
        editor.forms[2].text.setPlainText("Καλημέρα")
        editor.move_step(2, -1)
        self.assertEqual(editor.steps[1]["type"], "text")
        editor.save_button.click()
        saved = self.store.find("Δοκιμή")
        self.assertIsNotNone(saved)
        self.assertEqual(saved["steps"][1]["text"], "Καλημέρα")
        self.assertEqual(page.dump()["view"], "library")
        self.assertEqual(page.library.opened, saved["id"])
        self.assertIsNone(self.titles[-1])

    def test_unsaved_changes_ask_before_leaving(self):
        page = self.page()
        quake = self.store.find("Άσκηση σεισμού")["id"]
        page.edit(quake)
        self.assertFalse(page.editor.dirty())
        page.editor.name.setText("Άλλο όνομα")
        self.assertTrue(page.editor.dirty())
        self.answers = [0]                          # «Άκυρο» στην απόρριψη
        page.back()
        self.assertEqual(page.dump()["view"], "editor")
        self.answers = [1]
        page.back()
        self.assertEqual(page.dump()["view"], "library")
        self.assertEqual(self.store.get(quake)["name"], "Άσκηση σεισμού")

    def test_schedule_editing(self):
        page = self.page()
        bell = self.store.find("Λήξη ωραρίου")["id"]
        page.edit(bell)
        editor = page.editor
        editor.add_time("15:00")
        editor.day_buttons[5].click()
        editor.save_button.click()
        schedule = self.store.get(bell)["schedule"]
        self.assertEqual(schedule["times"], ["14:35", "15:00"])
        self.assertEqual(schedule["days"], [0, 1, 2, 3, 4, 5])

    def test_switch_to_scheduled_drops_color(self):
        page = self.page()
        quake = self.store.find("Άσκηση σεισμού")["id"]
        page.edit(quake)
        page.editor.mode.set_value("scheduled", emit=True)
        page.editor.add_time("10:00")
        page.editor.save_button.click()
        scenario = self.store.get(quake)
        self.assertEqual(scenario["mode"], "scheduled")
        self.assertIsNone(scenario["color"])

    def test_missing_note(self):
        page = self.page(missing=lambda s: ["C2627-Γ2"] if s["name"] == "Εθνικός ύμνος"
                         else [])
        anthem = self.store.find("Εθνικός ύμνος")["id"]
        self.assertEqual(page.dump()["missing"], {anthem: ["C2627-Γ2"]})

    def test_manager_tray_and_library_share_automatic_pause(self):
        from unittest.mock import patch
        from PySide6.QtWidgets import QPushButton, QSystemTrayIcon
        from director.gui import DirectorMicrophone
        from director.qt_gui import DirectorWindow, release_window
        from director.scheduler import AutomaticSchedule, PAUSE_AUTOMATIC, RESUME_AUTOMATIC
        from tools.scenarios_demo import DemoBroadcaster, fake_stream

        broadcaster = DemoBroadcaster()
        automatic = AutomaticSchedule()
        window = DirectorWindow(broadcaster, DirectorMicrophone(fake_stream, broadcaster),
                                scenarios={"store": self.store, "runner": self.runner,
                                           "automatic": automatic, "today": lambda: TODAY})
        self.addCleanup(release_window, window)
        with patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=True):
            window.set_close_to_tray(True)
            window.show()
            window.show_page("scenarios")
            window.close()
            self.assertFalse(window.isVisible())
            self.assertTrue(window.timer.isActive())
            window.tray.open_window()
            self.assertTrue(window.isVisible())
            self.assertEqual(window.current_page, "scenarios")
            self.assertEqual(window.tray.automatic.text(), PAUSE_AUTOMATIC)
            def dot_alpha():
                return window.tray.icon().pixmap(24, 24).toImage().pixelColor(17, 6).alpha()

            self.assertEqual(dot_alpha(), 255)
            window.tray.automatic.trigger()
            self.assertTrue(automatic.paused)
            self.assertEqual(dot_alpha(), 0)
            self.assertEqual(window.tray.automatic.text(), RESUME_AUTOMATIC)
            page = window.scenarios_page
            row = next(r for r in page.library.rows if r.row["mode"] == "scheduled")
            banner = page.library.table.itemAt(page.library.table.count() - 1).widget()
            resume = banner.findChild(QPushButton)
            self.assertEqual(resume.width(), row.action.parentWidget().width())
            self.assertEqual(row.action.toolTip(), "Εκτέλεση")
            resume.click()
            window.tray.refresh()
            self.assertFalse(automatic.paused)
            self.assertEqual(dot_alpha(), 255)
            self.assertEqual(window.tray.automatic.text(), PAUSE_AUTOMATIC)
            window.set_close_to_tray(False)
            window.close()
            self.assertFalse(window.timer.isActive())

    def test_window_nav_and_breadcrumb(self):
        from director.gui import DirectorMicrophone
        from director.qt_gui import DirectorWindow, release_window
        from tools.scenarios_demo import DemoBroadcaster, fake_stream
        broadcaster = DemoBroadcaster()
        window = DirectorWindow(broadcaster, DirectorMicrophone(fake_stream, broadcaster),
                                scenarios={"store": self.store, "runner": self.runner,
                                           "dialog_hook": self.hook,
                                           "today": lambda: TODAY})
        window.timer.stop()
        self.addCleanup(release_window, window)
        self.assertTrue(window.nav_buttons["scenarios"].isEnabled())
        window.show_page("scenarios")
        self.assertEqual(window.page_title.text(), "Σενάρια")
        page = window.scenarios_page
        page.edit(self.store.find("Άσκηση σεισμού")["id"])
        self.assertEqual(window.page_title.objectName(), "breadcrumb")
        self.assertIn("Άσκηση σεισμού", window.page_title.text())
        window.show_page("home")
        self.assertEqual(window.page_title.objectName(), "pageTitle")
        window.show_page("scenarios")                 # ο επεξεργαστής μένει ανοιχτός
        self.assertEqual(page.dump()["view"], "editor")
        window._title_link("back")
        self.assertEqual(page.dump()["view"], "library")
        self.assertEqual(window.page_title.text(), "Σενάρια")


if __name__ == "__main__":
    unittest.main()
