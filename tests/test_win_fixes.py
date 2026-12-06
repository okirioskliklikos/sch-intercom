"""Διορθώσεις από τη δοκιμή Win10/Win11 (4/12/2026): εικονίδιο installer, AppUserModelID,
«Ρυθμίσεις» στον Client, έντονες τιμές/κείμενο, άδεια αίθουσα μετά από ανάκληση."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from unittest import TestCase, skipUnless

from shared.ui.offscreen import use_offscreen

use_offscreen()

from client import status as st  # noqa: E402
from director.broadcast import AudioBroadcaster  # noqa: E402
from director.gui import room_states  # noqa: E402
from shared.ui import app_id, ico  # noqa: E402
from tools import build_release as br  # noqa: E402

CLIENT = "11111111-1111-4111-8111-111111111111"


class IconTests(TestCase):
    def test_ico_has_all_sizes_as_png(self):
        with tempfile.TemporaryDirectory() as folder:
            path = br.write_icon(Path(folder) / br.ICON_NAME, report=lambda _line: None)
            self.assertIsNotNone(path)
            sizes = ico.read_sizes(path.read_bytes())
        self.assertEqual(sizes, list(ico.SIZES))
        for needed in (16, 32, 48, 256):
            self.assertIn(needed, sizes)

    def test_ico_is_readable_by_qt(self):
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtGui import QImageReader
        with tempfile.TemporaryDirectory() as folder:
            data = ico.write_ico(Path(folder) / "a.ico").read_bytes()
        # Από τη μνήμη: στα Windows ανοιχτό αρχείο δεν σβήνεται (WinError 32).
        buffer = QBuffer()
        buffer.setData(QByteArray(data))
        buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        reader = QImageReader(buffer, b"ico")
        self.assertEqual(reader.imageCount(), len(ico.SIZES))
        buffer.close()

    def test_bad_ico_rejected(self):
        with self.assertRaises(ValueError):
            ico.read_sizes(b"\x00\x00\x02\x00\x00\x00")

    def test_iss_uses_icon_for_setup_and_apps_list(self):
        text = br.ISS.read_bytes().decode("utf-8-sig")
        for needed in (r"SetupIconFile={#SourceDir}\app.ico", r"UninstallDisplayIcon={app}\app.ico",
                       r'Source: "{#SourceDir}\app.ico"; DestDir: "{app}"'):
            self.assertIn(needed, text)


class AppIdTests(TestCase):
    @skipUnless(sys.platform == "win32", "μόνο Windows")
    def test_windows_sets_app_id(self):
        self.assertTrue(app_id.set_app_id(app_id.MANAGER))
        self.assertEqual(app_id.current_app_id(), app_id.MANAGER)

    @skipUnless(sys.platform != "win32", "εκτός Windows")
    def test_noop_elsewhere(self):
        self.assertFalse(app_id.set_app_id(app_id.CLIENT))
        self.assertIsNone(app_id.current_app_id())

    def test_ids(self):
        self.assertEqual(app_id.MANAGER, "SchoolIntercom.Manager")
        self.assertEqual(app_id.CLIENT, "SchoolIntercom.Client")


class ClientSettingsTabTests(TestCase):
    @classmethod
    def setUpClass(cls):
        from client.qt_client import setup_application
        cls.app = setup_application()

    def test_menu_tab_and_semibold_values(self):
        from PySide6.QtGui import QFont
        from client.qt_client import NAV_ICONS, VALUE_WEIGHT, ClientTray, TABS
        folder = Path(tempfile.mkdtemp())
        status = st.ClientStatus(room="C2627-Γ1", name="Board1")
        history = st.History(folder / st.HISTORY_FILE).load()
        tray = ClientTray(status, history, tray_available=True)
        self.addCleanup(tray.window.deleteLater)
        status.set_state(st.CONNECTED)
        self.app.processEvents()
        # «Πληροφορίες» (άδειες/λογισμικό τρίτων) τρίτη, 6/12/2026· όχι στο μενού του tray.
        self.assertEqual(TABS, ("Ιστορικό", "Ρυθμίσεις", "Πληροφορίες"))
        self.assertEqual(NAV_ICONS, ("logs", "settings", "info"))
        self.assertEqual(VALUE_WEIGHT, 500)      # «λιγότερο έντονα» από 600 (4/12/2026)
        texts = [a.text() for a in tray.menu.actions() if not a.isSeparator()]
        self.assertEqual(texts[-2:], ["Ιστορικό…", "Ρυθμίσεις…"])
        self.assertNotIn("Πληροφορίες", " ".join(texts))
        tray.window.show_tab("Ρυθμίσεις")
        self.assertEqual(tray.window.dump()["page_title"], "Ρυθμίσεις")
        labels = [pair for pair in tray.window.info.labels if pair[0].isVisibleTo(tray.window)]
        self.assertTrue(labels)
        for label, value, _button in labels:
            label.ensurePolished()
            value.ensurePolished()
            self.assertEqual(value.font().weight(), QFont.Weight(VALUE_WEIGHT), label.text())
            self.assertEqual(label.font().weight(), QFont.Weight.Normal, label.text())
            if "mono" not in value.styleSheet() and "font-family" not in value.styleSheet():
                self.assertAlmostEqual(value.font().pointSizeF(), label.font().pointSizeF())


class ForgetClientTests(TestCase):
    def test_forget_removes_offline_room(self):
        broadcaster = AudioBroadcaster(on_event=lambda _line: None)
        broadcaster._offline[CLIENT] = ("C2627-Γ1", 0.0)
        self.assertEqual(room_states(broadcaster.status_snapshot()), [("C2627-Γ1", False)])
        broadcaster.forget_client(CLIENT)
        self.assertEqual(room_states(broadcaster.status_snapshot()), [])
        broadcaster.forget_client(CLIENT)        # δεύτερη φορά: τίποτα
        broadcaster.close()

    def test_revoke_and_import_use_forget(self):
        source = (Path(__file__).resolve().parents[1] / "director" / "main.py").read_text(
            encoding="utf-8")
        self.assertEqual(source.count("broadcaster.forget_client(client_id)"), 2)


if __name__ == "__main__":  # pragma: no cover
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import unittest
    unittest.main()
