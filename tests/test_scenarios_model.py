"""Σενάρια κομμάτι 1: μοντέλο, χρονοδιάγραμμα, αρχεία, αποθήκευση, εξαγωγή/εισαγωγή."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from datetime import date

from shared import media
from shared import scenario as sc
from shared.default_sounds import default_path

ROOT = Path(__file__).resolve().parents[1]


def earthquake_steps(audio1="a" * 64, audio2="b" * 64, image="c" * 64):
    """Το «Άσκηση σεισμού» των mockups (επεξεργαστής v9, με «Τέλος βήματος» από το PR 136)."""
    return [
        {"type": "chime_start", "start": "run"},
        {"type": "step_end"},
        {"type": "audio", "start": "after", "file": audio1, "title": "Έναρξη άσκησης σεισμού"},
        {"type": "spectrum", "start": "with", "area": [1, 2, 2, 2]},
        {"type": "image", "start": "with", "file": image, "title": "Κάτω από το θρανίο",
         "area": [1, 0, 2, 1]},
        {"type": "step_end"},
        {"type": "wait", "start": "after", "seconds": 60},
        {"type": "step_end"},
        {"type": "clear", "start": "after", "area": [1, 0, 2, 2]},
        {"type": "audio", "start": "after", "file": audio2, "title": "Λήξη άσκησης σεισμού"},
        {"type": "step_end"},
        {"type": "chime_end", "start": "after"},
        {"type": "text", "start": "with", "text": "Η άσκηση σεισμού ολοκληρώθηκε.",
         "area": [2, 0, 2, 2]},
    ]


FILES = {"a" * 64: {"kind": "audio", "seconds": 42.0},
         "b" * 64: {"kind": "audio", "seconds": 35.0},
         "c" * 64: {"kind": "image"}}
SOUNDS = {"start": 3.0, "end": 3.0, "alarm": 10.0}


class TimelineTests(unittest.TestCase):
    def test_earthquake_matches_mockup(self):
        steps = [sc.check_step(s) for s in earthquake_steps()]
        timeline = sc.timeline(steps, [sc.step_duration(s, FILES, SOUNDS) for s in steps])
        self.assertEqual(timeline.phases, 5)
        rows = timeline.rows
        self.assertEqual([r.phase for r in rows], [1, 1, 2, 2, 2, 2, 3, 3, 4, 4, 4, 5, 5])
        self.assertEqual([r.phase_first for r in rows],
                         [True, False, True, False, False, False, True, False, True, False,
                          False, True, False])
        spans = [sc.span_text(r) for r in rows]
        self.assertEqual(spans, ["✋ → 0:03", "", "0:03 → 0:45", "", "", "", "0:45 → 1:45", "",
                                 "", "1:45 → 2:20", "", "2:20 → 2:23", ""])
        self.assertEqual(sc.time_text(timeline.duration), "2:23")
        self.assertEqual(timeline.phase_title(4), "Λήξη άσκησης σεισμού")
        self.assertEqual(timeline.phase_at(0, 50), 3)
        self.assertEqual(timeline.phase_at(0, 0), 1)

    def test_scheduled_first_row_clock(self):
        steps = [sc.check_step({"type": "audio", "start": "run", "file": "a" * 64})]
        row = sc.timeline(steps, [6.0]).rows[0]
        self.assertEqual(sc.span_text(row, scheduled=True), "🕒 → 0:06")

    def test_manual_continue_splits_segments(self):
        steps = [sc.check_step(s) for s in [
            {"type": "chime_start", "start": "run"},
            {"type": "manual", "start": "after"},
            {"type": "audio", "start": "after", "file": "a" * 64},
            {"type": "text", "start": "with", "text": "x"},
        ]]
        timeline = sc.timeline(steps, [sc.step_duration(s, FILES, SOUNDS) for s in steps])
        self.assertEqual(len(timeline.segments), 2)
        self.assertEqual(timeline.phases, 2)
        rows = timeline.rows
        self.assertEqual(rows[2].segment, 1)
        self.assertEqual(rows[2].start, 0)
        self.assertEqual(sc.span_text(rows[2]), "✋ → 0:42")
        self.assertEqual(rows[1].phase, 1)          # η «συνέχεια» κλείνει το βήμα της
        self.assertEqual((rows[2].phase, rows[2].phase_first), (2, True))
        self.assertEqual(sc.time_text(timeline.duration), "0:45")

    def test_step_end_waits_for_whole_step(self):
        """PR 136: τα βήματα τα ορίζει το «Τέλος βήματος»· το επόμενο αρχίζει όταν τελειώσουν
        όλα του προηγούμενου, και το μακρύτερο ας ξεκίνησε «Μαζί»."""
        steps = [sc.check_step(s) for s in [
            {"type": "audio", "start": "run", "file": "a" * 64},          # 0 → 42
            {"type": "audio", "start": "with", "delay": 5, "file": "b" * 64},  # 5 → 40
            {"type": "wait", "start": "after", "seconds": 10},           # 42 → 52
            {"type": "audio", "start": "run", "delay": 20, "file": "a" * 64},  # 20 → 62
            {"type": "step_end"},
            {"type": "text", "start": "with", "text": "x"},              # 62 (αρχή βήματος)
            {"type": "wait", "start": "run", "delay": 3, "seconds": 5},   # 65 → 70
            {"type": "wait", "start": "after", "seconds": 1},            # 70 → 71
            {"type": "step_end"},                                        # στο τέλος: κανένα νέο
        ]]
        timeline = sc.timeline(steps, [sc.step_duration(s, FILES, SOUNDS) for s in steps])
        rows = timeline.rows
        self.assertEqual(timeline.phases, 2)
        self.assertEqual([r.phase for r in rows], [1, 1, 1, 1, 1, 2, 2, 2, 2])
        self.assertEqual([r.start for r in rows], [0, 5, 42, 20, 62, 62, 65, 70, 71])
        self.assertEqual([r.phase_first for r in rows],
                         [True, False, False, False, False, True, False, False, False])
        self.assertEqual(timeline.duration, 71)
        self.assertEqual(timeline.phase_at(0, 61), 1)
        self.assertEqual(timeline.phase_at(0, 62), 2)
        self.assertEqual(sc.span_text(rows[4]), "")

    def test_next_step_begins_when_previous_ends(self):
        """Live test 16/12/2026: «Βήμα 2» από τη στιγμή που τελειώνει το 1, ακόμη κι αν η
        πρώτη του γραμμή έχει καθυστέρηση."""
        steps = [sc.check_step(s) for s in [
            {"type": "wait", "start": "run", "seconds": 6},
            {"type": "step_end"},
            {"type": "wait", "start": "run", "delay": 1, "seconds": 2},
        ]]
        timeline = sc.timeline(steps, [sc.step_duration(s, FILES, SOUNDS) for s in steps])
        self.assertEqual(timeline.rows[2].start, 7)
        self.assertEqual(timeline.phase_at(0, 5.9), 1)
        self.assertEqual(timeline.phase_at(0, 6.2), 2)
        self.assertEqual(timeline.phase_start(2), (0, 6))

    def test_trailing_manual_and_step_end_no_empty_segment(self):
        """Review PR 136: κανένα κενό τμήμα στο τέλος (ούτε «Συνέχεια» για το τίποτα)."""
        steps = [sc.check_step(s) for s in [
            {"type": "wait", "start": "run", "seconds": 5},
            {"type": "manual"},
            {"type": "step_end"},
            {"type": "step_end"},
        ]]
        timeline = sc.timeline(steps, [sc.step_duration(s, FILES, SOUNDS) for s in steps])
        self.assertEqual(len(timeline.segments), 1)
        self.assertEqual(len(timeline.rows), 4)              # όλες οι γραμμές στον πίνακα
        self.assertEqual(timeline.phases, 1)
        self.assertEqual(timeline.duration, 5)
        self.assertFalse(sc.is_empty(steps))
        self.assertTrue(sc.is_empty([sc.check_step({"type": "step_end"})] * 2))
        self.assertTrue(sc.is_empty([]))
        only = sc.timeline([sc.check_step({"type": "step_end"})], [0.0])
        self.assertEqual((only.phases, len(only.segments)), (0, 1))

    def test_console_start_labels(self):
        """Review PR 136: η κονσόλα γράφει «Με την αρχή του βήματος» από το Βήμα 2."""
        from director.scenarios import describe

        class Store:
            @staticmethod
            def timeline(scenario):
                return sc.timeline(scenario["steps"], [5.0, 0.0, 5.0])
        steps = [sc.check_step(s) for s in [
            {"type": "wait", "start": "run", "seconds": 5}, {"type": "step_end"},
            {"type": "wait", "start": "run", "seconds": 5}]]
        text = describe(Store, {"name": "Δοκιμή", "mode": "manual", "rooms": None,
                                "schedule": None, "steps": steps})
        lines = text.splitlines()
        self.assertIn("Με την εκτέλεση", lines[1])
        self.assertNotIn("Με την", lines[2])                  # «Τέλος βήματος»: χωρίς Έναρξη
        self.assertIn("Με την αρχή του βήματος", lines[3])

    def test_without_step_end_one_step(self):
        steps = [sc.check_step(s) for s in [
            {"type": "chime_start", "start": "run"},
            {"type": "wait", "start": "after", "seconds": 4},
            {"type": "clear", "start": "after", "area": None},
            {"type": "chime_end", "start": "after"},
        ]]
        timeline = sc.timeline(steps, [sc.step_duration(s, FILES, SOUNDS) for s in steps])
        self.assertEqual(timeline.phases, 1)
        self.assertEqual([r.start for r in timeline.rows], [0, 3, 7, 7])
        self.assertEqual(timeline.duration, 10)

    def test_step_end_open_visual_does_not_hold(self):
        steps = [sc.check_step(s) for s in [
            {"type": "image", "start": "run", "file": "c" * 64},       # μένει
            {"type": "wait", "start": "with", "seconds": 2},
            {"type": "step_end"},
            {"type": "chime_end", "start": "after"},
        ]]
        timeline = sc.timeline(steps, [sc.step_duration(s, FILES, SOUNDS) for s in steps])
        self.assertEqual(timeline.rows[3].start, 2)

    def test_step_end_validated(self):
        step = sc.check_step({"type": "step_end", "start": "with"})
        self.assertEqual(step["type"], "step_end")
        self.assertEqual(sc.TYPE_LABELS["step_end"], "Τέλος βήματος")
        self.assertIn("step_end", sc.INSTANT_STEPS)

    def test_open_visual_and_hide(self):
        steps = [sc.check_step(s) for s in [
            {"type": "image", "start": "run", "file": "c" * 64},
            {"type": "text", "start": "after", "text": "x", "hide": 10},
            {"type": "wait", "start": "after", "seconds": 5},
        ]]
        timeline = sc.timeline(steps, [sc.step_duration(s, FILES) for s in steps])
        self.assertEqual([sc.span_text(r) for r in timeline.rows],
                         ["✋ →", "✋ → 0:10", "0:10 → 0:15"])

    def test_delay_and_with(self):
        steps = [sc.check_step(s) for s in [
            {"type": "audio", "start": "run", "file": "a" * 64, "delay": 2},
            {"type": "audio", "start": "with", "file": "b" * 64, "delay": 1.5},
        ]]
        rows = sc.timeline(steps, [42.0, 35.0]).rows
        self.assertEqual((rows[0].start, rows[1].start), (2.0, 3.5))


class CheckTests(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(sc.area_label([1, 2, 2, 2]), "Κέντρο-Δεξιά → Κάτω-Δεξιά")
        self.assertEqual(sc.area_label([1, 1, 1, 1]), "Κέντρο")
        self.assertEqual(sc.wait_label(60), "Αναμονή 1 λεπτού")
        self.assertEqual(sc.wait_label(90), "Αναμονή 1 λεπτού και 30 δευτερολέπτων")
        self.assertEqual(sc.step_title({"type": "image", "title": "Θρανίο"}), "Εικόνα: Θρανίο")

    def test_invalid(self):
        with self.assertRaises(sc.ScenarioError):
            sc.check_scenario({"name": ""})
        with self.assertRaises(sc.ScenarioError):
            sc.check_step({"type": "audio"})
        with self.assertRaises(sc.ScenarioError):
            sc.check_step({"type": "text", "text": "x", "size": 300})
        with self.assertRaises(sc.ScenarioError):
            sc.check_scenario({"name": "x", "mode": "scheduled",
                               "schedule": {"times": ["25:00"]}})

    def test_schedule_text(self):
        scenario = sc.check_scenario({"name": "x", "mode": "scheduled",
                                      "schedule": {"days": [0, 1, 2, 3, 4],
                                                   "times": ["08:15", "09:10", "10:05"]}})
        self.assertEqual(sc.schedule_text(scenario), "Δευ–Παρ · 3 φορές")
        scenario["schedule"]["paused"] = "2026-12-15"
        self.assertEqual(sc.schedule_text(scenario, date(2026, 12, 9)), "Σε παύση έως 15/12")

    def test_day_month_ranges(self):
        self.assertTrue(sc.in_day_month_range(date(2027, 1, 3), "24/12", "07/01"))
        self.assertTrue(sc.in_day_month_range(date(2026, 12, 24), "24/12", "07/01"))
        self.assertFalse(sc.in_day_month_range(date(2026, 12, 23), "24/12", "07/01"))
        self.assertTrue(sc.in_day_month_range(date(2026, 10, 28), "28/10", None))
        self.assertFalse(sc.in_day_month_range(date(2026, 10, 29), "28/10", ""))


def _chunk(tag: bytes, body: bytes) -> bytes:
    import struct
    import zlib
    return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))


def _qt_bytes(size, mode, fmt):
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor, QImage
    image = QImage(size[0], size[1], QImage.Format.Format_ARGB32 if mode == "RGBA"
                   else QImage.Format.Format_RGB32)
    image.fill(QColor(60, 0, 0, 255))
    array = QByteArray()
    buffer = QBuffer(array)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, "JPG" if fmt == "JPEG" else fmt)
    buffer.close()
    return bytes(array.data())


def apng_bytes(size=(40, 30), frames=3) -> bytes:
    """PNG με chunk ``acTL`` (κινούμενο PNG· το Qt το διαβάζει ως το πρώτο καρέ)."""
    import struct
    data = _qt_bytes(size, "RGBA", "PNG")
    at = data.index(b"IDAT") - 4
    return data[:at] + _chunk(b"acTL", struct.pack(">II", frames, 0)) + data[at:]


def gif_bytes(size=(40, 30), frames=1) -> bytes:
    from shared.anim_selftest import make_gif
    folder = Path(tempfile.mkdtemp())
    try:
        return make_gif(folder / "a.gif", [10] * frames, *size).read_bytes()
    finally:
        shutil.rmtree(folder)


def webm_bytes(size=(64, 48), frames=4) -> bytes:
    from shared.anim_selftest import make_webm
    folder = Path(tempfile.mkdtemp())
    try:
        return make_webm(folder / "a.webm", size[0], size[1], frames).read_bytes()
    finally:
        shutil.rmtree(folder)


def jpeg_with_orientation(size=(60, 20), orientation=6) -> bytes:
    """JPEG με EXIF Orientation (το Qt δεν γράφει EXIF, οπότε προστίθεται εδώ)."""
    import struct
    tiff = b"MM\x00*" + struct.pack(">I", 8) + struct.pack(">H", 1) + struct.pack(
        ">HHIHH", 0x0112, 3, 1, orientation, 0) + struct.pack(">I", 0)
    body = b"Exif\x00\x00" + tiff
    app1 = b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body
    data = _qt_bytes(size, "RGB", "JPEG")
    return data[:2] + app1 + data[2:]


def png_bytes(size=(40, 30), frames=1, mode="RGBA", fmt="PNG"):
    """Εικόνα δοκιμής χωρίς Pillow: PNG/JPEG με Qt, GIF με FFmpeg, ``frames > 1`` PNG = APNG."""
    if fmt == "GIF":
        return gif_bytes(size, frames)
    if frames > 1:
        return apng_bytes(size, frames)
    return _qt_bytes(size, mode, fmt)


class MediaTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.dir)

    def write(self, name, data):
        path = self.dir / name
        path.write_bytes(data)
        return path

    def assertRejected(self, name, data, kind, *words):
        with self.assertRaises(media.MediaError) as ctx:
            media.prepare(self.write(name, data), kind)
        for word in words:
            self.assertIn(word, str(ctx.exception))
        return str(ctx.exception)

    def test_audio(self):
        prepared = media.prepare(default_path("start"), "audio")
        self.assertEqual(prepared.kind, "audio")
        self.assertGreater(prepared.seconds, 0.5)
        with self.assertRaises(media.MediaError):
            media.prepare(self.write("x.wav", b"RIFF"), "audio")
        with self.assertRaises(media.MediaError):
            media.prepare(self.write("x.mp3", b"not mp3 at all" * 10), "audio")

    def test_limits(self):
        """Όρια 15/12/2026: MP3 15 MB, εικόνα 10 MB, κινούμενη 80 MB (μέγεθος αρχείου)."""
        self.assertEqual((media.MAX_AUDIO_BYTES, media.MAX_IMAGE_BYTES, media.MAX_ANIM_BYTES),
                         (15 * media.MB, 10 * media.MB, 80 * media.MB))
        self.assertEqual((media.MAX_SIDE, media.MAX_ANIM_SIDE), (1250, 1920))
        big = self.write("big.mp3", b"")
        with open(big, "wb") as out:
            out.truncate(15 * media.MB + 1)
        with self.assertRaises(media.MediaError) as ctx:
            media.prepare(big, "audio")
        self.assertIn("όριο 15 MB", str(ctx.exception))
        photo = self.write("big.jpg", b"")
        with open(photo, "wb") as out:
            out.truncate(10 * media.MB + 1)
        with self.assertRaises(media.MediaError) as ctx:
            media.prepare(photo, "image")
        self.assertIn("όριο 10 MB", str(ctx.exception))
        film = self.write("big.webm", b"")
        with open(film, "wb") as out:
            out.truncate(80 * media.MB + 1)
        with self.assertRaises(media.MediaError) as ctx:
            media.prepare(film, "anim")
        self.assertIn("όριο 80 MB", str(ctx.exception))

    def test_single_frame_gif_is_image(self):
        prepared = media.prepare(self.write("one.gif", gif_bytes()), "anim")
        self.assertEqual((prepared.kind, prepared.ext), ("image", "png"))

    def test_animated_gif_kept_byte_for_byte(self):
        data = gif_bytes((64, 48), frames=3)
        prepared = media.prepare(self.write("a.gif", data), "image")
        self.assertEqual((prepared.kind, prepared.ext, prepared.frames), ("anim", "gif", 3))
        self.assertEqual(prepared.data, data)
        self.assertEqual((prepared.width, prepared.height), (64, 48))

    def test_webm_kept_byte_for_byte(self):
        data = webm_bytes((96, 64), frames=5)
        prepared = media.prepare(self.write("κίνηση.webm", data), "anim")
        self.assertEqual((prepared.kind, prepared.ext, prepared.frames), ("anim", "webm", 5))
        self.assertEqual(prepared.data, data)
        self.assertEqual(prepared.entry("κίνηση")["frames"], 5)

    def test_animation_wider_than_1920_rejected(self):
        """Απόφαση 15/12: δεν ξαναγράφεται· απορρίπτεται ώστε να το μικρύνει ο χρήστης."""
        message = self.assertRejected("big.gif", gif_bytes((1921, 20), frames=2), "anim",
                                      "1921×20", "1920")
        self.assertIn("μικρύνετέ", message)
        prepared = media.prepare(self.write("ok.gif", gif_bytes((1920, 20), frames=2)), "anim")
        self.assertEqual(prepared.width, 1920)

    def test_webp_rejected(self):
        self.assertRejected("a.webp", b"RIFF....WEBPVP8 ", "image", "WebP")
        self.assertRejected("a.webp", b"RIFF....WEBPVP8 ", "anim", "WebP", "GIF, WebM")

    def test_animated_png_rejected(self):
        self.assertRejected("κίνηση.png", apng_bytes(), "anim", media.APNG_MESSAGE)
        self.assertRejected("κίνηση.png", apng_bytes(), "image", media.APNG_MESSAGE)
        self.assertRejected("κίνηση.apng", apng_bytes(), "anim", media.APNG_MESSAGE)
        self.assertTrue(media.is_apng(apng_bytes()))
        self.assertFalse(media.is_apng(png_bytes()))
        self.assertFalse(media.is_apng(apng_bytes(frames=1)))   # ένα καρέ = απλή εικόνα

    def test_broken_animation_rejected(self):
        data = webm_bytes(frames=8)
        self.assertRejected("χαλασμένο.webm", data[:len(data) // 3], "anim", "χαλασμένο.webm")
        self.assertRejected("σκέτο.webm", b"not a webm" * 20, "anim", "σκέτο.webm")

    def test_large_image_downscaled(self):
        prepared = media.prepare(self.write("big.jpg", png_bytes((3000, 2000), mode="RGB",
                                                                 fmt="JPEG")), "image")
        self.assertEqual((prepared.width, prepared.height), (1250, 833))
        self.assertEqual(prepared.ext, "jpg")
        self.assertIn("1250", prepared.note)
        self.assertTrue(prepared.data.startswith(b"\xff\xd8"))

    def test_large_png_keeps_transparency(self):
        prepared = media.prepare(self.write("big.png", png_bytes((2500, 100))), "image")
        self.assertEqual((prepared.ext, prepared.width, prepared.height), ("png", 1250, 50))
        from PySide6.QtGui import QImage
        self.assertTrue(QImage.fromData(prepared.data).hasAlphaChannel())

    def test_small_image_unchanged(self):
        data = png_bytes((300, 200))
        prepared = media.prepare(self.write("μικρή.png", data), "image")
        self.assertEqual((prepared.data, prepared.note), (data, ""))

    def test_exif_rotation(self):
        prepared = media.prepare(self.write("phone.jpg", jpeg_with_orientation()), "image")
        self.assertEqual((prepared.width, prepared.height), (20, 60))
        from PySide6.QtGui import QImage
        image = QImage.fromData(prepared.data)
        self.assertEqual((image.width(), image.height()), (20, 60))

    def test_wrong_extension_detected_by_content(self):
        prepared = media.prepare(self.write("photo.png", png_bytes(mode="RGB", fmt="JPEG")),
                                 "image")
        self.assertEqual(prepared.ext, "jpg")

    def test_rejected_types(self):
        for name in ("p.heic", "p.bmp", "p.tiff", "p.mp4"):
            with self.assertRaises(media.MediaError) as ctx:
                media.prepare(self.write(name, b"xx"), "image")
            self.assertIn("δεν υποστηρίζεται", str(ctx.exception))
        self.assertRejected("x.png", b"garbage" * 10, "image", "x.png")

    def test_svg(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>'
        self.assertEqual(media.prepare(self.write("i.svg", svg), "image").ext, "svg")
        with self.assertRaises(media.MediaError):
            media.prepare(self.write("bad.svg", b"<!DOCTYPE x [<!ENTITY a 'b'>]><svg/>"),
                          "image")

    def test_validate_stored(self):
        """Εισαγωγή .sics / backup: ίδιοι κανόνες, χωρίς μετατροπή."""
        webm = webm_bytes()
        gif = gif_bytes(frames=2)
        png = png_bytes()
        cases_ok = [(webm, {"kind": "anim", "ext": "webm"}), (gif, {"kind": "anim", "ext": "gif"}),
                    (png, {"kind": "image", "ext": "png"})]
        for data, entry in cases_ok:
            entry = dict(entry, size=len(data), name="x")
            media.check_stored(data, entry)
            media.validate(data, entry)
        bad = [(apng_bytes(), {"kind": "image", "ext": "png"}),
               (gif, {"kind": "image", "ext": "gif"}),
               (png, {"kind": "anim", "ext": "png"}),
               (webm, {"kind": "image", "ext": "webm"}),
               (b"RIFF", {"kind": "image", "ext": "webp"}),
               (gif_bytes((2000, 10), frames=2), {"kind": "anim", "ext": "gif"}),
               (webm, {"kind": "image", "ext": "png"})]
        for data, entry in bad:
            entry = dict(entry, size=len(data), name="x")
            with self.assertRaises(media.MediaError, msg=entry):
                media.check_stored(data, entry)
                media.validate(data, entry)

    def test_validate_applies_same_limits(self):
        """Review ChatGPT 15/12: η εισαγωγή .sics δεν παρακάμπτει τα όρια της προσθήκης."""
        from unittest import mock
        mp3 = default_path("start").read_bytes()
        entry = {"kind": "audio", "ext": "mp3", "size": len(mp3), "name": "μακρύ.mp3"}
        with mock.patch.object(media, "audio_seconds", return_value=30 * 60 + 10):
            with self.assertRaises(media.MediaError) as ctx:
                media.validate(mp3, entry)
            self.assertIn("30 λεπτά", str(ctx.exception))
            with self.assertRaises(media.MediaError):          # ίδιο και στην προσθήκη
                media.prepare(self.write("μακρύ.mp3", mp3), "audio")
        svg = b'<svg xmlns="http://www.w3.org/2000/svg">' + b" " * (2 * media.MB) + b"</svg>"
        entry = {"kind": "image", "ext": "svg", "size": len(svg), "name": "μεγάλο.svg"}
        with self.assertRaises(media.MediaError) as ctx:
            media.validate(svg, entry)
        self.assertIn("όριο 2 MB", str(ctx.exception))
        with self.assertRaises(media.MediaError):
            media.prepare(self.write("μεγάλο.svg", svg), "image")
        silent = {"kind": "audio", "ext": "mp3", "size": 30, "name": "x.mp3"}
        with self.assertRaises(media.MediaError):
            media.validate(b"not mp3 at all" * 2 + b"xx", silent)

    def test_content_decides_kind_not_extension(self):
        """Review ChatGPT 15/12: λάθος κατάληξη δεν ρίχνει AssertionError ούτε χάνει την κίνηση."""
        one = media.prepare(self.write("ένα.webm", gif_bytes()), "anim")
        self.assertEqual((one.kind, one.ext), ("image", "png"))   # GIF ενός καρέ → εικόνα
        moving = gif_bytes((64, 48), frames=2)
        prepared = media.prepare(self.write("κίνηση.png", moving), "image")
        self.assertEqual((prepared.kind, prepared.ext, prepared.frames), ("anim", "gif", 2))
        self.assertEqual(prepared.data, moving)
        webm = webm_bytes()
        prepared = media.prepare(self.write("βίντεο.gif", webm), "anim")
        self.assertEqual((prepared.kind, prepared.ext), ("anim", "webm"))
        self.assertRejected("εικόνα.webm", png_bytes(), "anim", "WebM")
        self.assertEqual(media.sniff(moving), "gif")
        self.assertEqual(media.sniff(webm), "webm")
        self.assertIsNone(media.sniff(png_bytes()))

    def test_no_pillow_in_app(self):
        """Η Pillow έφυγε από την εφαρμογή (15/12/2026)· μένει μόνο σε εργαλείο συντήρησης."""
        for folder in ("director", "client", "shared"):
            for path in (ROOT / folder).rglob("*.py"):
                text = path.read_text(encoding="utf-8")
                self.assertNotIn("from PIL", text, path)
                self.assertNotIn("import PIL", text, path)
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        dependencies = pyproject.split("dependencies = [", 1)[1].split("]", 1)[0]
        self.assertNotIn("Pillow", dependencies)


class StoreTests(unittest.TestCase):
    def setUp(self):
        from director.scenarios import ScenarioStore
        from director.sounds import SoundStore
        self.dir = Path(tempfile.mkdtemp())
        self.store = ScenarioStore(self.dir / "scenarios", SoundStore(self.dir / "sounds"))

    def tearDown(self):
        shutil.rmtree(self.dir)

    def image(self, name="θρανίο.png", **kw):
        path = self.dir / name
        path.write_bytes(png_bytes(**kw))
        return path

    def make(self, name="Άσκηση σεισμού", **extra):
        audio, _entry, _ = self.store.add_file(default_path("alarm"), "audio", "σειρήνα.mp3")
        image, _entry, _ = self.store.add_file(self.image(), "image")
        steps = earthquake_steps(audio, audio, image)
        return self.store.save_scenario(dict({"name": name, "steps": steps}, **extra))

    def test_rename_room_follows_scenarios(self):
        """Εύρημα review 10/12/2026: μετονομασία/συγχώνευση αίθουσας στη σελίδα «Αίθουσες»."""
        from director.scenarios import ScenarioStore
        only = self.make("Μόνο Γ1", rooms=["C2526-Γ1"])
        both = self.make("Γ1 και Γ2", rooms=["C2526-Γ1", "C2526-Γ2"])
        every = self.make("Όλες")
        self.assertEqual(self.store.rename_room("C2526-Γ1", "C2627-Γ1"), 2)
        self.assertEqual(self.store.get(only["id"])["rooms"], ["C2627-Γ1"])
        self.assertEqual(self.store.get(both["id"])["rooms"], ["C2526-Γ2", "C2627-Γ1"])
        self.assertIsNone(self.store.get(every["id"])["rooms"])
        # συγχώνευση: χωρίς διπλή αίθουσα
        self.assertEqual(self.store.rename_room("C2526-Γ2", "C2627-Γ1"), 1)
        self.assertEqual(self.store.get(both["id"])["rooms"], ["C2627-Γ1"])
        self.assertEqual(self.store.rename_room("C2526-Γ7", "C2627-Γ7"), 0)
        reloaded = ScenarioStore(self.store.folder, self.store.sounds)
        self.assertEqual(reloaded.get(only["id"])["rooms"], ["C2627-Γ1"])
        catalog, _rev = self.store.catalog("C2627-Γ1")
        self.assertEqual({s["name"] for s in catalog["scenarios"]},
                         {"Μόνο Γ1", "Γ1 και Γ2", "Όλες"})

    def test_rename_room_keeps_draft_files(self):
        """Review PR 117: εικόνα που μόλις προστέθηκε σε προσχέδιο (δεν αποθηκεύτηκε ακόμη)
        δεν σβήνεται από τον δίσκο όταν μετονομάζεται αίθουσα."""
        self.make("Μόνο Γ1", rooms=["C2526-Γ1"])
        draft, _entry, _ = self.store.add_file(self.image("νέα.png", size=(41, 31)), "image")
        self.assertEqual(self.store.rename_room("C2526-Γ1", "C2627-Γ1"), 1)
        path = self.store.file_path(draft)
        self.assertIsNotNone(path)
        self.assertTrue(path.is_file())
        saved = self.store.save_scenario({"name": "Προσχέδιο", "steps": [
            {"type": "image", "start": "run", "file": draft}]})
        self.assertTrue(self.store.file_path(draft).is_file())
        self.assertEqual(saved["steps"][0]["file"], draft)

    def test_save_reload_and_unused_files_removed(self):
        scenario = self.make()
        self.assertEqual(len(list(self.store.files_dir.iterdir())), 2)
        timeline = self.store.timeline(scenario)
        self.assertEqual(timeline.phases, 5)
        extra, _, _ = self.store.add_file(self.image("άλλο.png", size=(5, 5)), "image")
        self.assertEqual(len(list(self.store.files_dir.iterdir())), 3)
        self.make("Δεύτερο")          # η αποθήκευση σβήνει το αχρησιμοποίητο
        self.assertEqual(len(list(self.store.files_dir.iterdir())), 2)
        self.assertNotIn(extra, self.store.doc()["files"])
        self.store.delete(scenario["id"])
        self.assertEqual([s["name"] for s in self.store.scenarios()], ["Δεύτερο"])

    def test_unique_names_and_duplicate(self):
        scenario = self.make()
        with self.assertRaises(sc.ScenarioError):
            self.make("ΆΣΚΗΣΗ σεισμού")
        copy_ = self.store.duplicate(scenario["id"])
        self.assertEqual(copy_["name"], "Άσκηση σεισμού – αντίγραφο")
        self.assertNotEqual(copy_["id"], scenario["id"])

    def test_catalog_per_room(self):
        self.make("Όλοι")
        self.make("Μόνο Γ1", rooms=["C2627-Γ1"])
        catalog, rev = self.store.catalog("C2627-Γ2")
        self.assertEqual([s["name"] for s in catalog["scenarios"]], ["Όλοι"])
        catalog1, rev1 = self.store.catalog("C2627-Γ1")
        self.assertEqual(len(catalog1["scenarios"]), 2)
        self.assertNotEqual(rev, rev1)
        steps = catalog["scenarios"][0]["steps"]
        self.assertGreater(steps[0]["dur"], 0)            # ήχος έναρξης λυμένος
        self.assertIn(steps[0]["file"], catalog["files"])
        self.assertEqual(catalog["files"][steps[0]["file"]]["kind"], "sound")
        self.assertEqual(rev, self.store.catalog("C2627-Γ2")[1])   # σταθερό

    def test_export_import(self):
        scenario = self.make(mode="scheduled", schedule={"days": [0], "times": ["09:40"]})
        out = self.store.export(scenario["id"], self.dir / "export")
        self.assertEqual(out.suffix, ".sics")
        imported = self.store.import_file(out)
        self.assertEqual(imported["name"], "Άσκηση σεισμού (2)")
        self.assertEqual(len(imported["steps"]), 13)
        other = type(self.store)(self.dir / "other", None)
        again = other.import_file(out)
        self.assertEqual(again["name"], "Άσκηση σεισμού")
        self.assertEqual(len(list(other.files_dir.iterdir())), 2)

    def test_exceptions_common_list(self):
        scenario = self.make(mode="scheduled", schedule={"days": [0], "times": ["09:40"]})
        exceptions = self.store.save_exceptions(
            [{"from": "24/12", "to": "07/01", "text": "Χριστούγεννα"}],
            ticked_for=scenario["id"], ticked=[])
        eid = exceptions[0]["id"]
        self.store.save_exceptions(exceptions, ticked_for=scenario["id"], ticked=[eid])
        self.assertEqual(self.store.exception_usage(eid), 1)
        self.store.save_exceptions([])
        self.assertEqual(self.store.get(scenario["id"])["schedule"]["exceptions"], [])

    def test_cli_put(self):
        from director import scenarios
        source = self.dir / "s.json"
        shutil.copy(default_path("start"), self.dir / "bell.mp3")
        source.write_text(json.dumps({"name": "Κουδούνι", "mode": "scheduled",
                                      "schedule": {"days": [0, 1, 2, 3, 4],
                                                   "times": ["08:15"]},
                                      "steps": [{"type": "audio", "start": "run",
                                                 "path": "bell.mp3", "title": "Κουδούνι"}]}),
                          encoding="utf-8")
        self.assertEqual(scenarios.main(["--registry-file", str(self.dir / "r.json"), "put", str(source)]), 0)
        self.assertEqual(scenarios.main(["--registry-file", str(self.dir / "r.json"), "list"]), 0)
        store = scenarios.ScenarioStore(self.dir / "scenarios")
        self.assertEqual(store.find("κουδούνι")["schedule"]["times"], ["08:15"])


if __name__ == "__main__":
    unittest.main()


class BackupScenariosTests(unittest.TestCase):
    def test_backup_roundtrip_and_old_backup_clears(self):
        from director.backup import create, restore, inspect
        from director.scenarios import ScenarioStore, scenarios_dir
        from director.tls_identity import create_director_identity
        from shared.client_registry import SignedClientRegistry
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        old, new = root / "old", root / "new"
        old.mkdir(), new.mkdir()
        cert, key = old / "tls" / "c.crt", old / "tls" / "c.key"
        cert.parent.mkdir()
        create_director_identity(cert, key)
        registry = old / "clients-registry.json"
        SignedClientRegistry(registry, cert, key)
        store = ScenarioStore(scenarios_dir(old))
        sha, _, _ = store.add_file(default_path("end"), "audio", "λήξη.mp3")
        store.save_scenario({"name": "Λήξη", "steps": [{"type": "audio", "start": "run",
                                                       "file": sha}]})
        backup = root / "b.sicb"
        create(backup, "ΑσφαλήςΚωδικός2026!", registry_file=registry, tls_cert=cert,
               tls_key=key, media_dir=old / "media", kdf_n=1 << 15)
        self.assertEqual(inspect(backup, "ΑσφαλήςΚωδικός2026!")["summary"]["scenarios"], 1)
        target = dict(registry_file=new / "clients-registry.json",
                      tls_cert=new / "tls" / "c.crt", tls_key=new / "tls" / "c.key",
                      media_dir=new / "media")
        restore(backup, "ΑσφαλήςΚωδικός2026!", **target)
        restored = ScenarioStore(scenarios_dir(new))
        self.assertEqual([s["name"] for s in restored.scenarios()], ["Λήξη"])
        self.assertIsNotNone(restored.file_path(sha))
        # Backup χωρίς σενάρια: η επαναφορά αφήνει κενή βιβλιοθήκη.
        store.delete(store.find("Λήξη")["id"])
        backup2 = root / "b2.sicb"
        create(backup2, "ΑσφαλήςΚωδικός2026!", registry_file=registry, tls_cert=cert,
               tls_key=key, media_dir=old / "media", kdf_n=1 << 15)
        restore(backup2, "ΑσφαλήςΚωδικός2026!", **target)
        self.assertEqual(ScenarioStore(scenarios_dir(new)).scenarios(), [])
