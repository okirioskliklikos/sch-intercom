"""Α4: κείμενο ζωντανής ανακοίνωσης και «Καταγραφές» (χωρίς δίκτυο, ήχο ή οθόνη)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import random
import socket
import tempfile
import time
import unittest
from unittest import mock

from client import popup as pp
from client import status as st
from client.main import pump_frames
from director import announcement_log as al
from director.chimes import PHASE_IDLE, PHASE_LIVE, AnnouncementSequence
from shared import announcement_text as at
from shared.audio import (HEADER_BYTES, MAX_SETTINGS_BYTES, MESSAGE_TEXT, ControlMessage,
                          encode_text_frames, receive_message)
from shared.jitter import DelayTracker

GREEK = "Λόγω της βροχής, το διάλειμμα θα γίνει μέσα στις αίθουσες. "


class TextChunkTests(unittest.TestCase):
    def test_greek_5000_chars_fit_in_small_frames_and_reassemble(self):
        text = (GREEK * 100)[:at.MAX_TEXT_CHARS].strip()
        frames = encode_text_frames(text, at.MODE_WITH, "abc123")
        self.assertGreater(len(frames), 1)
        self.assertLessEqual(len(frames), at.MAX_PARTS)
        assembler = at.TextAssembler()
        result = None
        for frame in frames:
            self.assertLessEqual(len(frame) - HEADER_BYTES, MAX_SETTINGS_BYTES)
            result = assembler.feed(frame[HEADER_BYTES:])
        self.assertEqual(result, {"id": "abc123", "mode": "with", "text": text})

    def test_emoji_never_split(self):
        text = "😀" * 300                     # 4 bytes ο καθένας
        payloads = at.encode_parts(text, at.MODE_END)
        pieces = [json.loads(p)["t"] for p in payloads]
        self.assertEqual("".join(pieces), text)
        self.assertTrue(all(len(p.encode()) <= at.CHUNK_BYTES for p in pieces))

    def test_limits_and_validation(self):
        with self.assertRaises(ValueError):
            at.encode_parts("x" * (at.MAX_TEXT_CHARS + 1), at.MODE_WITH)
        with self.assertRaises(ValueError):
            at.encode_parts("   \n ", at.MODE_WITH)
        with self.assertRaises(ValueError):
            at.encode_parts("κείμενο", "none")
        for bad in (b"{}", b"not json", json.dumps({"id": "a", "mode": "with", "i": 2, "n": 2,
                                                    "t": ""}).encode()):
            with self.assertRaises(ValueError):
                at.decode_part(bad)

    def test_normalize(self):
        self.assertEqual(at.normalize("\r\n\nΑ  \r\nΒ\r\n\n"), "Α\nΒ")

    def test_new_id_drops_half_assembled_text(self):
        first = at.encode_parts("α" * 900, at.MODE_WITH, "first")
        second = at.encode_parts("β", at.MODE_END, "second")
        assembler = at.TextAssembler()
        self.assertIsNone(assembler.feed(first[0]))
        self.assertEqual(assembler.feed(second[0])["text"], "β")
        self.assertIsNone(assembler.feed(first[1]))       # μισό, δεν ολοκληρώνεται

    def test_old_client_reads_and_ignores_text_frames(self):
        """Παλιότερος Client: κάθε κομμάτι διαβάζεται ως άγνωστο μικρό μήνυμα ελέγχου."""
        frames = encode_text_frames(GREEK * 40, at.MODE_WITH)
        left, right = socket.socketpair()
        self.addCleanup(left.close)
        self.addCleanup(right.close)
        left.sendall(b"".join(frames))
        for _ in frames:
            message = receive_message(right, deadline=time.monotonic() + 2)
            self.assertIsInstance(message, ControlMessage)
            self.assertEqual(message.kind, MESSAGE_TEXT)


class ClientPumpTests(unittest.TestCase):
    class Connection:
        def gettimeout(self):
            return None

    def test_pump_delivers_complete_text(self):
        frames = encode_text_frames(GREEK * 20, at.MODE_END, "id1")
        items = [ControlMessage(MESSAGE_TEXT, f[HEADER_BYTES:]) for f in frames]
        items.insert(1, ControlMessage(MESSAGE_TEXT, b"broken"))   # αγνοείται
        received = []

        def receive(_connection, deadline=None):
            if not items:
                raise EOFError
            return items.pop(0)

        jitter = mock.Mock(mode="αναμονή", underruns=0, dropped=0)
        with mock.patch("client.main.receive_message", side_effect=receive):
            with self.assertRaises(EOFError):
                pump_frames(self.Connection(), jitter, DelayTracker(), text=received.append)
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0]["mode"], "end")
        self.assertEqual(received[0]["text"], at.normalize(GREEK * 20))


class FakeTimer:
    def __init__(self, seconds, function):
        self.seconds, self.function = seconds, function

    def start(self):
        FakeTimer.last = self

    def cancel(self):
        pass


class SequenceTextTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        calls = self.calls
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = 1_764_665_884.0
        self.log = al.AnnouncementLog(Path(tmp.name) / "logs" / al.FILE,
                                      clock=lambda: self.now)

        class Broadcaster:
            def send_selected(self, frame):
                calls.append(("text", frame))

            def clients_snapshot(self):
                return [("id1", "Α1"), ("id2", "Β2"), ("id3", "Α1")]

        class Controls:
            broadcaster = Broadcaster()

            def start(self, rooms):
                calls.append(("targets", rooms))

            def stop(self):
                calls.append(("stop",))

        class Gate:
            def open(self):
                calls.append(("gate", True))

            def close(self):
                calls.append(("gate", False))

        class Chimes:
            def start(self):
                calls.append(("chime", "start"))
                return 0.0

            def end(self):
                calls.append(("chime", "end"))
                return 0.0

            def cancel(self):
                pass

        self.sequence = AnnouncementSequence(Controls(), Gate(), Chimes(), timer=FakeTimer,
                                             log=self.log)

    def test_text_frames_before_start_chime_and_logged(self):
        self.sequence.start({"Α1"}, {"text": "Καλημέρα", "mode": "with"})
        kinds = [call[0] for call in self.calls]
        self.assertEqual(kinds[:3], ["targets", "text", "chime"])
        self.assertEqual(kinds.count("text"), 1)
        self.assertEqual(self.sequence.phase, PHASE_LIVE)
        entry = self.log.all()[0]
        self.assertEqual((entry["rooms"], entry["all"], entry["text"], entry["mode"]),
                         (["Α1"], False, "Καλημέρα", "with"))
        self.assertNotIn("end", entry)
        self.now += 75
        self.sequence.stop()
        self.assertEqual(self.sequence.phase, PHASE_IDLE)
        entry = self.log.all()[0]
        self.assertEqual(entry["end"] - entry["start"], 75)
        reloaded = al.AnnouncementLog(self.log.path, clock=lambda: self.now).load()
        self.assertEqual(reloaded.all(), [entry])

    def test_long_text_is_one_queue_item_that_survives_small_queue(self):
        """5.000 χαρακτήρες (~22 frames) σε γεμάτη ουρά 4 θέσεων: κανένα κομμάτι δεν χάνεται."""
        from director.broadcast import _ClientSession
        left, right = socket.socketpair()
        self.addCleanup(left.close)
        self.addCleanup(right.close)
        session = _ClientSession("id", "Α1", left, None, 4, on_disconnect=lambda s: None)
        text = (GREEK * 100)[:at.MAX_TEXT_CHARS]
        for _ in range(4):
            session.enqueue(b"")                       # γεμάτη ουρά (σιωπηλά blocks)
        self.sequence.controls.broadcaster.send_selected = session.enqueue
        self.sequence.start({"Α1"}, {"text": text, "mode": "with"})
        payload = b""
        while not session.pending.empty():
            payload += session.pending.get_nowait()
        assembler, result = at.TextAssembler(), None
        right.settimeout(2)
        left.sendall(payload)
        while result is None:
            message = receive_message(right, deadline=time.monotonic() + 2)
            result = assembler.feed(message.payload)
        self.assertEqual(result["text"], at.normalize(text))

    def test_all_rooms_without_text(self):
        self.sequence.start(None)
        self.assertNotIn("text", [call[0] for call in self.calls])
        entry = self.log.all()[0]
        self.assertEqual((entry["rooms"], entry["all"]), (["Α1", "Β2"], True))
        self.assertNotIn("text", entry)

    def test_too_long_text_starts_nothing(self):
        with self.assertRaises(ValueError):
            self.sequence.start({"Α1"}, {"text": "x" * 6000, "mode": "with"})
        self.assertEqual(self.calls, [])
        self.assertEqual(self.log.all(), [])


class AnnouncementLogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "logs" / al.FILE
        self.now = time.mktime((2026, 12, 2, 10, 58, 0, 0, 0, -1))

    def make(self):
        return al.AnnouncementLog(self.path, clock=lambda: self.now).load()

    def test_crash_leaves_entry_closed_as_interrupted(self):
        log = self.make()
        log.begin({"Β2", "Α1"}, all_rooms=False, text="Γραμμή 1\nΓραμμή 2", mode="end")
        self.assertTrue(al.groups(log.all(), now=self.now)[0]["rows"][0]["live"])
        reloaded = self.make()                       # ο Director έκλεισε απότομα
        rows = al.groups(reloaded.all(), now=self.now)[0]["rows"]
        self.assertFalse(rows[0]["live"])
        self.assertEqual(rows[0]["duration"], "—")
        self.assertTrue(reloaded.all()[0]["interrupted"])
        self.assertEqual(rows[0]["rooms"], "Α1, Β2")
        self.assertEqual(rows[0]["preview"], "Γραμμή 1 Γραμμή 2")

    def test_prune_older_than_12_months_and_broken_lines(self):
        self.path.parent.mkdir(parents=True)
        old = {"v": 1, "id": "old", "kind": "live", "start": self.now - 366 * 86400,
               "end": self.now - 366 * 86400 + 10, "rooms": [], "all": True}
        keep = dict(old, id="keep", start=self.now - 10 * 86400, end=self.now - 10 * 86400 + 5)
        self.path.write_text("\n".join([json.dumps(old), "{broken", json.dumps(keep)]) + "\n",
                             encoding="utf-8")
        log = self.make()
        self.assertEqual([e["id"] for e in log.all()], ["keep"])
        self.assertEqual(len(self.path.read_text(encoding="utf-8").splitlines()), 1)

    def test_delete_one_but_not_the_live_one(self):
        log = self.make()
        first = log.begin({"Α1"}, all_rooms=False)
        log.end()
        self.now += 60
        live = log.begin({"Α1"}, all_rooms=False)
        self.assertFalse(log.delete(live["id"]))
        self.assertTrue(log.delete(first["id"]))
        self.assertFalse(log.delete("missing"))
        self.assertEqual([e["id"] for e in self.make().all()], [live["id"]])

    def test_texts(self):
        self.assertEqual(al.duration_text(132), "2:12")
        self.assertEqual(al.duration_text(3725), "1:02:05")
        self.assertEqual(al.rooms_text({"all": True, "rooms": ["Α1", "Β1"]}), "Όλες οι αίθουσες")
        # Απόφαση 28: στήλη πλήθους αιθουσών.
        self.assertEqual(al.rooms_count({"all": True, "rooms": ["Α1", "Β1"]}), "Όλες")
        self.assertEqual(al.rooms_count({"rooms": ["Α1"]}), "1 αίθουσα")
        self.assertEqual(al.rooms_count({"rooms": ["Α1", "Β1", "Γ1"]}), "3 αίθουσες")
        self.assertEqual(al.rooms_count({"rooms": []}), "")
        entry = {"start": self.now, "id": "x"}
        self.assertEqual(al.delete_prompt(entry),
                         "Να διαγραφεί η ανακοίνωση της Τετάρτης 2/12, 10:58;")
        self.assertTrue(al.day_heading(self.now, now=self.now).startswith("Σήμερα, Τετάρτη"))
        self.assertTrue(al.day_heading(self.now - 86400, now=self.now).startswith("Χθες"))
        self.assertTrue(al.short_preview("α " * 100, 20).endswith("…"))
        rows = al.groups([{"id": "n", "start": self.now, "end": self.now + 5}],
                         now=self.now)[0]["rows"]
        self.assertEqual(rows[0]["preview"], al.NO_TEXT)


class BackupLogsTests(unittest.TestCase):
    def test_logs_section_roundtrip_and_missing_section_removes_file(self):
        from tests.test_backup import BackupTests
        case = BackupTests("test_roundtrip_identity_registry_optional_files")
        case.setUp()
        self.addCleanup(case.doCleanups)
        log = al.AnnouncementLog(al.log_path(case.old)).load()
        log.begin({"Α1"}, all_rooms=False, text="Κείμενο", mode="with")
        log.end()
        case.make()
        case.transfer()
        restored = al.AnnouncementLog(al.log_path(case.new)).load().all()
        self.assertEqual([e["text"] for e in restored], ["Κείμενο"])
        # Backup χωρίς καταγραφές: μετά την επαναφορά δεν μένουν οι παλιές.
        os.remove(al.log_path(case.old))
        os.remove(case.backup)
        case.make()
        case.transfer()
        self.assertFalse(al.log_path(case.new).exists())


try:
    from shared.ui.offscreen import use_offscreen
    use_offscreen()
    from PySide6.QtWidgets import QApplication  # noqa: F401
    QT_ERROR = None
except ImportError as exc:  # pragma: no cover
    QT_ERROR = str(exc)


@unittest.skipIf(QT_ERROR is not None, f"PySide6 μη διαθέσιμο: {QT_ERROR}")
class DirectorQtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from director.qt_gui import create_application
        cls.app = create_application()

    def test_text_box_value_lock_and_reset(self):
        from director.qt_text import AnnouncementTextBox
        box = AnnouncementTextBox()
        self.addCleanup(box.deleteLater)
        self.assertIsNone(box.value())
        self.assertTrue(box.edit.isReadOnly())
        box.set_text("  Κείμενο  \n\n")
        self.assertIsNone(box.value())                  # «Χωρίς κείμενο»
        box.set_mode(at.MODE_END)
        self.assertEqual(box.value(), {"text": "Κείμενο", "mode": "end"})
        box.set_locked(True)
        box.set_mode(at.MODE_WITH)                      # αγνοείται όσο κλειδώνει
        dump = box.dump()
        self.assertEqual((dump["mode"], dump["enabled"]), ("end", ["end"]))
        self.assertTrue(box.edit.isReadOnly())
        box.reset()
        dump = box.dump()
        self.assertEqual((dump["mode"], dump["text"], dump["locked"]), ("none", "", False))
        box.set_mode(at.MODE_WITH)
        box.set_text("x" * (at.MAX_TEXT_CHARS + 50))
        self.assertEqual(len(box.edit.toPlainText()), at.MAX_TEXT_CHARS)

    def test_text_box_buttons_flow_when_narrow(self):
        from director.qt_text import ORDER, AnnouncementTextBox
        box = AnnouncementTextBox()
        self.addCleanup(box.deleteLater)
        box.resize(260, 400)
        box.show()
        self.app.processEvents()
        tops = {box.buttons[mode].geometry().top() for mode in ORDER}
        self.assertGreater(len(tops), 1)
        self.assertLessEqual(box.minimumSizeHint().width(), 260)
        for button in box.buttons.values():           # ποτέ κομμένο κείμενο κουμπιού
            self.assertGreaterEqual(button.width(), button.sizeHint().width())

    def test_logs_page_toggle_copy_delete(self):
        from director.qt_logs import LogsPage
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        now = [time.time() - 3600]
        log = al.AnnouncementLog(Path(tmp.name) / al.FILE, clock=lambda: now[0]).load()
        with_text = log.begin({"Α1"}, all_rooms=False, text="Α\nΒ", mode="with")
        log.end()
        now[0] += 60
        plain = log.begin(set(), all_rooms=True)
        log.end()
        answers = []
        page = LogsPage(log, dialog_hook=lambda dialog: answers.pop(0))
        self.addCleanup(page.deleteLater)
        rows = {r["id"]: r for r in page.dump()["rows"]}
        self.assertEqual(rows[plain["id"]]["preview"], al.NO_TEXT)
        self.assertEqual([r["id"] for r in page.dump()["rows"]], [plain["id"], with_text["id"]])
        page.toggle(plain["id"])                        # απόφαση 28: ανοίγει (αίθουσες)
        rows = {r["id"]: r for r in page.dump()["rows"]}
        self.assertTrue(rows[plain["id"]]["open"])
        page.toggle(plain["id"])
        page.toggle(with_text["id"])
        rows = {r["id"]: r for r in page.dump()["rows"]}
        self.assertFalse(rows[plain["id"]]["open"])
        self.assertTrue(rows[with_text["id"]]["open"])
        page.resize(900, 400)
        page.show()
        self.app.processEvents()
        row = page.row_widgets[plain["id"]]
        height = row.height()
        row.more.setVisible(True)                       # hover: ίδιο ύψος γραμμής
        self.app.processEvents()
        self.assertEqual(row.height(), height)
        from PySide6.QtCore import Qt
        opened = page.row_widgets[with_text["id"]]
        # Απόφαση 28: πλήθος αιθουσών σε δική του στήλη, διάρκεια «· 1:00», αίθουσες κάτω
        # από το κείμενο στο κέντρο, κείμενο επιλέξιμο, «Αντιγραφή κειμένου» στο ⋮.
        self.assertEqual(opened.count.text(), "1 αίθουσα")
        self.assertEqual(page.row_widgets[plain["id"]].count.text(), "Όλες")
        self.assertEqual(opened.rooms.text(), "·\u00a0\u00a0Α1\u00a0\u00a0·")
        self.assertTrue(opened.rooms.alignment() & Qt.AlignmentFlag.AlignHCenter)
        self.assertTrue(opened.text.textInteractionFlags()
                        & Qt.TextInteractionFlag.TextSelectableByMouse)
        self.assertEqual([a.text() for a in opened.more.menu().actions()],
                         ["Αντιγραφή κειμένου", "Διαγραφή…"])
        self.assertEqual([a.text() for a in page.row_widgets[plain["id"]].more.menu().actions()],
                         ["Διαγραφή…"])
        opened.copy_action.trigger()
        # Πολλές αίθουσες κομμένες με «…»: κλικ στη γραμμή → όλες, ακόμη και χωρίς κείμενο.
        now[0] += 60
        many = log.begin({f"C2627-Γ{i}" for i in range(1, 9)}, all_rooms=False)
        log.end()
        page.refresh()
        self.app.processEvents()
        row = page.row_widgets[many["id"]]
        self.assertIsNone(row.rooms)                    # απόφαση 28: χωρίς στήλη αιθουσών
        self.assertTrue(row.expandable)
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtCore import QEvent
        click = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(5, 5), QPointF(5, 5),
                            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                            Qt.KeyboardModifier.NoModifier)
        row.mousePressEvent(click)
        row = page.row_widgets[many["id"]]
        self.assertTrue(row.opened)
        self.assertTrue(row.rooms.wordWrap())
        self.assertEqual(row.rooms.text().replace("\u2011", "-"),
                         f"·\u00a0\u00a0{al.rooms_text(log.all()[-1])}\u00a0\u00a0·")
        self.assertEqual(row.count.text(), "8 αίθουσες")
        self.assertIsNone(row.copy_action)              # χωρίς κείμενο: καμία αντιγραφή
        page.toggle(many["id"])
        self.assertFalse(page.row_widgets[many["id"]].opened)
        self.assertEqual(page.dump()["copied"], with_text["id"])
        from PySide6.QtGui import QGuiApplication
        self.assertEqual(QGuiApplication.clipboard().text(), "Α\nΒ")
        answers.append(False)
        self.assertFalse(page.ask_delete(with_text["id"]))
        answers.append(True)
        self.assertTrue(page.ask_delete(with_text["id"]))
        self.assertEqual([r["id"] for r in page.dump()["rows"]], [many["id"], plain["id"]])
        self.assertEqual([e["id"] for e in al.AnnouncementLog(log.path).load().all()],
                         [plain["id"], many["id"]])


@unittest.skipIf(QT_ERROR is not None, f"PySide6 μη διαθέσιμο: {QT_ERROR}")
class ClientQtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from client.qt_client import setup_application
        cls.app = setup_application()

    def make_popup(self):
        from client.qt_popup import AnnouncementPopup
        from tests.test_popup import Clock
        self.clock = Clock()
        self.presence = pp.Presence(clock=self.clock)
        popup = AnnouncementPopup(pp.Taps(clock=self.clock),
                                  pp.AnimationChoice({"animation": "simple"}), self.presence,
                                  clock=self.clock, rng=random.Random(5), gl=lambda: None)
        self.addCleanup(popup.deleteLater)
        return popup

    def end_audio(self, popup):
        self.presence.set_active(False)
        popup.tick()
        self.clock.now += 2
        popup.tick()

    def test_without_text_closes_by_itself(self):
        popup = self.make_popup()
        self.presence.set_active(True)
        popup.begin(None)
        self.assertFalse(popup.text_view.isVisibleTo(popup))
        self.end_audio(popup)
        self.assertFalse(popup.isVisible())
        self.assertEqual(popup.close_reason, "auto")

    def test_with_text_stays_open_until_close_button(self):
        popup = self.make_popup()
        self.presence.set_active(True)
        popup.begin({"id": "a", "mode": "with", "text": "Καλημέρα"})
        self.assertTrue(popup.text_view.isVisibleTo(popup))
        self.assertFalse(popup.close_button.isVisibleTo(popup))
        popup.close_now()                               # όσο παίζει: τίποτα
        self.assertTrue(popup.isVisible())
        self.end_audio(popup)
        self.assertTrue(popup.isVisible())
        self.assertTrue(popup.ended)
        self.assertTrue(popup.close_button.isVisibleTo(popup))
        popup.close_button.click()
        self.assertFalse(popup.isVisible())
        self.assertEqual(popup.close_reason, "button")

    def test_end_mode_shows_text_only_after_the_end(self):
        popup = self.make_popup()
        self.presence.set_active(True)
        popup.begin({"id": "a", "mode": "end", "text": "Στο τέλος"})
        self.assertFalse(popup.text_view.isVisibleTo(popup))
        self.end_audio(popup)
        self.assertTrue(popup.text_view.isVisibleTo(popup))
        self.assertEqual(popup.text_label.text(), "Στο τέλος")
        # Μέγεθος γραμμάτων του Client (μόνο η κλίμακα της εφαρμογής), ποτέ μεγαλύτερο.
        from PySide6.QtWidgets import QApplication
        self.assertNotIn("font-size", popup.text_label.styleSheet())
        self.assertAlmostEqual(popup.text_label.font().pointSizeF(),
                               QApplication.font().pointSizeF())
        self.assertEqual(popup.text_label.fontInfo().pointSizeF(),
                         popup.fontInfo().pointSizeF())
        # Έντονα (semibold 600), ίδιο μέγεθος (απόφαση χρήστη 4/12/2026).
        from PySide6.QtGui import QFont
        self.assertEqual(popup.text_label.font().weight(), QFont.Weight(pp.TEXT_WEIGHT))
        self.assertEqual(pp.TEXT_WEIGHT, 600)

    def test_history_row_clamps_and_expands(self):
        from client.qt_client import ClientTray
        folder = Path(tempfile.mkdtemp())
        status = st.ClientStatus(room="C2627-Γ1", name="Board1")
        history = st.History(folder / st.HISTORY_FILE).load()
        tray = ClientTray(status, history, dump_file=folder / "dump.json", tray_available=True)
        self.addCleanup(tray.window.deleteLater)
        long_text = "Πρώτη παράγραφος.\n\n" + GREEK * 12
        history.begin(st.KIND_LIVE, text=long_text)
        status.update(live_since=time.time())
        self.app.processEvents()
        history.end()
        status.update(live_since=None)
        tray.window.resize(520, 600)
        tray.window.show()
        for _ in range(3):
            self.app.processEvents()
        view = tray.window.history
        row = view.rows[0]
        self.assertEqual(row["text"], long_text)
        self.assertFalse(row["open"])
        from client.qt_client import _ClampLabel
        label = view.findChildren(_ClampLabel)[0]
        self.assertTrue(label.clamped)
        self.assertLessEqual(label.text().count("\n"), 1)
        self.assertTrue(label.text().endswith("…"))
        view._toggle((row["time"], row["day"], long_text[:40]))
        self.assertTrue(view.rows[0]["open"])
        label = view.findChildren(_ClampLabel)[-1]
        self.assertEqual(label.text(), long_text)


if __name__ == "__main__":
    unittest.main()
