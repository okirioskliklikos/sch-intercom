"""Σενάρια κομμάτι 7: ένδειξη Κεντρικής, διάλογος ανακοίνωσης, γρήγορα κουμπιά, Εξαιρέσεις,
Καταγραφές σεναρίων."""
from datetime import date
from pathlib import Path
import shutil
import tempfile
import unittest

from director import announcement_log as al

try:
    from shared.ui.offscreen import use_offscreen
    use_offscreen()
    import PySide6.QtWidgets as _qt_widgets
    del _qt_widgets
    QT_ERROR = None
except Exception as exc:  # noqa: BLE001
    QT_ERROR = exc

TODAY = date(2026, 12, 9)


class LogRowTests(unittest.TestCase):
    def test_scenario_rows(self):
        done = {"id": "a", "kind": al.KIND_SCENARIO, "start": 1000.0, "end": 1143.0,
                "name": "Άσκηση σεισμού", "rooms": [], "all": True, "source": "quick",
                "how": "stopped"}
        row = al.scenario_row(done)
        self.assertEqual(row["preview"], "Σενάριο: Άσκηση σεισμού · γρήγορο κουμπί · διακόπηκε")
        self.assertEqual(row["text"], "")
        self.assertFalse(row["live"])
        self.assertTrue(row["duration"])
        skipped = dict(done, how="skipped", source="schedule", reason="Έτρεχε ήδη άλλο σενάριο",
                       end=1000.0)
        self.assertEqual(al.scenario_row(skipped)["preview"],
                         "Σενάριο: Άσκηση σεισμού · προγραμματισμένο · δεν εκτελέστηκε · "
                         "Έτρεχε ήδη άλλο σενάριο")
        self.assertEqual(al.scenario_row(skipped)["duration"], "")
        running = {k: v for k, v in done.items() if k not in ("end", "how")}
        self.assertTrue(al.scenario_row(running)["live"])
        groups = al.groups([done], now=2000.0)
        self.assertEqual(groups[0]["rows"][0]["kind"], al.KIND_SCENARIO)
        self.assertIn("εκτέλεση σεναρίου", al.delete_prompt(done))


@unittest.skipIf(QT_ERROR is not None, f"PySide6: {QT_ERROR}")
class HomeTests(unittest.TestCase):
    def setUp(self):
        from PySide6.QtWidgets import QApplication
        from director.gui import DirectorMicrophone
        from director.qt_gui import DirectorWindow
        from tests.test_scenarios_page import FakeRunner
        from tools.scenarios_demo import DemoBroadcaster, build_store, fake_stream
        self.app = QApplication.instance() or QApplication([])
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.store = build_store(self.dir, TODAY)
        self.runner = FakeRunner(self.store)
        self.dialogs = []
        self.answers = []

        def hook(dialog):
            self.dialogs.append(dialog)
            answer = self.answers.pop(0) if self.answers else 0
            if callable(answer):
                return answer(dialog)
            return answer

        broadcaster = DemoBroadcaster()
        self.window = DirectorWindow(
            broadcaster, DirectorMicrophone(fake_stream, broadcaster),
            layout_settings=self.dir / "director-gui.json",
            scenarios={"store": self.store, "runner": self.runner,
                       "rooms": lambda: ["C2627-Γ1"], "missing": lambda s: [],
                       "today": lambda: TODAY, "dialog_hook": hook})
        self.addCleanup(self.window.close)
        self.window.show()
        self.quake = self.store.find("Άσκηση σεισμού")["id"]

    def settle(self):
        for _ in range(3):
            self.app.processEvents()

    def test_chip_on_all_pages_while_running(self):
        window = self.window
        chip = window.scenario_chip
        window.refresh()
        self.assertFalse(chip.isVisible())
        self.runner.start(self.quake)
        window.refresh()
        self.assertTrue(chip.isVisible())
        status = self.runner.status()
        self.assertEqual(chip.text(), f"Σενάριο: Άσκηση σεισμού · {status.label}")
        self.assertEqual(chip.toolTip(), "Ζωντανή προβολή")
        opened = []
        window.scenarios_page.on_live = lambda: opened.append(True)
        chip.click()
        self.assertEqual(opened, [True])
        for key in window.page_keys:                       # §12.24: σε όλες τις σελίδες
            window.show_page(key)
            window.refresh()
            self.assertTrue(chip.isVisible(), key)
        self.runner.stop()
        window.refresh()
        self.assertFalse(chip.isVisible())

    def test_text_box_collapsed_and_unavailable_while_running(self):
        box = self.window.text_box
        self.assertFalse(box.expanded)                       # k13
        self.runner.start(self.quake)
        self.window.refresh()
        self.assertTrue(box.unavailable)                     # k14
        self.assertEqual(box.summary.text(), "Μη διαθέσιμο όσο εκτελείται σενάριο")   # k15
        self.assertFalse(box.header.isEnabled())
        self.assertFalse(box.body.isVisible())
        self.assertIsNone(box.value())
        self.runner.stop()
        self.window.refresh()
        self.assertFalse(box.unavailable)
        self.assertEqual(box.summary.text(), "Χωρίς κείμενο")

    def test_announce_while_running_asks_mode(self):
        from director.qt_scenario_home import AnnounceChoiceDialog
        window = self.window
        calls = []
        window.mic.start_announcement = lambda rooms, text, **kw: calls.append(kw)
        self.runner.start(self.quake)
        window.toggle_announcement()                       # Άκυρο
        self.assertIsInstance(self.dialogs[-1], AnnounceChoiceDialog)
        self.assertEqual(calls, [])
        dialog_texts = [b.text() for b in self.dialogs[-1].buttons.values()]
        self.assertEqual(dialog_texts, ["Χαμηλώνει την ένταση ήχου", "Διατηρεί την ένταση ήχου",
                                        "Κάνει παύση και συνεχίζει μετά την ανακοίνωση"])

        def choose(dialog):
            dialog.buttons["pause"].click()
            return dialog.result()
        self.answers.append(choose)
        window.toggle_announcement()
        self.assertEqual(calls, [{"scenario_mode": "pause"}])
        self.runner.stop()
        window.toggle_announcement()                       # χωρίς σενάριο: χωρίς διάλογο
        self.assertEqual(calls[-1], {"scenario_mode": None})
        self.assertEqual(len(self.dialogs), 2)

    def test_quick_buttons_run_and_stop(self):
        from director.qt_scenario_home import RunDialog
        bar = self.window.quick_bar
        names = [b.name for b in bar.buttons]
        self.assertIn("Άσκηση σεισμού", names)
        self.assertIn("Εκκένωση – φωτιά", names)
        colored = [s["name"] for s in self.store.scenarios()
                   if s["mode"] == "manual" and s.get("color")]
        self.assertEqual(names, colored)
        quake = next(b for b in bar.buttons if b.name == "Άσκηση σεισμού")
        other = next(b for b in bar.buttons if b.name == "Εκκένωση – φωτιά")
        quake.click()                                      # Άκυρο
        self.assertIsInstance(self.dialogs[-1], RunDialog)
        self.assertEqual(self.dialogs[-1].summary.split(" · ")[1:2], ["5 βήματα"])
        self.assertEqual(self.runner.started, [])
        self.answers.append(1)
        quake.click()
        self.assertEqual(self.runner.started, [(self.quake, "quick")])
        self.window.refresh()
        self.assertTrue(quake.running)
        status = self.runner.status()
        self.assertEqual(quake.badge, f"{status.phase}/{status.phases}")
        self.assertEqual(quake.toolTip(), "Διακοπή σεναρίου")
        self.assertFalse(other.isEnabled())
        before = len(self.dialogs)
        self.answers.append(0)
        quake.click()                                      # διακοπή: επιβεβαίωση, Άκυρο
        self.assertEqual(len(self.dialogs), before + 1)
        self.assertEqual(self.runner.stopped, 0)
        self.answers.append(1)
        quake.click()
        self.assertEqual(self.runner.stopped, 1)
        self.window.refresh()
        self.assertTrue(other.isEnabled())
        self.assertFalse(quake.running)


@unittest.skipIf(QT_ERROR is not None, f"PySide6: {QT_ERROR}")
class ExceptionsDialogTests(unittest.TestCase):
    def setUp(self):
        from PySide6.QtWidgets import QApplication
        from tools.scenarios_demo import build_store
        self.app = QApplication.instance() or QApplication([])
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.store = build_store(self.dir, TODAY)

    def dialog(self, ticked=(), confirm=None):
        from director.qt_scenario_dialogs import ExceptionsDialog
        return ExceptionsDialog(self.store, "Λήξη ωραρίου", list(ticked), confirm=confirm)

    def test_add_edit_delete(self):
        entries = self.store.exceptions()
        self.assertTrue(entries)
        first = entries[0]["id"]
        asked = []
        dialog = self.dialog([first], confirm=lambda *a: asked.append(a) or True)
        self.assertEqual(dialog.ticked(), [first])
        dialog.add()
        new = dialog.new_id
        form = dialog.forms[new]
        form.start.setText("28/10")
        form.text.setText("Εθνική επέτειος")
        form.commit()
        self.assertIn(new, dialog.ticked())                # νέα περίοδος τσεκαρισμένη (x1)
        self.assertTrue(any(e["id"] == new and e["text"] == "Εθνική επέτειος"
                            for e in dialog.entries))
        dialog.edit(first)
        dialog.forms[first].text.setText("Αλλαγμένο")
        dialog.forms[first].commit()
        self.assertEqual(next(e for e in dialog.entries if e["id"] == first)["text"],
                         "Αλλαγμένο")
        dialog.tick(first, False)
        self.assertEqual(dialog.ticked(), [new])
        dialog.ask_delete(new)
        self.assertEqual(len(asked), 1)
        self.assertIn("Διαγραφή", asked[0])
        self.assertNotIn(new, [e["id"] for e in dialog.entries])
        self.assertEqual(dialog.ticked(), [])

    def test_delete_cancel_keeps_entry(self):
        first = self.store.exceptions()[0]["id"]
        dialog = self.dialog(confirm=lambda *a: False)
        dialog.ask_delete(first)
        self.assertIn(first, [e["id"] for e in dialog.entries])

    def test_bad_date_keeps_form_open(self):
        dialog = self.dialog()
        dialog.add()
        form = dialog.forms[dialog.new_id]
        form.start.setText("32/13")
        form.text.setText("Λάθος")
        dialog.accept()
        self.assertIsNotNone(dialog.editing)
        self.assertTrue(form.error.text())


if __name__ == "__main__":
    unittest.main()
