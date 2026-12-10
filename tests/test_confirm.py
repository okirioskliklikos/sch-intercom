"""Επιβεβαίωση ακρόασης (docs/katagrafes.md §7.1) και κλικ στο κείμενο των Καταγραφών."""
from __future__ import annotations

import json
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest

from client import confirm as cc
from client import status as st
from director import announcement_log as al
from director.confirm import DONE, OPEN, WAITING, ConfirmRequests
from shared import confirm as sc
from shared.audio import HEADER_BYTES, MESSAGE_CONFIRM, ControlMessage, decode_confirm, \
    encode_confirm, receive_message
from shared.control import CONFIRM_ANSWER, HEARTBEAT, encode_confirm_answer, heartbeat_receiver


class MessageTests(unittest.TestCase):
    def test_ask_and_done_roundtrip(self):
        payload = sc.encode_message("ask", "a1b2c3d4e5f6")
        self.assertEqual(sc.decode_message(payload),
                         {"op": "ask", "id": "a1b2c3d4e5f6", "question": sc.QUESTION,
                          "seconds": 120})
        self.assertEqual(sc.decode_message(sc.encode_message("done", "a1b2c3d4")),
                         {"op": "done", "id": "a1b2c3d4"})
        self.assertEqual(sc.QUESTION, "Παρακαλώ, ακούσατε την τελευταία ανακοίνωση;")
        self.assertEqual(sc.TITLE, "Επιβεβαίωση ακρόασης")

    def test_frame_is_small_control_message(self):
        frame = encode_confirm("ask", "a1b2c3d4")
        left, right = socket.socketpair()
        self.addCleanup(left.close)
        self.addCleanup(right.close)
        left.sendall(frame)
        message = receive_message(right)
        self.assertIsInstance(message, ControlMessage)
        self.assertEqual(message.kind, MESSAGE_CONFIRM)
        self.assertLessEqual(len(frame) - HEADER_BYTES, sc.MAX_PAYLOAD)
        self.assertEqual(decode_confirm(message.payload)["op"], "ask")

    def test_invalid(self):
        for bad in (b"", b"{", b"[]", b'{"op":"x","id":"a1b2c3d4"}',
                    b'{"op":"done","id":"XYZ"}', b'{"op":"ask","id":"a1b2c3d4"}',
                    b'{"op":"ask","id":"a1b2c3d4","q":"x","secs":1}'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                sc.decode_message(bad)
        with self.assertRaises(ValueError):
            sc.encode_message("ask", "short")
        with self.assertRaises(ValueError):
            sc.decode_answer(b'{"id":"../../x"}')
        self.assertEqual(sc.decode_answer(sc.encode_answer("a1b2c3d4")), "a1b2c3d4")

    def test_countdown(self):
        self.assertEqual(sc.countdown(84), "1:24")
        self.assertEqual(sc.countdown(83.2), "1:24")
        self.assertEqual(sc.countdown(-3), "0:00")


class ReceiverTests(unittest.TestCase):
    def receive(self, data: bytes, *, callback=True):
        left, right = socket.socketpair()
        right.settimeout(0.2)
        self.addCleanup(right.close)
        beats, answers, result = [], [], []

        def run():
            try:
                heartbeat_receiver(right, threading.Event(), beats.append, timeout=5,
                                   on_confirm=answers.append if callback else None)
            except Exception as exc:  # noqa: BLE001
                result.append(exc)
        worker = threading.Thread(target=run)
        worker.start()
        for index in range(0, len(data), 3):
            left.sendall(data[index:index + 3])
            time.sleep(0.003)
        time.sleep(0.2)
        left.close()
        worker.join(3)
        return beats, answers, result

    def test_answer_between_heartbeats(self):
        frame = encode_confirm_answer("a1b2c3d4e5f6")
        self.assertTrue(frame.startswith(CONFIRM_ANSWER))
        beats, answers, result = self.receive(HEARTBEAT + frame + HEARTBEAT)
        self.assertEqual(answers, ["a1b2c3d4e5f6"])
        self.assertEqual(len(beats), 3)
        self.assertIsInstance(result[0], EOFError)

    def test_without_handler_is_error(self):
        _beats, answers, result = self.receive(encode_confirm_answer("a1b2c3d4"),
                                               callback=False)
        self.assertEqual(answers, [])
        self.assertIsInstance(result[0], ValueError)


class FakeBroadcaster:
    def __init__(self, clients):
        self.clients = list(clients)        # [(client_id, room)]
        self.sent: list[tuple[list[str], dict]] = []
        self.on_confirm = None

    def clients_snapshot(self):
        return list(self.clients)

    def send_to(self, ids, frame):
        self.sent.append((sorted(ids), decode_confirm(frame[HEADER_BYTES:])))
        return len(ids)


class LeavingBroadcaster(FakeBroadcaster):
    """Ένας υπολογιστής αποσυνδέεται ανάμεσα στο στιγμιότυπο και στην αποστολή."""

    def __init__(self, clients, leaving):
        super().__init__(clients)
        self.leaving = leaving

    def send_to_ids(self, ids, frame):
        self.send_to(ids, frame)
        rooms = dict(self.clients)
        return [(cid, rooms[cid]) for cid in ids if cid != self.leaving]


class ManagerTests(unittest.TestCase):
    def make(self, clients=(("c1", "Α1"), ("c2", "Α1"), ("c3", "Β1")), busy=False):
        self.now = [1_765_000_000.0]
        self.busy = [busy]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = al.AnnouncementLog(Path(tmp.name) / al.FILE,
                                      clock=lambda: self.now[0]).load()
        self.broadcaster = FakeBroadcaster(clients)
        self.events: list[str] = []
        self.confirm = ConfirmRequests(self.broadcaster, log=self.log,
                                       busy=lambda: self.busy[0], clock=lambda: self.now[0],
                                       on_event=self.events.append)
        return self.confirm

    def test_ask_answer_done_to_other_pc_and_early_finish(self):
        confirm = self.make()
        self.assertEqual(self.broadcaster.on_confirm, confirm.answer)
        view = confirm.request(["Α1", "Β1", "Γ1"])
        self.assertEqual((view["state"], view["total"], view["remaining"]), (OPEN, 2, "2:00"))
        ids, message = self.broadcaster.sent[0]
        self.assertEqual((ids, message["op"]), (["c1", "c2", "c3"], "ask"))
        ident = message["id"]
        with self.assertRaises(ValueError):
            confirm.request(["Α1"])                      # ένα αίτημα τη φορά
        self.assertTrue(confirm.answer("c1", "Α1", "Board1", ident))
        self.assertFalse(confirm.answer("c2", "Α1", "PC2", ident))   # ήδη Ναι η αίθουσα
        self.assertEqual(self.broadcaster.sent[1], (["c2"], {"op": "done", "id": ident}))
        self.assertFalse(confirm.answer("c3", "Β1", "PC", "ffffffff"))  # άλλο αίτημα
        self.now[0] += 30
        self.assertTrue(confirm.answer("c3", "Β1", "PC", ident))
        view = confirm.view()
        self.assertEqual((view["state"], view["yes"], view["total"]), (DONE, 2, 2))
        self.assertEqual(view["marks"], {"Α1": "yes", "Β1": "yes", "Γ1": "none"})
        self.assertIn("Δεν παραδόθηκε", view["tips"]["Γ1"])
        entry = self.log.entries[-1]
        self.assertEqual((entry["kind"], entry["rooms"], entry["undelivered"]),
                         (al.KIND_CONFIRM, ["Α1", "Β1"], ["Γ1"]))
        self.assertEqual(sorted(entry["answers"]), ["Α1", "Β1"])
        self.assertTrue(confirm.can_request)

    def test_room_whose_only_pc_left_counts_as_undelivered(self):
        """Εύρημα review 10/12/2026: παραλήπτες από την πραγματική αποστολή."""
        confirm = self.make()
        self.broadcaster = LeavingBroadcaster(self.broadcaster.clients, "c3")
        confirm.broadcaster = self.broadcaster
        view = confirm.request(["Α1", "Β1"])
        self.assertEqual(view["total"], 1)
        entry = self.log.entries[-1]
        self.assertEqual((entry["rooms"], entry["undelivered"]), (["Α1"], ["Β1"]))

    def test_expiry_marks_missing_rooms(self):
        confirm = self.make()
        confirm.request(["Α1", "Β1"])
        ident = confirm.view()["id"]
        confirm.answer("c3", "Β1", "PC", ident)
        self.now[0] += 84
        self.assertEqual(confirm.view()["remaining"], "0:36")
        self.now[0] += 36
        confirm.tick()
        view = confirm.view()
        self.assertEqual((view["state"], view["marks"]), (DONE, {"Β1": "yes", "Α1": "none"}))
        self.assertIn("χωρίς απάντηση: Α1", confirm.status_line())
        self.assertFalse(confirm.answer("c1", "Α1", "PC", ident))   # μετά τη λήξη
        self.assertTrue(isinstance(self.log.entries[-1].get("end"), float))

    def test_waits_for_announcement_end_then_counts_from_there(self):
        confirm = self.make(busy=True)
        view = confirm.request(["Α1"])
        self.assertEqual(view["state"], WAITING)
        self.assertEqual(self.broadcaster.sent, [])
        self.now[0] += 50
        confirm.tick()
        self.assertEqual(self.broadcaster.sent, [])
        self.busy[0] = False
        confirm.tick()
        self.assertEqual(len(self.broadcaster.sent), 1)
        self.assertEqual(confirm.view()["remaining"], "2:00")

    def test_new_announcement_or_close_clears_marks(self):
        confirm = self.make()
        confirm.request(["Α1"])
        self.assertFalse(confirm.dismiss())          # ανοιχτό: ✕ δεν υπάρχει ακόμα
        self.now[0] += 200
        confirm.tick()
        self.assertEqual(confirm.view()["state"], DONE)
        self.busy[0] = True                          # νέα ανακοίνωση
        confirm.tick()
        self.assertIsNone(confirm.view()["state"])
        self.busy[0] = False
        confirm.tick()
        confirm.request(["Β1"])
        self.now[0] += 200
        confirm.tick()
        self.assertTrue(confirm.dismiss())
        self.assertIsNone(confirm.view()["state"])

    def test_nobody_connected_finishes_at_once(self):
        confirm = self.make(clients=())
        view = confirm.request(["Α1"])
        self.assertEqual(confirm.view()["state"], DONE)
        self.assertEqual(view["total"], 0)

    def test_log_rows(self):
        confirm = self.make()
        confirm.request(["Α1", "Β1", "Γ1"])
        ident = confirm.view()["id"]
        rows = al.groups(self.log.entries, now=self.now[0])[0]["rows"]
        self.assertTrue(rows[0]["live"])
        confirm.answer("c1", "Α1", "Board1", ident)
        self.now[0] += 130
        confirm.tick()
        row = al.groups(self.log.entries, now=self.now[0])[0]["rows"][0]
        self.assertEqual(row["kind"], al.KIND_CONFIRM)
        self.assertIn("άκουσαν την ανακοίνωση 1/2 αίθουσες", row["preview"])
        labels = [label for label, _value in row["details"]]
        self.assertEqual(labels, ["Ερώτηση", "Ναι (1)", "Χωρίς απάντηση (1)",
                                  "Δεν παραδόθηκε (1)"])
        # Ξαναφορτώνεται από το αρχείο.
        again = al.AnnouncementLog(self.log.path, clock=lambda: self.now[0]).load()
        self.assertEqual(again.entries[-1]["answers"].keys(), {"Α1"})
        self.assertIn("επιβεβαίωση ακρόασης", al.delete_prompt(again.entries[-1]))


class ClientTests(unittest.TestCase):
    def make(self, auto=None):
        self.now = [1_765_000_000.0]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.status = st.ClientStatus(clock=lambda: self.now[0])
        self.history = st.History(Path(tmp.name) / "history.jsonl",
                                  clock=lambda: self.now[0]).load()
        self.sent: list[bytes] = []
        state = cc.ConfirmState(self.status, self.history, clock=lambda: self.now[0],
                                auto_answer=auto)
        state.send = lambda frame: self.sent.append(frame) or True
        return state

    def ask(self, state, ident="a1b2c3d4", seconds=120):
        state.message(sc.decode_message(sc.encode_message("ask", ident, seconds=seconds)))

    def test_yes_sends_answer_and_writes_history(self):
        state = self.make()
        self.ask(state)
        self.assertEqual(self.status.snapshot()["confirm"]["state"], cc.ASK)
        self.assertTrue(state.answer("a1b2c3d4"))
        self.assertEqual(self.sent, [encode_confirm_answer("a1b2c3d4")])
        self.assertFalse(state.answer("a1b2c3d4"))         # μία φορά
        self.assertEqual(self.status.snapshot()["confirm"]["state"], cc.YES)
        self.now[0] += cc.THANKS_SECONDS
        state.tick()
        self.assertIsNone(self.status.snapshot()["confirm"])
        row = st.history_groups(self.history.events, now=self.now[0])[0]["rows"][0]
        self.assertEqual(row["kind"], "Επιβεβαίωση ακρόασης · Ναι")
        lines = self.history.path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(json.loads(lines[-1])["answer"], "yes")

    def test_other_pc_and_expiry(self):
        state = self.make()
        self.ask(state)
        state.message({"op": "done", "id": "ffffffff"})     # άλλο αίτημα: τίποτα
        self.assertEqual(self.status.snapshot()["confirm"]["state"], cc.ASK)
        state.message({"op": "done", "id": "a1b2c3d4"})
        self.assertEqual(self.status.snapshot()["confirm"]["state"], cc.OTHER)
        self.ask(state, "b1b2c3d4", seconds=10)
        self.now[0] += 10
        state.tick()
        self.assertEqual(self.status.snapshot()["confirm"]["state"], cc.EXPIRED)
        self.assertFalse(state.answer("b1b2c3d4"))
        kinds = [r["kind"] for r in st.history_groups(self.history.events,
                                                      now=self.now[0])[0]["rows"]]
        self.assertEqual(kinds, ["Επιβεβαίωση ακρόασης · Ναι (άλλος υπολογιστής)",
                                 "Επιβεβαίωση ακρόασης · χωρίς απάντηση"][::-1])

    def test_without_connection_nothing_recorded(self):
        state = self.make()
        state.send = None
        self.ask(state)
        self.assertFalse(state.answer("a1b2c3d4"))
        self.assertEqual(self.history.events, [])

    def test_auto_answer_for_live_tests(self):
        state = self.make(auto=1.0)
        self.ask(state)
        state.tick()
        self.assertEqual(self.sent, [])
        self.now[0] += 1
        state.tick()
        self.assertEqual(len(self.sent), 1)


try:
    from shared.ui.offscreen import use_offscreen
    use_offscreen()
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication
    QT_ERROR = None
except Exception as exc:  # noqa: BLE001
    QT_ERROR = exc


@unittest.skipIf(QT_ERROR is not None, f"PySide6 μη διαθέσιμο: {QT_ERROR}")
class QtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from director.qt_gui import create_application
        cls.app = create_application()

    def settle(self):
        for _ in range(3):
            self.app.processEvents()

    def click(self, widget, *, drag=0):
        start = QPointF(5, 5)
        end = QPointF(5 + drag, 5)
        for kind, pos in ((QMouseEvent.Type.MouseButtonPress, start),
                          (QMouseEvent.Type.MouseButtonRelease, end)):
            event = QMouseEvent(kind, pos, widget.mapToGlobal(pos), Qt.MouseButton.LeftButton,
                                Qt.MouseButton.LeftButton if kind ==
                                QMouseEvent.Type.MouseButtonPress else Qt.MouseButton.NoButton,
                                Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(widget, event)
        self.settle()

    def test_logs_click_on_open_text_closes_row(self):
        from director.qt_logs import LogsPage
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        log = al.AnnouncementLog(Path(tmp.name) / al.FILE).load()
        entry = log.begin({"Α1"}, all_rooms=False, text="Πρώτη γραμμή\nΔεύτερη", mode="with")
        log.end()
        page = LogsPage(log)
        self.addCleanup(page.deleteLater)
        page.resize(900, 600)
        page.show()
        self.settle()
        page.toggle(entry["id"])
        self.settle()
        text = page.row_widgets[entry["id"]].text
        self.assertTrue(page.row_widgets[entry["id"]].opened)
        self.click(text, drag=40)                     # σύρσιμο: μένει ανοιχτή
        self.assertTrue(page.row_widgets[entry["id"]].opened)
        text = page.row_widgets[entry["id"]].text
        text.setSelection(0, 0)
        self.click(text)                              # απλό κλικ: κλείνει
        self.assertFalse(page.row_widgets[entry["id"]].opened)

    def test_logs_confirm_row_details(self):
        from director.qt_logs import LogsPage
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        log = al.AnnouncementLog(Path(tmp.name) / al.FILE).load()
        log.confirm_begin("a1b2c3d4", question=sc.QUESTION, rooms=["Α1", "Β1"])
        log.confirm_end("a1b2c3d4", answers={"Α1": {"t": time.time(), "pc": "Board1"}})
        page = LogsPage(log)
        self.addCleanup(page.deleteLater)
        page.toggle("a1b2c3d4")
        row = next(r for r in page.dump()["rows"] if r["id"] == "a1b2c3d4")
        self.assertIn("1/2", row["preview"])
        self.assertEqual([item[0] for item in row["shown"]],
                         ["Ερώτηση", "Ναι (1)", "Χωρίς απάντηση (1)"])

    def test_main_page_menu_box_and_marks(self):
        from director.gui import DirectorMicrophone
        from director.qt_gui import DirectorWindow, release_window
        from tests.test_director_microphone import FakeStream
        from tests.test_director_qt_gui import StatusBroadcaster

        class Broadcaster(StatusBroadcaster):
            on_confirm = None

            def clients_snapshot(self):
                return [(cid, room) for cid, room, online, _age in self.status if online]

            def send_to(self, ids, frame):
                self.sent = getattr(self, "sent", []) + [(sorted(ids), frame)]
                return len(ids)

        now = [1_765_000_000.0]
        broadcaster = Broadcaster([("id-1", "Α1", True, 0.1), ("id-2", "Β1", True, 0.1),
                                   ("id-3", "Γ1", False, 9.0)])
        confirm = ConfirmRequests(broadcaster, clock=lambda: now[0], on_event=lambda _m: None)
        window = DirectorWindow(broadcaster, DirectorMicrophone(FakeStream(), broadcaster),
                                confirm=confirm)
        window.timer.stop()
        self.addCleanup(release_window, window)
        window.setMinimumSize(100, 100)
        window.resize(1366, 768)
        window.show()
        window.refresh()
        self.settle()
        self.assertTrue(window.confirm_box.isHidden())
        self.assertTrue(window.confirm_action.isEnabled())
        self.assertEqual(window.confirm_action.text(), "Ζήτα επιβεβαίωση ακρόασης")
        self.assertEqual(window.confirm_targets(), ["Α1", "Β1"])
        card_height = window.rooms_card.height() if hasattr(window, "rooms_card") else None
        self.assertTrue(window.request_confirm())
        window.refresh()
        self.settle()
        self.assertFalse(window.confirm_box.isHidden())
        self.assertFalse(window.confirm_action.isEnabled())
        self.assertIn("0/2", window.confirm_text.text())
        self.assertEqual(window.confirm_time.text(), "2:00")
        confirm.answer("id-1", "Α1", "Board1", confirm.view()["id"])
        now[0] += 130
        window.refresh()
        self.settle()
        self.assertIn("1/2", window.confirm_text.text())
        self.assertFalse(window.confirm_close.isHidden())
        self.assertEqual(window.room_rows["Α1"].mark_kind, "yes")
        self.assertEqual(window.room_rows["Β1"].mark_kind, "none")
        self.assertIsNone(window.room_rows["Γ1"].mark_kind)
        self.assertTrue(window.room_rows["Γ1"].mark.isHidden())
        if card_height is not None:
            self.assertEqual(window.rooms_card.height(), card_height)
        window.dismiss_confirm()
        window.refresh()
        self.settle()
        self.assertTrue(window.confirm_box.isHidden())
        self.assertIsNone(window.room_rows["Α1"].mark_kind)

    def test_client_window(self):
        from client.qt_confirm import ConfirmWindow
        answers = []
        window = ConfirmWindow(answers.append)
        self.addCleanup(window.deleteLater)
        now = time.time()
        window.update({"id": "a1b2c3d4", "question": sc.QUESTION, "deadline": now + 84,
                       "state": cc.ASK, "asked": now})
        self.settle()
        dump = window.dump()
        self.assertTrue(dump["visible"])
        self.assertTrue(dump["on_top"])
        self.assertEqual(dump["title"], "Επιβεβαίωση ακρόασης")
        self.assertEqual(dump["question"], sc.QUESTION)
        self.assertIn("Κλείνει σε 1:2", dump["note"])
        self.assertTrue(dump["yes"])
        window.yes.click()
        self.assertEqual(answers, ["a1b2c3d4"])
        self.assertFalse(window.dump()["visible"])      # «Ναι» κλείνει αμέσως
        window.update({"id": "a1b2c3d4", "question": sc.QUESTION, "deadline": now + 84,
                       "state": cc.YES, "answered": now})
        self.assertFalse(window.dump()["visible"])
        # Αν η αποστολή αποτύχει (χωρίς σύνδεση), μένει ανοιχτό για νέα προσπάθεια.
        failing = ConfirmWindow(lambda _ident: False)
        self.addCleanup(failing.deleteLater)
        failing.update({"id": "b1b2c3d4", "question": sc.QUESTION, "deadline": now + 84,
                        "state": cc.ASK, "asked": now})
        failing.yes.click()
        self.assertTrue(failing.dump()["visible"])
        self.assertTrue(failing.dump()["yes"])


if __name__ == "__main__":
    unittest.main()
