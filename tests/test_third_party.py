"""Εικονίδια/λογισμικό τρίτων, εικονίδιο ανακοίνωσης και «Πληροφορίες» (απόφαση χρήστη 6/12/2026)."""
from __future__ import annotations

import json
from pathlib import Path
import random
import tempfile
import unittest
from unittest import mock

from client import popup as pp
from shared import third_party as tp

ROOT = Path(__file__).resolve().parents[1]


class ListTests(unittest.TestCase):
    def test_list_and_files_agree(self):
        self.assertEqual(tp.problems(), [])

    def test_problems_catch_unlisted_icon_and_missing_file(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "info.png").write_bytes(b"x")
            (folder / "new.png").write_bytes(b"x")            # χωρίς εγγραφή
            with mock.patch.object(tp, "ICONS_DIR", folder):
                found = tp.problems()
        self.assertIn("εικονίδιο χωρίς εγγραφή: new.png", found)
        self.assertIn("εγγραφή χωρίς αρχείο: flaticon.png", found)

    def test_removed_icon_drops_author_line(self):
        """Αφαίρεση του τελευταίου εικονιδίου ενός δημιουργού → φεύγει και η γραμμή του."""
        data = json.loads(tp.DATA.read_text(encoding="utf-8"))
        data["icons"] = [entry for entry in data["icons"] if entry["file"] != "info.png"]
        with mock.patch.object(tp, "data", lambda: data):
            self.assertEqual(tp.icon_groups(tp.CLIENT), [])     # μόνο το λογότυπο → καμία
            self.assertNotIn("Info icons", tp.third_party_txt(tp.CLIENT))
            self.assertNotIn("Info icons", tp.readme_section())

    def test_one_line_per_author_with_pack_and_logo(self):
        groups = tp.icon_groups(tp.CLIENT)
        self.assertEqual(len(groups), 1)
        group = groups[0]
        self.assertEqual(group["title"], "Icons created by Magnific - Flaticon")
        self.assertEqual(group["detail"],
                         "Πακέτο GDPR · Flaticon License, δωρεάν χρήση με αναφορά")
        self.assertEqual(group["logo"], "flaticon.png")
        self.assertEqual(group["source_url"], "https://www.flaticon.com")

    def test_manager_has_no_icons_card_yet(self):
        """Ο Manager έχει μόνο το λογότυπο: χωρίς δικό του εικονίδιο, χωρίς κάρτα."""
        self.assertEqual(tp.icon_groups(tp.DIRECTOR), [])

    def test_exact_flaticon_attributions(self):
        self.assertEqual(tp.attributions(), [
            ("Info icons created by Magnific - Flaticon",
             "https://www.flaticon.com/free-icons/info"),
            ("Rebranding icons created by Magnific - Flaticon",
             "https://www.flaticon.com/free-icons/rebranding")])

    def test_readme_section_is_current(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertEqual(tp.update_readme(readme), readme,
                         "τρέξτε: python -m shared.third_party --readme")
        self.assertIn('<a href="https://www.flaticon.com/free-icons/info" title="info icons">'
                      'Info icons created by Magnific - Flaticon</a>', readme)

    def test_third_party_txt_has_attributions_software_and_full_texts(self):
        text = tp.third_party_txt(tp.CLIENT)
        self.assertIn("Info icons created by Magnific - Flaticon: "
                      "https://www.flaticon.com/free-icons/info", text)
        self.assertIn("Qt / PySide6 · Shiboken6 — LGPL v3", text)
        self.assertIn("GNU LESSER GENERAL PUBLIC LICENSE", text)
        self.assertIn("GNU GENERAL PUBLIC LICENSE", text)
        self.assertIn("- Info icons created by Magnific - Flaticon "
                      "(https://www.flaticon.com/free-icons/info)", text)   # flaticon.txt
        self.assertNotIn("{attributions}", text)

    def test_software_per_app(self):
        client = {entry["name"] for entry in tp.software(tp.CLIENT)}
        manager = {entry["name"] for entry in tp.software(tp.DIRECTOR)}
        self.assertIn("pycaw (Windows)", client)
        self.assertNotIn("pycaw (Windows)", manager)
        self.assertTrue({"Python", "Qt / PySide6 · Shiboken6", "NumPy"} <= manager)

    def test_link_text_is_host_only(self):
        self.assertEqual(tp.link_text("https://www.qt.io"), "qt.io")
        self.assertEqual(tp.link_text("https://github.com/AndreMiras/pycaw"), "github.com")

    def test_release_copies_list_icons_and_licenses(self):
        from tools import build_release as br
        files = {path.as_posix() for path in br.code_files()}
        self.assertIn("shared/third_party.json", files)
        self.assertIn("shared/ui/assets/third_party/info.png", files)
        self.assertIn("shared/licenses/LGPL-3.0.txt", files)
        with tempfile.TemporaryDirectory() as temp:
            target = br.write_third_party(Path(temp) / br.THIRD_PARTY_NAME)
            self.assertIn("Magnific - Flaticon", target.read_text(encoding="utf-8"))

    def test_pyproject_ships_resources(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('"assets/third_party/*.png"', text)
        self.assertIn('"third_party.json", "licenses/*.txt"', text)


try:
    from shared.ui.offscreen import use_offscreen
    use_offscreen()
    from PySide6.QtWidgets import QApplication  # noqa: F401
    QT_ERROR = None
except ImportError as exc:  # pragma: no cover
    QT_ERROR = str(exc)


@unittest.skipIf(QT_ERROR is not None, f"PySide6 μη διαθέσιμο: {QT_ERROR}")
class PopupIconTests(unittest.TestCase):
    """48 px × «Κλίμακα» του Client, πάνω δεξιά, ποτέ πάνω στο κείμενο."""

    @classmethod
    def setUpClass(cls):
        from client.qt_client import setup_application
        cls.app = setup_application()

    def popup(self, scale: float):
        from client.qt_popup import AnnouncementPopup
        from tests.test_popup import Clock
        clock = Clock()
        presence = pp.Presence(clock=clock)
        popup = AnnouncementPopup(pp.Taps(clock=clock),
                                  pp.AnimationChoice({"animation": "simple"}), presence,
                                  scale=scale, clock=clock, rng=random.Random(5),
                                  gl=lambda: None)
        self.addCleanup(popup.deleteLater)
        return popup, presence, clock

    def check_layout(self, popup, scale: float):
        dump = popup.dump()
        size = round(pp.INFO_ICON_SIZE * scale)
        x, y, width, height = dump["info_icon"]
        tx, ty, twidth, _ = dump["text_rect"]
        self.assertEqual((width, height), (size, size))
        right = popup.px(pp.TEXT_PAD[1])
        self.assertEqual(x + width, popup.width() - right)      # δεξί περιθώριο κειμένου
        self.assertEqual(y, ty)                                   # πάνω άκρη κειμένου
        self.assertLessEqual(tx + twidth + round(pp.INFO_ICON_GAP * scale), x)
        self.assertFalse(popup.info_icon.pixmap().isNull())

    def test_with_text_from_start_at_100_and_90(self):
        for scale in (1.0, 0.9):
            with self.subTest(scale=scale):
                popup, presence, _ = self.popup(scale)
                presence.set_active(True)
                popup.begin({"id": "a", "mode": "with", "text": "Καλημέρα"})
                self.assertTrue(popup.info_icon.isVisibleTo(popup))
                self.check_layout(popup, scale)
                popup.finish()

    def test_icon_does_not_grow_with_screen(self):
        popup, presence, _ = self.popup(1.0)
        popup.base_scale = 1.0
        presence.set_active(True)
        popup.begin({"id": "a", "mode": "with", "text": "Καλημέρα"})
        popup.scale = 1.6                     # σαν μεγάλη οθόνη: το παράθυρο μεγαλώνει
        popup._apply_layout()
        self.assertEqual(popup.info_icon.width(), pp.INFO_ICON_SIZE)
        popup.finish()

    def test_end_mode_only_after_the_end_and_none_without_text(self):
        popup, presence, clock = self.popup(1.0)
        presence.set_active(True)
        popup.begin({"id": "a", "mode": "end", "text": "Στο τέλος"})
        self.assertFalse(popup.info_icon.isVisibleTo(popup))
        presence.set_active(False)
        popup.tick()
        clock.now += 2
        popup.tick()
        self.assertTrue(popup.ended)
        self.assertTrue(popup.info_icon.isVisibleTo(popup))
        self.check_layout(popup, 1.0)
        popup.finish()
        presence.set_active(True)
        popup.begin(None)
        self.assertFalse(popup.info_icon.isVisibleTo(popup))
        self.assertIsNone(popup.dump()["info_icon"])
        popup.finish()


@unittest.skipIf(QT_ERROR is not None, f"PySide6 μη διαθέσιμο: {QT_ERROR}")
class AboutPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from client.qt_client import setup_application
        cls.app = setup_application()

    def test_client_page_from_list(self):
        from client import status as st
        from client.qt_client import ClientTray
        folder = Path(tempfile.mkdtemp())
        status = st.ClientStatus(room="C2627-Γ1", name="Board1")
        history = st.History(folder / st.HISTORY_FILE).load()
        tray = ClientTray(status, history, tray_available=True)
        self.addCleanup(tray.window.deleteLater)
        status.update(version="1.0.6")
        status.set_state(st.CONNECTED)
        self.app.processEvents()
        tray.refresh()
        tray.window.show_tab("Πληροφορίες")
        dump = tray.window.dump()
        self.assertEqual(dump["page_title"], "Πληροφορίες")
        about = dump["about"]
        self.assertEqual(about["app"], "School Intercom Client")
        self.assertEqual(about["version"], "Έκδοση 1.0.6")
        self.assertEqual([row["title"] for row in about["icons"]],
                         ["Icons created by Magnific - Flaticon"])
        self.assertEqual(len(about["software"]), len(tp.software(tp.CLIENT)))
        texts = [a.text() for a in tray.menu.actions() if not a.isSeparator()]
        self.assertNotIn("Πληροφορίες…", texts)              # όχι στο μενού του tray

    def test_licenses_dialog_shows_full_texts_and_copies(self):
        from PySide6.QtGui import QGuiApplication
        from client.qt_client import px
        from shared.ui.about import AboutPanel
        seen = {}
        panel = AboutPanel(tp.CLIENT, px, version="1.0.6",
                           dialog_hook=lambda dialog: seen.setdefault("dialog", dialog))
        self.addCleanup(panel.deleteLater)
        dialog = panel.open_licenses()
        self.assertIs(seen["dialog"], dialog)
        names = [dialog.list.item(i).text() for i in range(dialog.list.count())]
        self.assertEqual(names[-1], "Flaticon License")
        dialog.list.setCurrentRow(names.index("Qt / PySide6 · Shiboken6"))
        text = dialog.text.toPlainText()
        self.assertIn("GNU LESSER GENERAL PUBLIC LICENSE", text)
        self.assertIn("GNU GENERAL PUBLIC LICENSE", text)
        dialog.copy_button.click()
        self.assertEqual(QGuiApplication.clipboard().text(), text)
        self.assertEqual(dialog.copy_button.text(), "Αντιγράφηκε ✓")
        dialog.deleteLater()

    def test_manager_tab_is_last_without_icons_card(self):
        from director.qt_maintenance import TAB_ABOUT, SettingsPage
        from tests.test_maintenance import Manager
        with tempfile.TemporaryDirectory() as temp:
            manager = Manager(Path(temp) / "manager")
            page = SettingsPage(manager.model, layout_settings=Path(temp) / "gui.json")
            self.addCleanup(page.deleteLater)
            self.assertEqual(page.tab_names[-1], TAB_ABOUT)
            page.show_tab(TAB_ABOUT)
            self.assertIs(page.stack.currentWidget(), page.about_scroll)
            about = page.about_panel.dump()
            self.assertEqual(about["app"], "School Intercom Manager")
            self.assertEqual(about["icons"], [])
            self.assertEqual(len(about["software"]), len(tp.software(tp.DIRECTOR)))


if __name__ == "__main__":
    unittest.main()
