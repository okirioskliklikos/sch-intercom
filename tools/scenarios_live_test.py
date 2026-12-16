"""Σενάρια: πραγματική δοκιμή διανομής και εκτέλεσης, PASS/FAIL ανά βήμα, loopback.

Ένας προσωρινός Manager (δοκιμαστικός τόνος αντί για μικρόφωνο) και δύο Clients σε δύο
αίθουσες. Τα σενάρια γράφονται με ``python -m director.scenarios put`` όσο τρέχει ο Manager
(ίδια αποθήκευση με τη σελίδα «Σενάρια») και εκτελούνται με την εντολή ``scenario`` της
κονσόλας του Manager (ίδιος ScenarioRunner με το κουμπί «Εκτέλεση»). Οι Clients γράφουν κάθε
γεγονός εκτέλεσης στο κρυφό ``--test-report``, οπότε ο συγχρονισμός ελέγχεται με χρόνους.
Το τελευταίο βήμα παίζει ένα σενάριο στα ηχεία και ρωτά αν ακούστηκε (--no-ear: παράλειψη).

    python tools/scenarios_live_test.py [--no-ear] [--keep]
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.live_prompt import ask_yes_no  # noqa: E402

from tests.test_sounds import long_mp3  # noqa: E402
from tools.scenario_window_demo import _demo_image  # noqa: E402
from tools.chime_live_test import ChimeDevice, now_us  # noqa: E402
from tools.popup_live_test import PopupDevice  # noqa: E402
from tools.install_code_support import wait_approved  # noqa: E402
from tools.manager_role_live_test import ROOM  # noqa: E402
from tools.mtls_live_test import JOINED, ROOT, Process, child_env  # noqa: E402
from tools.sounds_live_test import ROOM2, SoundMachine  # noqa: E402
from tools import sounds_live_test  # noqa: E402

UPDATE_PORT = 52260
sounds_live_test.UPDATE_PORT = UPDATE_PORT      # δικές του θύρες, ανεξάρτητες από τα άλλα
START_SECONDS = 3.2                              # ήχος έναρξης (προκαθορισμένος)
ALARM_SECONDS = 6.7                              # ένα «τεμάχιο» του long_mp3
SYNC_LIMIT = 0.3                                 # μέγιστη διαφορά έναρξης μεταξύ Clients (s)
WINDOWS = sys.platform.startswith("win")


class ScenarioDevice(ChimeDevice):
    @property
    def scenarios(self) -> Path:
        return self.dir / "scenarios"

    def catalog(self) -> dict:
        try:
            return json.loads((self.scenarios / "catalog.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def names(self) -> set[str]:
        return {item["name"] for item in self.catalog().get("scenarios", [])}

    def complete(self) -> bool:
        files = self.catalog().get("files", {})
        if not files:
            return False
        for sha, entry in files.items():
            if entry["kind"] == "sound":
                continue                      # ήχοι ανακοινώσεων: στη δική τους μνήμη
            path = self.scenarios / "files" / f"{sha}.{entry['ext']}"
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != sha:
                return False
        return True

    def scenario_events(self, since_us: int = 0) -> list[dict]:
        return [e for e in self.events(since_us) if e["ev"] == "scenario"]


class WindowDevice(ScenarioDevice, PopupDevice):
    """Client με tray και παράθυρο σεναρίου· ``--status-dump`` δείχνει τι φαίνεται.
    Στα Windows (ή με οθόνη) στην πραγματική οθόνη, αλλιώς offscreen."""

    visible = WINDOWS or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))

    def window(self) -> dict:
        return ((self.dump() or {}).get("scenario")) or {}

    def wait_window(self, check, timeout: float = 8.0) -> tuple[bool, dict]:
        deadline = time.monotonic() + timeout
        seen = {}
        while time.monotonic() < deadline:
            seen = self.window()
            try:
                if check(seen):
                    return True, seen
            except (KeyError, TypeError):
                pass
            time.sleep(0.25)
        return False, seen


class LiveTest:
    def __init__(self, root: Path, ear: bool):
        self.root = root
        self.ear = ear
        self.total = 14 if ear else 13
        self.m = SoundMachine(root, "manager", 52255, 52256, 52259, 52257, 52267)
        self.one = WindowDevice(root, "Board1").use(self.m)
        self.two = ScenarioDevice(root, "Board2").use(self.m)
        self.media = root / "αρχεία"
        self.media.mkdir()
        self.results: list[tuple[str, bool, str]] = []
        self.joined_mark = 0

    # -------------------------------------------------------------- βοηθητικά
    def step(self, title, function) -> None:
        try:
            answer = function()
            ok, detail = answer if isinstance(answer, tuple) else (bool(answer), "")
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        self.results.append((title, ok, detail))
        print(f"\n{'PASS' if ok else 'FAIL'} {len(self.results):02d}/{self.total}: {title}"
              + (f" — {detail}" if detail else ""), flush=True)

    def start(self, device: ScenarioDevice) -> Process:
        process = device.start(self.m.cert)
        if self.m.director.wait_for(device.client_id, JOINED, since=self.joined_mark,
                                    timeout=40) is None:
            raise RuntimeError(f"Ο {device.name} δεν συνδέθηκε")
        return process

    def cli(self, *args) -> tuple[int, str]:
        done = subprocess.run([sys.executable, "-m", "director.scenarios", "--registry-file",
                               str(self.m.registry), *map(str, args)],
                              cwd=ROOT, env=child_env(), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=90)
        output = (done.stdout + done.stderr).strip()
        for line in output.splitlines():
            print(f"    [director.scenarios] {line}", flush=True)
        return done.returncode, output

    def put(self, name: str, steps: list[dict], rooms=None, schedule=None) -> int:
        source = self.media / f"{len(list(self.media.glob('*.json')))}.json"
        data = {"name": name, "rooms": rooms, "mode": "scheduled" if schedule else "manual",
                "steps": steps}
        if schedule:
            data["schedule"] = schedule
        source.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        rc, _ = self.cli("put", source)
        return rc

    def scenario(self, command: str, expect: str, timeout: int = 10) -> bool:
        return self.m.command(f"scenario {command}", expect, timeout=timeout)

    @staticmethod
    def ops(events: list[dict], op: str) -> list[dict]:
        """Γεγονότα ``op``· «end» = τέλος από μόνος του ή «ολοκληρώθηκε» από τον Manager
        (ο Manager μπορεί να τελειώσει λίγα ms νωρίτερα από την ουρά της κάρτας ήχου)."""
        if op == "end":
            return [e for e in events if e["op"] == "end"
                    or (e["op"] == "stop" and e.get("why") == "done")]
        return [e for e in events if e["op"] == op]

    def wait_ops(self, devices, op: str, since: int, timeout: float, count: int = 1) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if all(len(self.ops(d.scenario_events(since), op)) >= count for d in devices):
                return True
            time.sleep(0.3)
        return False

    # -------------------------------------------------------------- βήματα
    def s01(self):
        ok = self.m.create_identity()
        self.m.start()
        return ok, "Manager 127.0.0.1:52255 με δοκιμαστικό τόνο"

    def s02(self):
        approved = []
        for device in (self.one, self.two):
            mark = self.m.director.mark()
            code = device.enroll(self.m.cert)
            approved.append(code == 0 and wait_approved(self.m.director, ROOM, device.name,
                                                        since=mark) is not None)
        moved = self.m.command(f"set-room {self.two.client_id} {ROOM2}", ROOM2)
        self.joined_mark = self.m.director.mark()
        self.start(self.one)
        self.start(self.two)
        return all(approved) and moved, f"{self.one.name} στην {ROOM}, {self.two.name} στην {ROOM2}"

    def s03(self):
        siren2 = long_mp3(self.media, 2, "σειρήνα διπλή.mp3")          # ~13 s
        siren1 = long_mp3(self.media, 1, "σειρήνα.mp3")                # ~6,7 s
        long = long_mp3(self.media, 5, "μεγάλο.mp3")                   # ~33 s
        # Θρανίο (όχι μαύρο τετράγωνο): στα Windows το παράθυρο φαίνεται στην οθόνη.
        _demo_image(self.media)
        codes = [
            self.put("Δοκιμή εκτέλεσης", [
                {"type": "chime_start", "start": "run"},
                {"type": "step_end"},                   # PR 136: τα βήματα τα ορίζει ο χρήστης
                {"type": "audio", "start": "after", "path": siren2.name, "title": "Σειρήνα"},
                {"type": "image", "start": "with", "path": "θρανίο.png",
                 "title": "Κάτω από το θρανίο", "area": [0, 0, 2, 1]}]),
            self.put("Μόνο Γ1", [{"type": "audio", "start": "run", "path": siren1.name}],
                     rooms=[ROOM]),
            self.put("Με συνέχεια", [
                {"type": "audio", "start": "run", "path": siren1.name, "title": "Πρώτο"},
                {"type": "manual", "start": "after"},
                {"type": "audio", "start": "after", "path": siren1.name, "title": "Δεύτερο"}]),
            self.put("Μεγάλο", [
                {"type": "audio", "start": "run", "path": long.name},
                {"type": "text", "start": "with", "text": "Μεγάλη δοκιμή", "area": [0, 0, 0, 2]}]),
        ]
        deadline = time.monotonic() + 45
        want_one = {"Δοκιμή εκτέλεσης", "Μόνο Γ1", "Με συνέχεια", "Μεγάλο"}
        want_two = want_one - {"Μόνο Γ1"}
        while time.monotonic() < deadline:
            if self.one.names() == want_one and self.two.names() == want_two and \
                    self.one.complete() and self.two.complete():
                break
            time.sleep(0.5)
        ok = codes == [0, 0, 0, 0] and self.one.names() == want_one and \
            self.two.names() == want_two and self.one.complete() and self.two.complete()
        return ok, (f"{self.one.name}: {len(self.one.names())} σενάρια, "
                    f"{self.two.name}: {len(self.two.names())} (χωρίς «Μόνο Γ1»), "
                    "όλα τα αρχεία με σωστό hash")

    def s04(self):
        began = now_us()
        if not self.scenario("run Δοκιμή εκτέλεσης", "Ξεκίνησε «Δοκιμή εκτέλεσης»"):
            return False, "ο Manager δεν το ξεκίνησε"
        self.began_s04 = began
        if not self.wait_ops((self.one, self.two), "audio", began, START_SECONDS + 6, count=2):
            return False, "δεν ξεκίνησε ο ήχος σε όλους"
        # γεγονός 0 = ήχος έναρξης, 1 = σειρήνα
        times = [self.ops(d.scenario_events(began), "audio")[1]["t"] for d in (self.one, self.two)]
        shows = [len(self.ops(d.scenario_events(began), "show")) for d in (self.one, self.two)]
        diff = abs(times[0] - times[1]) / 1e6
        gap = (min(times) - began) / 1e6
        status = self.scenario("status", "Τρέχει «Δοκιμή εκτέλεσης»")
        shown, window = self.one.wait_window(
            lambda w: w["visible"] and w["step"] == "Βήμα 2/2" and w["stage"]["visible"])
        ok = diff <= SYNC_LIMIT and START_SECONDS - 0.3 <= gap <= START_SECONDS + 1.5 \
            and shows == [1, 1] and status and shown
        return ok, (f"σειρήνα {gap:.2f} s μετά την εντολή (μετά τον ήχο έναρξης), "
                    f"διαφορά Clients {diff * 1000:.0f} ms, εικόνα και στους δύο· παράθυρο "
                    f"«{window.get('name')}» {window.get('width')}×{window.get('height')} "
                    f"με «{window.get('step')}»")

    def s05(self):
        mark = self.m.director.mark()
        ended = self.wait_ops((self.one, self.two), "end", self.began_s04, 25)
        logged = self.m.director.wait_for("Ολοκληρώθηκε «Δοκιμή εκτέλεσης»", since=mark,
                                          timeout=10) is not None
        took = []
        for device in (self.one, self.two):
            end = self.ops(device.scenario_events(self.began_s04), "end")
            took.append((end[0]["t"] - self.began_s04) / 1e6 if end else 0)
        expected = START_SECONDS + 2 * ALARM_SECONDS
        footer, window = self.one.wait_window(
            lambda w: w["visible"] and w["footer"].startswith("Ολοκληρώθηκε · "))
        if not footer:
            return False, f"παράθυρο στο τέλος: {window}"
        if not ended:
            return False, " | ".join(str([e["op"] for e in d.scenario_events(self.began_s04)])
                                     for d in (self.one, self.two))
        ok = ended and logged and all(expected - 1 <= t <= expected + 3 for t in took)
        return ok, (f"τέλος σε {', '.join(f'{t:.1f}' for t in took)} s (αναμενόμενο "
                    f"~{expected:.1f})· η εικόνα μένει με «{window['footer']}»")

    def s06(self):
        time.sleep(1)
        began = now_us()
        self.scenario("run Μόνο Γ1", "Ξεκίνησε «Μόνο Γ1»")
        played = self.wait_ops((self.one,), "audio", began, 5)
        time.sleep(1)
        silent = not self.two.scenario_events(began)
        done = self.wait_ops((self.one,), "end", began, ALARM_SECONDS + 5)
        hidden = not self.one.window().get("visible", True)
        if not (played and silent and done and hidden):
            return False, f"played={played} silent={silent} done={done} hidden={hidden} " + " | ".join(
                str([e["op"] for e in d.scenario_events(began)]) for d in (self.one, self.two))
        return True, (f"{self.one.name} το έπαιξε (μόνο ήχος: χωρίς παράθυρο), ο {self.two.name} "
                      "(άλλη αίθουσα) τίποτα")

    def s07(self):
        time.sleep(1)
        began = now_us()
        self.scenario("run Με συνέχεια", "Ξεκίνησε «Με συνέχεια»")
        waiting = self.wait_ops((self.one, self.two), "waiting", began, ALARM_SECONDS + 5)
        status = self.scenario("status", "περιμένει «Συνέχεια»")
        time.sleep(2)
        still = not any(self.ops(d.scenario_events(began), "resume") for d in (self.one, self.two))
        mark = now_us()
        nexted = self.scenario("next", "[Σενάρια] Συνέχεια")
        resumed = self.wait_ops((self.one, self.two), "audio", mark, 5)
        done = self.wait_ops((self.one, self.two), "end", mark, ALARM_SECONDS + 5)
        ok = waiting and status and still and nexted and resumed and done
        if not ok:
            return False, (f"waiting={waiting} status={status} still={still} next={nexted} "
                           f"resumed={resumed} done={done} · "
                           + " | ".join(str([e["op"] for e in d.scenario_events(began)])
                                        for d in (self.one, self.two)))
        return ok, "σταμάτησε στο ✋ ώσπου να δοθεί «Συνέχεια», μετά έπαιξε το δεύτερο μέρος"

    def s08(self):
        time.sleep(1)
        began = now_us()
        self.big_began = began
        self.scenario("run Μεγάλο", "Ξεκίνησε «Μεγάλο»")
        time.sleep(3)
        mark = now_us()
        self.m.command("announce --pause", "Ανακοίνωση σε")
        paused = self.wait_ops((self.one, self.two), "pause", mark, 5)
        time.sleep(2)
        self.m.command("announce stop", "Λήξη ανακοίνωσης")
        resumed = self.wait_ops((self.one, self.two), "resume", mark, 5)
        time.sleep(1)
        mark = now_us()
        self.m.command("announce --duck", "Ανακοίνωση σε")
        ducked = self.wait_ops((self.one, self.two), "duck", mark, 5)
        embedded, window = self.one.wait_window(lambda w: w["announcement"])
        time.sleep(1.5)
        self.m.command("announce stop", "Λήξη ανακοίνωσης")
        restored = self.wait_ops((self.one, self.two), "duck", mark, 5, count=2)
        gains = [e["gain"] for e in self.ops(self.one.scenario_events(mark), "duck")]
        chimes = [e for e in self.one.events(began) if e["ev"] == "chime"]
        back, _ = self.one.wait_window(lambda w: not w["announcement"] and w["visible"])
        ok = paused and resumed and ducked and restored and gains[:2] == [25, 100] \
            and not chimes and embedded and back
        if not ok:
            return False, (f"pause={paused} resume={resumed} duck={ducked} restored={restored} "
                           f"gains={gains} chimes={len(chimes)} embedded={embedded} back={back}")
        return ok, ("«Παύση»: σταμάτησε και συνέχισε· «Χαμήλωμα»: ένταση 25% και πίσω 100%· "
                    "χωρίς ήχους έναρξης/λήξης· η ανακοίνωση φάνηκε αριστερά στο παράθυρο "
                    "σεναρίου και μετά η σκηνή ξαναπλώθηκε")

    def s09(self):
        mark = now_us()
        self.joined_mark = self.m.director.mark()
        self.start(self.two)
        joined = self.wait_ops((self.two,), "run", mark, 10)
        # Το «audio» γράφεται μετά το άνοιγμα και τη μετάβαση στη μέση του MP3 (στα Windows
        # αργότερα από το «run»): το περιμένουμε κι αυτό, αντί να διαβάσουμε αμέσως.
        self.wait_ops((self.two,), "audio", mark, 10)
        run = self.ops(self.two.scenario_events(mark), "run")
        audio = self.ops(self.two.scenario_events(mark), "audio")
        position = run[0]["at"] / 1000 if run else 0
        ok = joined and position > 5 and audio and audio[0]["offset"] > 5
        sound = f"{audio[0]['offset']:.1f} s" if audio else "— (δεν ξεκίνησε ήχος)"
        return ok, f"ο {self.two.name} μπήκε στη μέση: θέση {position:.1f} s, ήχος από {sound}"

    def s10(self):
        mark = now_us()
        stopped = self.scenario("stop", "[Σενάρια] Διακοπή")
        got = self.wait_ops((self.one, self.two), "stop", mark, 5)
        whys = [self.ops(d.scenario_events(mark), "stop")[0]["why"] if got else "—"
                for d in (self.one, self.two)]
        # πριν από το τέλος: κανένας Client δεν είχε φτάσει μόνος του στο τέλος
        early = not any(self.ops(d.scenario_events(self.big_began), "end")
                        for d in (self.one, self.two))
        status = self.scenario("status", "Δεν τρέχει σενάριο")
        view, window = self.one.wait_window(
            lambda w: w["visible"] and w["stopped_view"] and w["footer"].startswith("Διακόπηκε"))
        ok = view and stopped and got and whys == ["stopped", "stopped"] and early and status
        if not ok:
            return False, (f"stop={stopped} clients={got} {whys} early={early} status={status} "
                           f"view={view} {window}")
        return ok, ("Διακοπή πριν από το τέλος· το παράθυρο δείχνει «Το σενάριο διακόπηκε από "
                    f"τη Διεύθυνση» και «{window['footer']}»")

    def s11(self):
        """Προγραμματισμένο για το επόμενο λεπτό (τουλάχιστον 20 s από τώρα): ξεκινά μόνο του."""
        time.sleep(1)
        now = datetime.now()
        target = (now + timedelta(minutes=1)).replace(second=0, microsecond=0)
        if (target - now).total_seconds() < 20:
            target += timedelta(minutes=1)
        siren = next(self.media.glob("σειρήνα.mp3"))
        code = self.put("Προγραμματισμένο", [
            {"type": "audio", "start": "run", "path": siren.name, "title": "Κουδούνι"}],
            schedule={"days": list(range(7)), "times": [target.strftime("%H:%M")]})
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and not all(
                "Προγραμματισμένο" in d.names() for d in (self.one, self.two)):
            time.sleep(0.5)
        arrived = all("Προγραμματισμένο" in d.names() for d in (self.one, self.two))
        print(f"    … αναμονή ως τις {target:%H:%M:%S} για την προγραμματισμένη έναρξη",
              flush=True)
        mark = self.m.director.mark()
        began = now_us()
        # Οι χρόνοι των Clients είναι monotonic (μs): η ώρα-στόχος στην ίδια κλίμακα.
        target_us = began + (target - datetime.now()).total_seconds() * 1e6
        wait = (target - datetime.now()).total_seconds()
        played = self.wait_ops((self.one, self.two), "audio", began, max(0.0, wait) + 10)
        late = 0.0
        if played:
            first = min(self.ops(d.scenario_events(began), "audio")[0]["t"]
                        for d in (self.one, self.two))
            late = (first - target_us) / 1e6
        logged = self.m.director.wait_for("[Προγραμματισμός] Έναρξη «Προγραμματισμένο»", since=mark,
                                          timeout=5) is not None
        done = self.wait_ops((self.one, self.two), "end", began, ALARM_SECONDS + 8)
        ok = code == 0 and arrived and played and logged and done and -1 <= late <= 3
        return ok, (f"ξεκίνησε μόνο του στις {target:%H:%M} (+{late:.1f} s) και στους δύο, "
                    f"χωρίς εντολή" if ok else
                    f"code={code} arrived={arrived} played={played} logged={logged} "
                    f"done={done} late={late:.1f}")

    def s12(self):
        time.sleep(1)
        path = self.m.registry.parent / "logs" / "announcements.jsonl"
        entries = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if item.get("kind") == "scenario":
                entries.append(item)
        hows = {item["name"]: item.get("how") for item in entries}
        expected = {"Δοκιμή εκτέλεσης": "done", "Μόνο Γ1": "done", "Με συνέχεια": "done",
                    "Μεγάλο": "stopped", "Προγραμματισμένο": "done"}
        sources = {item["name"]: item.get("source") for item in entries}
        good = all(device.process.seen("Traceback") is False for device in (self.one, self.two))
        alive = all(device.process.proc.poll() is None for device in (self.one, self.two))
        ok = hows == expected and sources.get("Προγραμματισμένο") == "schedule" and good \
            and alive and self.m.director.seen("Traceback") is False
        return ok, f"Ιστορικό: {hows}; χωρίς σφάλματα"

    def s13(self):
        rc, output = self.cli("export", "Δοκιμή εκτέλεσης", self.media / "δοκιμή.sics")
        rc2, output2 = self.cli("import", self.media / "δοκιμή.sics")
        names = self.cli("list")[1]
        ok = rc == 0 and rc2 == 0 and "Δοκιμή εκτέλεσης (2)" in names
        return ok, "εξαγωγή .sics και εισαγωγή ως «Δοκιμή εκτέλεσης (2)»"

    def s14(self):
        print("\n    ▶ Σενάριο «Δοκιμή εκτέλεσης» στα ηχεία: ήχος έναρξης και σειρήνα δύο φορές…",
              flush=True)
        self.scenario("run Δοκιμή εκτέλεσης", "Ξεκίνησε")
        time.sleep(START_SECONDS + 2 * ALARM_SECONDS + 1)
        answer = ask_yes_no("\nΑκούσατε ντιν-ντον και μετά τη σειρήνα (δύο φορές, χωρίς κενά "
                            "ή διπλό ήχο);")
        return answer == "ναι", f"απάντηση: {answer}"

    def run(self) -> int:
        steps = [
            ("Manager με δοκιμαστικό τόνο", self.s01),
            ("Δύο Clients σε δύο αίθουσες, εγκεκριμένοι και συνδεδεμένοι", self.s02),
            ("Νέα σενάρια φτάνουν στους Clients (μόνο όσα αφορούν την αίθουσα)", self.s03),
            ("Εκτέλεση: ήχος έναρξης, σειρήνα και εικόνα, συγχρονισμένα", self.s04),
            ("Ολοκλήρωση στη σωστή στιγμή, γραμμένη στον Manager", self.s05),
            ("Σενάριο μιας αίθουσας: η άλλη δεν κάνει τίποτα", self.s06),
            ("Χειροκίνητη συνέχεια (✋ και «Συνέχεια»)", self.s07),
            ("Ανακοίνωση ενώ τρέχει: παύση και χαμήλωμα", self.s08),
            ("Client που συνδέεται στη μέση μπαίνει στη σωστή θέση", self.s09),
            ("Διακοπή από τον Manager", self.s10),
            ("Προγραμματισμένο σενάριο ξεκινά μόνο του στην ώρα του", self.s11),
            ("Ιστορικό σεναρίων και σταθερότητα", self.s12),
            ("Εξαγωγή και εισαγωγή .sics", self.s13),
        ]
        if self.ear:
            steps.append(("Ακρόαση στα ηχεία (ερώτηση)", self.s14))
        try:
            for title, function in steps:
                self.step(title, function)
        finally:
            for device in (self.one, self.two):
                device.stop()
            self.m.stop()
        passed = sum(1 for _, ok, _ in self.results if ok)
        print(f"\nΣΥΝΟΛΟ: {passed}/{self.total} PASS", flush=True)
        return 0 if passed == self.total else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-ear", action="store_true",
                        help="χωρίς το τελευταίο βήμα (ακρόαση και ερώτηση)")
    parser.add_argument("--keep", action="store_true", help="κράτα τον προσωρινό φάκελο")
    args = parser.parse_args()
    root = Path(tempfile.mkdtemp(prefix="sch-intercom-scenarios-"))
    print(f"Προσωρινός φάκελος: {root}", flush=True)
    try:
        return LiveTest(root, not args.no_ear).run()
    finally:
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(main())
