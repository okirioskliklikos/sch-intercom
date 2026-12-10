"""Σειρά αιθουσών (director/room_order.py + σελίδα «Αίθουσες», mockup seira-aithouson v1).

Η σειρά ορίζεται μόνο στη σελίδα «Αίθουσες» και ισχύει σε Κεντρική, Καταγραφές, Σενάρια.
"""
import json
import tempfile
import unittest
from pathlib import Path

from shared.ui.offscreen import use_offscreen
use_offscreen()

from director import room_order
from director.room_order import RoomOrderStore, auto_order, merge
from tests.test_security_page import QT_ERROR, SecurityFixture

YEAR = "2627"


class ActiveStoreMixin:
    """Κάθε δοκιμή με δική της ενεργή σειρά· επαναφορά στο τέλος."""

    def use_store(self, path=None) -> RoomOrderStore:
        previous = room_order.active()
        self.addCleanup(room_order.activate, previous)
        store = RoomOrderStore(path)
        room_order.activate(store)
        return store


class AutoOrderTests(unittest.TestCase):
    def test_sections_first_with_natural_numbers_then_others_alphabetically(self):
        rooms = ["Γραμματεία", "C2627-Γ10", "C2627-Γ2", "C2627-Στ1", "C2627-Α1", "Βιβλιοθήκη",
                 "Αίθουσα Μουσικής", "Εργαστήριο 10", "Εργαστήριο 2", "C2627-Ε1", "C2627-Δ1",
                 "C2627-Β1"]
        self.assertEqual(auto_order(rooms, YEAR), [
            "C2627-Α1", "C2627-Β1", "C2627-Γ2", "C2627-Γ10", "C2627-Δ1", "C2627-Ε1",
            "C2627-Στ1", "Αίθουσα Μουσικής", "Βιβλιοθήκη", "Γραμματεία", "Εργαστήριο 2",
            "Εργαστήριο 10"])

    def test_previous_year_follows_same_section_of_current_year(self):
        rooms = ["C2526-Γ1", "C2627-Γ2", "C2627-Γ1", "C2425-Γ1"]
        self.assertEqual(auto_order(rooms, YEAR),
                         ["C2627-Γ1", "C2526-Γ1", "C2425-Γ1", "C2627-Γ2"])

    def test_accents_case_and_latin_lookalikes(self):
        self.assertEqual(auto_order(["ΣΤ2", "στ1", "A1", "Ε3"], YEAR), ["A1", "Ε3", "στ1", "ΣΤ2"])
        # «Άλφα» με τόνο δεν πάει μετά το «Αω» επειδή το ά έχει άλλο κωδικό Unicode.
        self.assertEqual(auto_order(["Αω", "Άλφα"], YEAR), ["Άλφα", "Αω"])

    def test_words_starting_with_section_letter_are_not_sections(self):
        self.assertEqual(auto_order(["Βιβλιοθήκη", "Γ1", "Εργαστήριο"], YEAR),
                         ["Γ1", "Βιβλιοθήκη", "Εργαστήριο"])


class MergeTests(unittest.TestCase):
    ROOMS = ["C2627-Α1", "C2627-Β1", "C2627-Γ1", "Γραμματεία", "Βιβλιοθήκη"]

    def test_no_manual_is_auto(self):
        self.assertEqual(merge(self.ROOMS, None, YEAR), auto_order(self.ROOMS, YEAR))

    def test_new_room_goes_to_its_auto_position_not_the_end(self):
        manual = ["Γραμματεία", "C2627-Α1", "C2627-Γ1", "Βιβλιοθήκη"]
        # Το Β1 είναι νέο: στην αυτόματη σειρά ακολουθεί το Α1.
        self.assertEqual(merge(self.ROOMS, manual, YEAR),
                         ["Γραμματεία", "C2627-Α1", "C2627-Β1", "C2627-Γ1", "Βιβλιοθήκη"])

    def test_new_first_room_and_missing_names(self):
        manual = ["Γραμματεία", "C2627-Β1", "Παλιά αίθουσα"]
        self.assertEqual(merge(["C2627-Α1", "C2627-Β1", "Γραμματεία"], manual, YEAR),
                         ["C2627-Α1", "Γραμματεία", "C2627-Β1"])


class StoreTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "room-order.json"

    def test_save_load_and_auto_equal_deletes_file(self):
        store = RoomOrderStore(self.path)
        rooms = ["C2627-Α1", "C2627-Β1", "Γραμματεία"]
        store.save(["Γραμματεία", "C2627-Α1", "C2627-Β1"], rooms)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["rooms"],
                         ["Γραμματεία", "C2627-Α1", "C2627-Β1"])
        self.assertEqual(RoomOrderStore(self.path).sort(rooms),
                         ["Γραμματεία", "C2627-Α1", "C2627-Β1"])
        self.assertTrue(store.is_manual(rooms))
        store.save(auto_order(rooms), rooms)
        self.assertFalse(self.path.exists())
        self.assertFalse(store.is_manual(rooms))

    def test_rename_keeps_position_and_merge_keeps_target_position(self):
        store = RoomOrderStore(self.path)
        store.save(["Γραμματεία", "C2526-Α1", "C2526-Β1", "C2526-Γ1"])
        store.rename("C2526-Α1", "C2627-Α1")
        self.assertEqual(store.manual, ["Γραμματεία", "C2627-Α1", "C2526-Β1", "C2526-Γ1"])
        store.rename("Γραμματεία", "C2526-Γ1")       # συγχώνευση στο Γ1
        self.assertEqual(RoomOrderStore(self.path).manual, ["C2627-Α1", "C2526-Β1", "C2526-Γ1"])

    def test_corrupt_file_means_auto(self):
        self.path.write_text("{oops", encoding="utf-8")
        self.assertIsNone(RoomOrderStore(self.path).manual)


class OrderEverywhereTests(ActiveStoreMixin, unittest.TestCase):
    """Η ίδια σειρά σε Κεντρική, Καταγραφές, Σενάρια, ειδοποιήσεις."""

    def setUp(self):
        self.use_store().save(["Γραμματεία", "C2627-Β1", "C2627-Α1"])

    def test_home_room_list(self):
        from director.gui import summarize_rooms
        status = [("a", "C2627-Α1", True, 0), ("b", "C2627-Β1", False, 9),
                  ("c", "Γραμματεία", True, 0), ("d", "C2627-Β1", True, 0)]
        self.assertEqual(summarize_rooms(status),
                         [("Γραμματεία", 1, 0), ("C2627-Β1", 1, 1), ("C2627-Α1", 1, 0)])

    def test_logs_rooms_line(self):
        from director.announcement_log import rooms_text
        self.assertEqual(rooms_text({"rooms": ["C2627-Α1", "C2627-Β1", "Γραμματεία"]}),
                         "Γραμματεία, C2627-Β1, C2627-Α1")

    def test_scenarios_recipients(self):
        from director import scenarios_view
        self.assertEqual(scenarios_view._ordered(["C2627-Α1", "Γραμματεία"]),
                         ["Γραμματεία", "C2627-Α1"])
        self.assertIsNone(scenarios_view._ordered(None))
        self.assertEqual(scenarios_view.missing_text(["C2627-Α1", "Γραμματεία"]),
                         "Λείπουν αρχεία στις αίθουσες Γραμματεία, C2627-Α1")

    def test_full_notice(self):
        from director.notices import full_html
        text = full_html([("1", "C2627-Α1", "PC"), ("2", "Γραμματεία", "PC1")], 70)
        self.assertLess(text.index("Γραμματεία"), text.index("C2627-Α1"))


class BackupSectionTests(unittest.TestCase):
    def test_room_order_is_an_optional_json_backup_file(self):
        from director import backup
        self.assertEqual(backup.FILES["room_order"], room_order.ORDER_FILE)
        self.assertIn("room_order", backup.JSON_SECTIONS)
        self.assertIn("room_order", backup.SECTION_NAMES)


@unittest.skipIf(QT_ERROR, f"PySide6 μη διαθέσιμο: {QT_ERROR}")
class RoomsPageOrderTests(ActiveStoreMixin, SecurityFixture, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from director.qt_gui import create_application
        cls.app = create_application()

    def setUp(self):
        super().setUp()
        from director.qt_security import RoomsPage
        self.store = self.use_store(self.root / "room-order.json")
        for index, room in enumerate(("C2627-Β1", "Γραμματεία", "C2627-Α1", "C2627-Γ1")):
            client_id = self.submit(room=room, name="PC", device=f"d{index}")
            self.model.trust.registry  # noqa: B018 (εγγραφή με κωδικό = εγκεκριμένος)
            self.broadcaster.online[client_id] = (room, 0.1)
        self.asked = []
        self.page = RoomsPage(self.model, clock=self.clock, ask_text=self.ask,
                              confirm=lambda *_a: True, warn=self.fail)
        self.page.resize(1100, 800)
        self.page.show()
        self.page.refresh()
        self.addCleanup(self.page.deleteLater)

    def ask(self, title, label, value):
        self.asked.append(title)
        return self.answers.pop(0)

    def cards(self):
        return list(self.page.room_cards)

    def test_cards_follow_auto_order_and_button_opens_order_mode(self):
        self.assertEqual(self.cards(), ["C2627-Α1", "C2627-Β1", "C2627-Γ1", "Γραμματεία"])
        self.assertTrue(self.page.order_button.isVisible())
        self.page.order_button.click()
        view = self.page.order_view
        self.assertTrue(self.page.ordering)
        self.assertFalse(self.page.scroll.isVisible())
        self.assertEqual(view.order, ["C2627-Α1", "C2627-Β1", "C2627-Γ1", "Γραμματεία"])
        self.assertEqual(view.mode.text(), "Αυτόματη")
        self.assertFalse(view.save_button.isEnabled())
        self.assertFalse(view.auto_button.isEnabled())
        self.assertFalse(view.rows["C2627-Α1"].up.isEnabled())
        self.assertFalse(view.rows["Γραμματεία"].down.isEnabled())
        self.assertEqual(view.rows["C2627-Α1"].count.text(), "1 υπολογιστής")

    def test_arrows_save_and_order_applies_to_cards(self):
        self.page.open_order()
        view = self.page.order_view
        view.rows["Γραμματεία"].up.click()
        view.rows["Γραμματεία"].up.click()
        self.assertEqual(view.order, ["C2627-Α1", "Γραμματεία", "C2627-Β1", "C2627-Γ1"])
        self.assertEqual(view.mode.text(), "Χειροκίνητη")
        self.assertEqual(view.rows["Γραμματεία"].property("moved"), "true")
        self.assertEqual(view.rows["Γραμματεία"].number.text(), "2.")
        self.assertTrue(view.save_button.isEnabled())
        view.save_button.click()
        self.assertFalse(self.page.ordering)
        self.assertEqual(self.cards(), ["C2627-Α1", "Γραμματεία", "C2627-Β1", "C2627-Γ1"])
        self.assertEqual(json.loads((self.root / "room-order.json").read_text("utf-8"))["rooms"],
                         ["C2627-Α1", "Γραμματεία", "C2627-Β1", "C2627-Γ1"])

    def test_cancel_discards_and_auto_button_resets(self):
        self.store.save(["Γραμματεία", "C2627-Α1", "C2627-Β1", "C2627-Γ1"])
        self.page.refresh()
        self.page.open_order()
        view = self.page.order_view
        self.assertEqual(view.mode.text(), "Χειροκίνητη")
        view.rows["C2627-Γ1"].up.click()
        view.cancel_button.click()
        self.assertEqual(self.cards(), ["Γραμματεία", "C2627-Α1", "C2627-Β1", "C2627-Γ1"])
        self.page.open_order()
        self.assertEqual(view.order, ["Γραμματεία", "C2627-Α1", "C2627-Β1", "C2627-Γ1"])
        view.auto_button.click()
        self.assertEqual(view.mode.text(), "Αυτόματη")
        view.save_button.click()
        self.assertFalse((self.root / "room-order.json").exists())
        self.assertEqual(self.cards(), ["C2627-Α1", "C2627-Β1", "C2627-Γ1", "Γραμματεία"])

    def test_drag_lifts_row_and_moves_empty_placeholder(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QApplication
        self.page.open_order()
        view = self.page.order_view
        QApplication.processEvents()
        row = view.rows["Γραμματεία"]
        view.drag_start("Γραμματεία")
        # Η γραμμή φεύγει από τη στήλη· στη θέση της ένα άδειο ορθογώνιο.
        layout = view.column_layout
        self.assertEqual(layout.indexOf(row), -1)
        self.assertEqual(layout.indexOf(view.placeholder), 3)
        self.assertEqual(view.placeholder.objectName(), "orderGhost")
        self.assertEqual(row.property("lifted"), "true")
        view.drag_to("Γραμματεία", view.column.mapToGlobal(QPoint(10, 2)))
        self.assertEqual(layout.indexOf(view.placeholder), 0)
        self.assertLess(row.y(), 10)
        self.assertEqual(view.order[0], "C2627-Α1")      # αλλάζει μόνο στο άφημα
        view.drag_end("Γραμματεία")
        self.assertEqual(view.order[0], "Γραμματεία")
        self.assertIsNone(view.placeholder)
        self.assertEqual(layout.indexOf(row), 0)
        self.assertEqual(row.property("lifted"), "false")
        self.assertEqual(row.property("moved"), "true")

    def test_refresh_during_drag_keeps_dragged_row(self):
        self.page.open_order()
        view = self.page.order_view
        view.drag_start("Γραμματεία")
        row = view.rows["Γραμματεία"]
        self.page.refresh()
        self.assertIs(view.rows["Γραμματεία"], row)
        view.cancel_button.click()
        self.assertIsNone(view.placeholder)

    def test_home_lists_registry_rooms_like_rooms_page(self):
        from director.gui import room_states
        states = room_states([("x", "C2627-Β1", True, 0)], {"C2627-Α1", "C2627-Β1"})
        self.assertEqual(states, [("C2627-Α1", False), ("C2627-Β1", True)])

    def test_new_room_while_ordering_appears_in_auto_position(self):
        self.page.open_order()
        view = self.page.order_view
        view.rows["Γραμματεία"].up.click()       # Α1 Β1 Γραμματεία Γ1
        client_id = self.submit(room="C2627-Β2", name="PC", device="new")
        self.broadcaster.online[client_id] = ("C2627-Β2", 0.1)
        self.page.refresh()
        self.assertEqual(view.order,
                         ["C2627-Α1", "C2627-Β1", "C2627-Β2", "Γραμματεία", "C2627-Γ1"])

    def test_room_rename_keeps_position(self):
        self.store.save(["Γραμματεία", "C2627-Α1", "C2627-Β1", "C2627-Γ1"])
        self.answers = ["Γραφείο"]
        self.page.refresh()
        self.page.rename_room("Γραμματεία")
        self.assertEqual(self.cards(), ["Γραφείο", "C2627-Α1", "C2627-Β1", "C2627-Γ1"])

    def test_backup_role_hides_button_and_closes_mode(self):
        from director.security import RoleStatus
        self.page.open_order()
        self.page.set_role(RoleStatus("backup", False, None, (), 1, "pc"))
        self.assertFalse(self.page.ordering)
        self.assertFalse(self.page.order_button.isVisible())
        self.page.open_order()
        self.assertFalse(self.page.ordering)


if __name__ == "__main__":
    unittest.main()
