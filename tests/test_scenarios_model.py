"""Σενάρια κομμάτι 1: μοντέλο, χρονοδιάγραμμα, αρχεία, αποθήκευση, εξαγωγή/εισαγωγή."""
import io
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
    """Το «Άσκηση σεισμού» των mockups (επεξεργαστής v9)."""
    return [
        {"type": "chime_start", "start": "run"},
        {"type": "audio", "start": "after", "file": audio1, "title": "Έναρξη άσκησης σεισμού"},
        {"type": "spectrum", "start": "with", "area": [1, 2, 2, 2]},
        {"type": "image", "start": "with", "file": image, "title": "Κάτω από το θρανίο",
         "area": [1, 0, 2, 1]},
        {"type": "wait", "start": "after", "seconds": 60},
        {"type": "clear", "start": "after", "area": [1, 0, 2, 2]},
        {"type": "audio", "start": "after", "file": audio2, "title": "Λήξη άσκησης σεισμού"},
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
        self.assertEqual([r.phase for r in rows], [1, 2, 2, 2, 3, 4, 4, 5, 5])
        self.assertEqual([r.phase_first for r in rows],
                         [True, True, False, False, True, True, False, True, False])
        spans = [sc.span_text(r) for r in rows]
        self.assertEqual(spans, ["✋ → 0:03", "0:03 → 0:45", "", "", "0:45 → 1:45", "",
                                 "1:45 → 2:20", "2:20 → 2:23", ""])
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
        self.assertEqual(rows[1].phase, 2)          # η «συνέχεια» ανήκει στην επόμενη φάση
        self.assertEqual(sc.time_text(timeline.duration), "0:45")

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


def png_bytes(size=(40, 30), frames=1, mode="RGBA", fmt="PNG"):
    from PIL import Image
    images = [Image.new(mode, size, (i * 60 % 255, 0, 0, 255) if mode == "RGBA" else
                        (i * 60 % 255, 0, 0)) for i in range(frames)]
    out = io.BytesIO()
    if frames > 1:
        images[0].save(out, fmt, save_all=True, append_images=images[1:], duration=100, loop=0)
    else:
        images[0].save(out, fmt)
    return out.getvalue()


class MediaTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.dir)

    def write(self, name, data):
        path = self.dir / name
        path.write_bytes(data)
        return path

    def test_audio(self):
        prepared = media.prepare(default_path("start"), "audio")
        self.assertEqual(prepared.kind, "audio")
        self.assertGreater(prepared.seconds, 0.5)
        with self.assertRaises(media.MediaError):
            media.prepare(self.write("x.wav", b"RIFF"), "audio")
        with self.assertRaises(media.MediaError):
            media.prepare(self.write("x.mp3", b"not mp3 at all" * 10), "audio")

    def test_single_frame_anim_is_image(self):
        prepared = media.prepare(self.write("one.gif", png_bytes(fmt="GIF", mode="RGB")), "anim")
        self.assertEqual(prepared.kind, "image")

    def test_animated_formats(self):
        for fmt, name in (("PNG", "a.png"), ("GIF", "a.gif"), ("WEBP", "a.webp")):
            mode = "RGB" if fmt == "GIF" else "RGBA"
            prepared = media.prepare(self.write(name, png_bytes(frames=3, fmt=fmt, mode=mode)),
                                     "anim")
            self.assertEqual((prepared.kind, prepared.frames), ("anim", 3), fmt)

    def test_large_image_downscaled(self):
        prepared = media.prepare(self.write("big.jpg", png_bytes((3000, 2000), mode="RGB",
                                                                 fmt="JPEG")), "image")
        self.assertEqual((prepared.width, prepared.height), (1250, 833))
        self.assertEqual(prepared.ext, "jpg")
        self.assertIn("1250", prepared.note)

    def test_large_animation_reencoded(self):
        prepared = media.prepare(self.write("big.gif", png_bytes((1600, 400), frames=2,
                                                                 mode="RGB", fmt="GIF")), "anim")
        self.assertEqual((prepared.ext, prepared.kind, prepared.width), ("png", "anim", 1250))
        from PIL import Image
        self.assertEqual(Image.open(io.BytesIO(prepared.data)).n_frames, 2)

    def test_exif_rotation(self):
        from PIL import Image
        image = Image.new("RGB", (60, 20), (10, 20, 30))
        exif = image.getexif()
        exif[0x0112] = 6        # 90° → όρθια
        out = io.BytesIO()
        image.save(out, "JPEG", exif=exif.tobytes())
        prepared = media.prepare(self.write("phone.jpg", out.getvalue()), "image")
        self.assertEqual((prepared.width, prepared.height), (20, 60))

    def test_rejected_types(self):
        for name in ("p.heic", "p.bmp", "p.tiff"):
            with self.assertRaises(media.MediaError) as ctx:
                media.prepare(self.write(name, b"xx"), "image")
            self.assertIn("δεν υποστηρίζεται", str(ctx.exception))

    def test_svg(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>'
        self.assertEqual(media.prepare(self.write("i.svg", svg), "image").ext, "svg")
        with self.assertRaises(media.MediaError):
            media.prepare(self.write("bad.svg", b"<!DOCTYPE x [<!ENTITY a 'b'>]><svg/>"),
                          "image")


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
        self.assertEqual(len(imported["steps"]), 9)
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
