"""Ζωντανή ανακοίνωση Α1: Ρυθμίσεις → «Ήχοι» (λογική και παράθυρο offscreen).

Πραγματικό SoundStore/SoundDistributor σε προσωρινό φάκελο· η «Ακρόαση» με ψεύτικο player
(χωρίς κάρτα ήχου). Τα Qt tests παραλείπονται χωρίς PySide6.
"""
from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from shared.ui.offscreen import use_offscreen
use_offscreen()

from director import sounds_view as sv
from director.sounds import SoundDistributor, SoundError, SoundStore
from shared import default_sounds as ds
from tests.test_sounds import long_mp3

try:
    from director.qt_gui import create_application
    from director.qt_sounds import SoundsPanel
except ImportError as exc:  # pragma: no cover - εξαρτάται από το περιβάλλον
    QT_ERROR = str(exc)
else:
    QT_ERROR = None


class FakePlayer:
    def __init__(self, fail: str | None = None):
        self.fail = fail
        self.path = None
        self.value: float | None = None

    def play(self, path):
        if self.fail:
            raise SoundError(self.fail)
        self.path, self.value = Path(path), 0.0

    @property
    def progress(self):
        return self.value

    def stop(self):
        self.path, self.value = None, None


class Fixture:
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = SoundStore(self.root / "sounds")
        self.distributor = SoundDistributor(self.store)
        self.online = [("a", "C2627-Γ1"), ("b", "C2627-Γ1"), ("c", "C2627-Γ2")]
        from unittest import mock
        self.distributor.attach(mock.Mock(clients_snapshot=lambda: self.online))
        self.model = sv.SoundsModel(self.store, self.distributor, online=lambda: self.online)
        self.custom = self.root / "ληξη-σχολικη.mp3"
        self.custom.write_bytes(ds.default_path("start").read_bytes() * 2)

    def report_all(self, but=()):
        for client_id, _ in self.online:
            if client_id in but:
                continue
            self.distributor.record(client_id, [e["sha256"] for e in self.store.manifest().values()])


class ModelTests(Fixture, unittest.TestCase):
    def test_rows_texts_and_distribution(self):
        rows = {row.role: row for row in self.model.rows()}
        self.assertEqual([row.title for row in self.model.rows()],
                         ["Έναρξη ανακοίνωσης", "Λήξη ανακοίνωσης", "Συναγερμός"])
        self.assertEqual(rows["start"].file_text, "Προκαθορισμένος · Ντιν-ντον")
        self.assertEqual(rows["alarm"].file_text, "Προκαθορισμένος · Σειρήνα")
        self.assertEqual(rows["start"].duration, "0:03")
        self.assertEqual((rows["start"].dist_text, rows["start"].dist_tone),
                         ("σε 0/2 ενεργές αίθουσες", "warn"))
        self.report_all()
        self.assertEqual(self.model.rows()[0].dist_text, sv.TEXT_ALL_ROOMS)
        self.model.change("end", self.custom)
        row = self.model.rows()[1]
        self.assertEqual((row.file_text, row.default), ("ληξη-σχολικη.mp3", False))
        self.assertEqual((row.dist_text, row.dist_tone), ("σε 0/2 ενεργές αίθουσες", "warn"))
        self.report_all(but=("b",))
        row = self.model.rows()[1]
        self.assertEqual(row.dist_text, "σε 1/2 ενεργές αίθουσες")
        self.assertEqual(row.dist_tooltip, sv.TEXT_MISSING_ROOMS + "C2627-Γ1")
        self.online = []
        self.assertEqual(self.model.rows()[1].dist_text, sv.TEXT_NO_ROOMS)
        self.distributor.detach()
        self.assertEqual(self.model.rows()[1].dist_text, sv.TEXT_NOT_SERVING)

    def test_rejected_change_keeps_previous_with_error(self):
        self.assertIsNone(self.model.change("start", long_mp3(self.root, 3, "μεγάλο.mp3")))
        row = self.model.rows()[0]
        self.assertTrue(row.default)
        self.assertRegex(row.error, r"«μεγάλο\.mp3» διαρκεί 0:\d\d \(όριο 0:15\)\. "
                                    r"Κρατήθηκε ο προηγούμενος\.")
        self.model.reset("start")
        self.assertIsNone(self.model.rows()[0].error)


@unittest.skipIf(QT_ERROR, f"PySide6: {QT_ERROR}")
class PanelTests(Fixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.app = create_application()
        self.chosen = [None]
        self.player = FakePlayer()
        self.panel = SoundsPanel(self.model, choose_open=lambda parent, folder: self.chosen[0],
                                 player=self.player)
        self.addCleanup(self.panel.deleteLater)

    def test_change_reset_and_error_line(self):
        line = self.panel.lines["end"]
        self.assertFalse(line.reset.isEnabled())
        self.chosen[0] = self.custom
        line.change.click()
        self.assertEqual(line.file.full_text, "ληξη-σχολικη.mp3")
        self.assertEqual(line.file.property("default"), "false")
        self.assertTrue(line.reset.isEnabled())
        self.chosen[0] = long_mp3(self.root, 3, "ληξη-μεγαλη.mp3")
        line.change.click()
        self.assertFalse(line.error.isHidden())
        self.assertIn("Κρατήθηκε ο προηγούμενος", line.error.text())
        self.assertEqual(line.file.full_text, "ληξη-σχολικη.mp3")
        line.reset.click()
        self.assertTrue(line.error.isHidden())
        self.assertEqual(line.file.full_text, "Προκαθορισμένος · Ντον-ντιν")
        self.assertFalse(line.reset.isEnabled())

    def test_play_shows_stop_and_progress_then_returns(self):
        line = self.panel.lines["start"]
        line.play.click()
        self.assertEqual(self.player.path, ds.default_path("start"))
        self.assertEqual(line.play.text(), sv.TEXT_STOP)
        self.assertFalse(line.progress.isHidden())
        self.assertTrue(line.dist.isHidden())
        self.player.value = 0.5
        self.panel._tick()
        self.assertEqual(line.progress.value(), 500)
        # Άλλη ακρόαση σταματά την πρώτη.
        self.panel.lines["alarm"].play.click()
        self.assertEqual(line.play.text(), sv.TEXT_PLAY)
        self.assertEqual(self.player.path, ds.default_path("alarm"))
        self.player.value = None          # τέλος αρχείου
        self.panel._tick()
        self.assertEqual(self.panel.lines["alarm"].play.text(), sv.TEXT_PLAY)
        self.assertIsNone(self.panel.playing_role)

    def test_local_option_checkbox_saves(self):
        self.assertIsNone(self.panel.local)               # χωρίς επιλογή στο μοντέλο: καμία γραμμή
        saved = []
        self.model.local = sv.LocalOption(True, saved.append)
        panel = SoundsPanel(self.model, player=self.player)
        self.addCleanup(panel.deleteLater)
        self.assertEqual(panel.local.text(), sv.TEXT_LOCAL)
        self.assertTrue(panel.local.isChecked())
        panel.local.click()
        self.assertEqual(saved, [False])
        self.assertFalse(self.model.local.value)

    def test_local_option_persists_in_gui_settings(self):
        from director.qt_gui import load_layout_settings, save_layout_settings
        path = self.root / "director-gui.json"
        self.assertNotIn("sounds_local", load_layout_settings(path))
        save_layout_settings(path, {"ui_scale": 100})
        save_layout_settings(path, {"sounds_local": False})
        self.assertEqual(load_layout_settings(path), {"ui_scale": 100, "sounds_local": False})

    def test_play_without_output_shows_error(self):
        self.panel.player = FakePlayer(fail="Δεν βρέθηκε έξοδος ήχου: none")
        self.panel.lines["alarm"].play.click()
        self.assertIn("Δεν βρέθηκε έξοδος ήχου", self.panel.lines["alarm"].error.text())
        self.assertEqual(self.panel.lines["alarm"].play.text(), sv.TEXT_PLAY)

    def test_settings_page_has_sounds_tab_after_appearance(self):
        from director.qt_maintenance import TAB_SOUNDS, SettingsPage
        from tests.test_maintenance import Manager
        manager = Manager(self.root / "manager")
        page = SettingsPage(manager.model,
                            layout_settings=self.root / "gui.json", sounds=self.model,
                            sounds_options={"player": FakePlayer()})
        self.addCleanup(page.deleteLater)
        self.assertEqual(page.tab_names, ["Εμφάνιση", TAB_SOUNDS, "Συντήρηση", "Πληροφορίες"])
        page.show_tab(TAB_SOUNDS)
        self.assertIs(page.stack.currentWidget(), page.sounds_scroll)


if __name__ == "__main__":
    unittest.main()
