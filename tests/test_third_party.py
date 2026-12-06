"""Εικονίδια/λογισμικό τρίτων, τίτλος του παραθύρου ανακοίνωσης και «Πληροφορίες» (6/12/2026)."""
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


#: Παράδειγμα λίστας με εικονίδια Flaticon (όπως ήταν πριν αφαιρεθεί το εικονίδιο, 6/12/2026):
#: ο μηχανισμός μένει έτοιμος για τα επόμενα εικονίδια.
SAMPLE_ICONS = [
    {"file": "info.png", "used_in": "Client: παράθυρο ανακοίνωσης", "apps": ["client"],
     "source": "Flaticon", "source_url": "https://www.flaticon.com", "author": "Magnific",
     "pack": "GDPR", "license": "flaticon",
     "attribution": "Info icons created by Magnific - Flaticon",
     "attribution_url": "https://www.flaticon.com/free-icons/info"},
    {"file": "flaticon.png", "used_in": "λογότυπο Flaticon", "apps": ["client", "director"],
     "logo_of": "Flaticon", "source": "Flaticon", "source_url": "https://www.flaticon.com",
     "author": "Magnific", "license": "flaticon",
     "attribution": "Rebranding icons created by Magnific - Flaticon",
     "attribution_url": "https://www.flaticon.com/free-icons/rebranding"}]
SAMPLE_LICENSE = ("Flaticon License\n\nΑναφορές:\n{attributions}\n")


class SampleIcons:
    """Λίστα με τα SAMPLE_ICONS, φάκελος εικονιδίων και κείμενο άδειας Flaticon σε temp."""

    def setUp(self):
        super().setUp()
        temp = Path(tempfile.mkdtemp())
        icons, licenses = temp / "icons", temp / "licenses"
        icons.mkdir()
        licenses.mkdir()
        for entry in SAMPLE_ICONS:
            (icons / entry["file"]).write_bytes(b"x")
        for path in tp.LICENSES_DIR.iterdir():
            (licenses / path.name).write_bytes(path.read_bytes())
        (licenses / "flaticon.txt").write_text(SAMPLE_LICENSE, encoding="utf-8")
        data = json.loads(tp.DATA.read_text(encoding="utf-8"))
        data["icons"] = [dict(entry) for entry in SAMPLE_ICONS]
        data["licenses"] = {"flaticon": {"name": "Flaticon License",
                                         "summary": "δωρεάν χρήση με αναφορά",
                                         "texts": ["flaticon.txt"]}}
        self.sample = data
        for patch in (mock.patch.object(tp, "data", lambda: data),
                      mock.patch.object(tp, "ICONS_DIR", icons),
                      mock.patch.object(tp, "LICENSES_DIR", licenses)):
            patch.start()
            self.addCleanup(patch.stop)
        self.icons_dir = icons


class ListTests(unittest.TestCase):
    def test_list_and_files_agree(self):
        self.assertEqual(tp.problems(), [])

    def test_no_third_party_icons_today(self):
        """Το εικονίδιο «info» αφαιρέθηκε (απόφαση χρήστη 6/12/2026) μαζί με τις αναφορές του."""
        self.assertEqual(tp.icons(), [])
        self.assertEqual(tp.data()["licenses"], {})
        self.assertEqual(tp.icon_groups(tp.CLIENT), [])
        self.assertEqual(tp.icon_groups(tp.DIRECTOR), [])
        self.assertFalse(any(path.name == "flaticon.txt" for path in tp.LICENSES_DIR.iterdir()))
        self.assertNotIn("Flaticon", tp.third_party_txt(tp.CLIENT))
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("Flaticon", readme)
        self.assertNotIn("### Εικονίδια", readme)

    def test_readme_section_is_current(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertEqual(tp.update_readme(readme), readme,
                         "τρέξτε: python -m shared.third_party --readme")

    def test_third_party_txt_has_software_and_full_texts(self):
        text = tp.third_party_txt(tp.CLIENT)
        self.assertNotIn("ΕΙΚΟΝΙΔΙΑ", text)
        self.assertIn("Qt / PySide6 · Shiboken6 — LGPL v3", text)
        self.assertIn("GNU LESSER GENERAL PUBLIC LICENSE", text)
        self.assertIn("GNU GENERAL PUBLIC LICENSE", text)

    def test_software_per_app(self):
        client = {entry["name"] for entry in tp.software(tp.CLIENT)}
        manager = {entry["name"] for entry in tp.software(tp.DIRECTOR)}
        self.assertIn("pycaw (Windows)", client)
        self.assertNotIn("pycaw (Windows)", manager)
        self.assertTrue({"Python", "Qt / PySide6 · Shiboken6", "NumPy"} <= manager)

    def test_link_text_is_host_only(self):
        self.assertEqual(tp.link_text("https://www.qt.io"), "qt.io")
        self.assertEqual(tp.link_text("https://github.com/AndreMiras/pycaw"), "github.com")

    def test_release_copies_list_and_licenses(self):
        from tools import build_release as br
        files = {path.as_posix() for path in br.code_files()}
        self.assertIn("shared/third_party.json", files)
        self.assertIn("shared/licenses/LGPL-3.0.txt", files)
        with tempfile.TemporaryDirectory() as temp:
            target = br.write_third_party(Path(temp) / br.THIRD_PARTY_NAME)
            self.assertIn("GNU LESSER GENERAL PUBLIC LICENSE",
                          target.read_text(encoding="utf-8"))

    def test_pyproject_ships_resources(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('"assets/third_party/*.png"', text)
        self.assertIn('"third_party.json", "licenses/*.txt"', text)


class SampleListTests(SampleIcons, unittest.TestCase):
    """Ο μηχανισμός για τα επόμενα εικονίδια, με παράδειγμα δύο εικονιδίων Flaticon."""

    def test_sample_agrees(self):
        self.assertEqual(tp.problems(), [])

    def test_problems_catch_unlisted_icon_and_missing_file(self):
        (self.icons_dir / "new.png").write_bytes(b"x")         # χωρίς εγγραφή
        (self.icons_dir / "flaticon.png").unlink()
        found = tp.problems()
        self.assertIn("εικονίδιο χωρίς εγγραφή: new.png", found)
        self.assertIn("εγγραφή χωρίς αρχείο: flaticon.png", found)

    def test_unused_license_text_is_a_problem(self):
        self.sample["licenses"] = {}
        self.sample["icons"] = []
        for entry in SAMPLE_ICONS:
            (self.icons_dir / entry["file"]).unlink()
        self.assertIn("κείμενο άδειας που δεν χρησιμοποιείται: flaticon.txt", tp.problems())

    def test_removed_icon_drops_author_line(self):
        """Αφαίρεση του τελευταίου εικονιδίου ενός δημιουργού → φεύγει και η γραμμή του."""
        self.sample["icons"] = [e for e in self.sample["icons"] if e["file"] != "info.png"]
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
        self.assertEqual(tp.icon_groups(tp.DIRECTOR), [])   # μόνο λογότυπο → χωρίς κάρτα

    def test_exact_attributions_in_readme_and_txt(self):
        self.assertIn('<a href="https://www.flaticon.com/free-icons/info" title="info icons">'
                      'Info icons created by Magnific - Flaticon</a>', tp.readme_section())
        self.assertIn("### Εικονίδια", tp.readme_section())
        text = tp.third_party_txt(tp.CLIENT)
        self.assertIn("Info icons created by Magnific - Flaticon: "
                      "https://www.flaticon.com/free-icons/info", text)
        self.assertIn("- Info icons created by Magnific - Flaticon "
                      "(https://www.flaticon.com/free-icons/info)", text)   # flaticon.txt
        self.assertNotIn("{attributions}", text)
        self.assertEqual(tp.license_entries(tp.CLIENT)[-1]["name"], "Flaticon License")


try:
    from shared.ui.offscreen import use_offscreen
    use_offscreen()
    from PySide6.QtWidgets import QApplication  # noqa: F401
    QT_ERROR = None
except ImportError as exc:  # pragma: no cover
    QT_ERROR = str(exc)


@unittest.skipIf(QT_ERROR is not None, f"PySide6 μη διαθέσιμο: {QT_ERROR}")
class PopupHeadingTests(unittest.TestCase):
    """Τίτλος «Ανακοίνωση» σε όλες τις ανακοινώσεις, χωρίς εικονίδιο (απόφαση χρήστη 6/12/2026)."""

    @classmethod
    def setUpClass(cls):
        from client.qt_client import setup_application
        cls.app = setup_application()

    def popup(self, scale: float = 1.0):
        from client.qt_popup import AnnouncementPopup
        from tests.test_popup import Clock
        clock = Clock()
        presence = pp.Presence(clock=clock)
        popup = AnnouncementPopup(pp.Taps(clock=clock),
                                  pp.AnimationChoice({"animation": "simple"}), presence,
                                  scale=scale, clock=clock, rng=random.Random(5),
                                  gl=lambda: None)
        self.addCleanup(popup.deleteLater)
        presence.set_active(True)
        return popup, presence, clock

    def check_with_text(self, popup, short: bool):
        dump = popup.dump()
        hx, hy, hwidth, hheight = dump["heading"]
        tx, ty, twidth, theight = dump["text_rect"]
        area = popup.separator_x() + 1
        self.assertLessEqual(abs((hx + hwidth / 2) - (area + popup.width()) / 2), 1)
        self.assertEqual(hy, popup.px(pp.TEXT_PAD[0]))
        self.assertEqual(tx + twidth, popup.width() - popup.px(pp.TEXT_PAD[1]))  # όλο το πλάτος
        first = hy + hheight + popup.px(pp.HEADING_GAP)
        self.assertGreaterEqual(ty, first)
        if short:                              # κέντρο κειμένου = κέντρο κύκλου
            needed = popup.text_label.heightForWidth(twidth)
            self.assertLessEqual(abs(ty + needed / 2 - popup.center_y()), 1)
            self.assertEqual(popup.center_y(), popup.px(pp.CENTER_Y))
        else:                                  # μεγάλο κείμενο: αμέσως κάτω από τον τίτλο
            self.assertEqual(ty, first)

    def check_solo(self, popup):
        dump = popup.dump()
        hx, hy, hwidth, _ = dump["heading"]
        self.assertIsNone(dump["text_rect"])
        self.assertLessEqual(abs(hx + hwidth / 2 - popup.width() / 2), 1)
        self.assertEqual(hy, popup.px(pp.HEADING_TOP_SOLO))
        self.assertEqual(popup.center_y(), popup.px(pp.CENTER_Y_SOLO))
        self.assertEqual(popup.caption_y(), popup.px(pp.CAPTION_Y_SOLO))

    def test_heading_text_and_no_icon(self):
        popup, _, _ = self.popup()
        popup.begin({"id": "a", "mode": "with", "text": "Καλημέρα"})
        self.assertEqual(popup.heading.text(), "Ανακοίνωση")
        self.assertFalse(hasattr(popup, "info_icon"))
        self.assertNotIn("info_icon", popup.dump())
        self.check_with_text(popup, short=True)
        popup.finish()

    def test_long_text_starts_under_heading_at_100_and_90(self):
        for scale in (1.0, 0.9):
            with self.subTest(scale=scale):
                popup, _, _ = self.popup(scale)
                popup.begin({"id": "a", "mode": "with", "text": "Γραμμή κειμένου.\n" * 60})
                self.check_with_text(popup, short=False)
                popup.finish()

    def test_without_text_heading_centred_and_circle_lower(self):
        popup, _, _ = self.popup()
        popup.begin(None)
        self.check_solo(popup)
        rect = popup.stage_rect()
        self.assertEqual(rect.y() + rect.height() // 2, popup.px(pp.CENTER_Y_SOLO))
        popup.finish()

    def test_end_mode_is_solo_until_the_end(self):
        popup, presence, clock = self.popup()
        popup.begin({"id": "a", "mode": "end", "text": "Στο τέλος"})
        self.check_solo(popup)
        presence.set_active(False)
        popup.tick()
        clock.now += 2
        popup.tick()
        self.assertTrue(popup.ended)
        self.check_with_text(popup, short=True)
        popup.finish()

    def test_heading_font_follows_app_not_screen(self):
        from PySide6.QtWidgets import QApplication
        popup, _, _ = self.popup()
        popup.begin(None)
        expected = QApplication.font().pointSizeF() * pp.HEADING_FONT
        self.assertIn(f"font-size: {expected:.1f}pt", popup.heading.styleSheet())
        height = popup.heading.height()
        popup.scale = 1.6                     # σαν μεγάλη οθόνη: το παράθυρο μεγαλώνει
        popup._apply_layout()
        self.assertEqual(popup.heading.height(), height)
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
        self.assertEqual(about["icons"], [])                  # κανένα εικονίδιο τρίτων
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
        self.assertNotIn("Flaticon License", names)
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


@unittest.skipIf(QT_ERROR is not None, f"PySide6 μη διαθέσιμο: {QT_ERROR}")
class AboutPageSampleTests(SampleIcons, unittest.TestCase):
    """Με εικονίδια στη λίστα, η κάρτα «Εικονίδια» εμφανίζεται (μία γραμμή ανά δημιουργό)."""

    @classmethod
    def setUpClass(cls):
        from client.qt_client import setup_application
        cls.app = setup_application()

    def test_icons_card_appears_with_icons(self):
        from client.qt_client import px
        from shared.ui.about import AboutPanel
        panel = AboutPanel(tp.CLIENT, px, version="1.0.6")
        self.addCleanup(panel.deleteLater)
        self.assertEqual([row["title"] for row in panel.dump()["icons"]],
                         ["Icons created by Magnific - Flaticon"])
        manager = AboutPanel(tp.DIRECTOR, px, version="1.0.6")
        self.addCleanup(manager.deleteLater)
        self.assertEqual(manager.dump()["icons"], [])


if __name__ == "__main__":
    unittest.main()
