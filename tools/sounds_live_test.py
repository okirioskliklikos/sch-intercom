"""Ζωντανή ανακοίνωση Α1: πραγματική δοκιμή ήχων ανακοινώσεων, 13 βήματα PASS/FAIL, loopback.

Ένας προσωρινός Manager (δοκιμαστικός τόνος, θύρα ήχων/ενημερώσεων) και δύο Clients σε δύο
αίθουσες. Οι αλλαγές ήχων γίνονται με ``python -m director.sounds`` όσο τρέχει ο Manager
(ίδια αποθήκευση με την καρτέλα Ρυθμίσεις → «Ήχοι»)· η κάλυψη αιθουσών διαβάζεται με την
εντολή ``sounds`` του Manager. Το τελευταίο βήμα παίζει τους τρεις προκαθορισμένους ήχους
στα ηχεία αυτού του υπολογιστή («Ακρόαση») και ρωτά αν ακούστηκαν (--no-ear: παράλειψη).

    python tools/sounds_live_test.py [--no-ear] [--keep]
"""
from __future__ import annotations

import argparse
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

from shared import default_sounds as ds  # noqa: E402
from tests.test_sounds import long_mp3  # noqa: E402
from tools.client_tray_live_test import ToneMachine  # noqa: E402
from tools.manager_role_live_test import ROOM, TestDevice  # noqa: E402
from tools.mtls_live_test import JOINED, ROOT, Process, child_env  # noqa: E402

ROOM2 = "C2627-Γ2"
UPDATE_PORT = 52060
DOWNLOADED = "[Ήχοι] Λήφθηκε ήχος"


class SoundMachine(ToneMachine):
    """Manager με δοκιμαστικό τόνο και δική του θύρα ήχων/ενημερώσεων."""

    def start(self) -> Process:
        self.director = Process([
            "-m", "director.main", *self.paths(), "--host", "127.0.0.1",
            "--port", str(self.port), "--discovery-port", str(self.discovery),
            "--enrollment-port", str(self.enrollment), "--update-port", str(UPDATE_PORT),
            "--director-id-file", str(self.dir / "director.id"),
            "--watch-port", str(self.watch), "--extra-beacon-port", str(self.extra),
            "--start-check-seconds", "3", "--test-tone", "440"],
            label=f"Manager {self.dir.name}")
        if self.director.wait_for("[Ενημερώσεις] Ενεργή TLS θύρα", timeout=40) is None:
            raise RuntimeError(f"Δεν εκκίνησε ο {self.dir.name}")
        # Ο τόνος παίζει συνεχώς· χωρίς παραλήπτες δεν υπάρχει «ανακοίνωση» (οι Clients δεν
        # κατεβάζουν ήχους όσο παίζει ανακοίνωση, όπως και τις ενημερώσεις).
        self.command("none", "")
        return self.director


class SoundDevice(TestDevice):
    def args(self, trust: Path) -> list[str]:
        return [*super().args(trust), "--update-port", str(UPDATE_PORT)]

    @property
    def cache(self) -> Path:
        return self.dir / "sounds"

    def assignment(self) -> dict:
        try:
            return json.loads((self.cache / "sounds.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def has(self, digest: str) -> bool:
        path = self.cache / f"{digest}.mp3"
        return path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest


class LiveTest:
    def __init__(self, root: Path, ear: bool):
        self.root = root
        self.ear = ear
        self.total = 13 if ear else 12
        self.m = SoundMachine(root, "manager", 52055, 52056, 52059, 52057, 52067)
        self.one = SoundDevice(root, "Board1").use(self.m)
        self.two = SoundDevice(root, "Board2").use(self.m)
        self.files = root / "mp3"
        self.files.mkdir()
        # Δικοί μας «ήχοι»: έγκυρα MP3 από τα frames των προκαθορισμένων.
        self.end_mp3 = long_mp3(self.files, 1, "λήξη-σχολική.mp3")             # ~6,7 s
        self.start_mp3 = self.files / "έναρξη-μεγάλη.mp3"                       # >256 KB
        self.start_mp3.write_bytes(ds.default_path("start").read_bytes() * 5)
        self.too_long = long_mp3(self.files, 3, "πολύ-μεγάλη.mp3")              # ~20 s
        self.not_mp3 = self.files / "ήχος.wav"
        self.not_mp3.write_bytes(b"RIFF\0\0\0\0WAVE")
        self.results: list[tuple[str, bool, str]] = []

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

    def sounds_cli(self, *args: str) -> tuple[int, str]:
        done = subprocess.run([sys.executable, "-m", "director.sounds", "--registry-file",
                               str(self.m.registry), *map(str, args)],
                              cwd=ROOT, env=child_env(), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60)
        output = (done.stdout + done.stderr).strip()
        for line in output.splitlines():
            print(f"    [director.sounds] {line}", flush=True)
        return done.returncode, output

    def manifest(self) -> dict:
        from director.sounds import SoundStore, sounds_dir
        return SoundStore(sounds_dir(self.m.dir)).manifest()

    def coverage(self, expected: dict[str, str], timeout: float = 20.0) -> tuple[bool, str]:
        """Εντολή «sounds» μέχρι κάθε ρόλος να δείχνει το αναμενόμενο «ok/total»."""
        deadline = time.monotonic() + timeout
        seen = ""
        while time.monotonic() < deadline:
            mark = self.m.director.mark()
            self.m.director.send("sounds")
            lines = []
            for role in ds.ROLES:
                line = self.m.director.wait_for(f"[Ήχοι] {role}:", since=mark, timeout=5)
                lines.append(line or "")
            seen = " | ".join(line.split("[Ήχοι] ")[-1] for line in lines)
            if all(f"{role}: {value} " in line
                   for (role, value), line in zip(expected.items(), lines)):
                return True, seen
            time.sleep(1)
        return False, seen

    def start(self, device: SoundDevice) -> Process:
        process = device.start(self.m.cert)
        if self.m.director.wait_for(device.client_id, JOINED, since=self.joined_mark,
                                    timeout=40) is None:
            raise RuntimeError(f"Ο {device.name} δεν συνδέθηκε")
        return process

    def wait_files(self, device: SoundDevice, manifest: dict, timeout: float = 30.0) -> bool:
        wanted = [entry["sha256"] for entry in manifest.values()
                  if entry["sha256"] not in ds.default_hashes()]
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if device.assignment() == manifest and all(device.has(d) for d in wanted):
                return True
            time.sleep(0.3)
        return False

    def approve(self, device: SoundDevice, code: str, mark: int) -> bool:
        line = self.m.director.wait_for("Νέο αίτημα", f"| {ROOM} | {device.name}", since=mark,
                                        timeout=15)
        if line is None:
            return False
        short = line.split("Νέο αίτημα")[1].split("|")[0].strip()
        return self.m.command(f"approve {short} {code}", "Εγκρίθηκε:")

    # -------------------------------------------------------------- βήματα
    def s01(self):
        ok = self.m.create_identity()
        self.m.start()
        return ok, f"Manager 127.0.0.1:52055, θύρα ήχων/ενημερώσεων {UPDATE_PORT}"

    def s02(self):
        approved = []
        for device in (self.one, self.two):
            mark = self.m.director.mark()
            code = device.enroll(self.m.cert)
            approved.append(self.approve(device, code or "", mark))
        moved = self.m.command(f"set-room {self.two.client_id} {ROOM2}", ROOM2)
        self.joined_mark = self.m.director.mark()
        self.start(self.one)
        self.start(self.two)
        return all(approved) and moved, f"{self.one.name} στην {ROOM}, {self.two.name} στην {ROOM2}"

    def s03(self):
        manifest = self.manifest()
        same = all(self.wait_files(device, manifest) for device in (self.one, self.two))
        quiet = not any(device.process.seen(DOWNLOADED) for device in (self.one, self.two))
        covered, text = self.coverage({role: "2/2" for role in ds.ROLES})
        return same and quiet and covered, f"χωρίς λήψη (υπάρχουν στην εγκατάσταση) · {text}"

    def s04(self):
        long_rc, long_out = self.sounds_cli("set", "end", self.too_long)
        wav_rc, wav_out = self.sounds_cli("set", "start", self.not_mp3)
        unchanged = self.manifest() == {role: ds.default_entry(role) for role in ds.ROLES}
        ok = (long_rc == 2 and "όριο 0:15" in long_out and wav_rc == 2
              and "δεν είναι MP3" in wav_out and unchanged)
        return ok, "μεγάλη διάρκεια και .wav απορρίφθηκαν· οι ήχοι έμειναν ίδιοι"

    def s05(self):
        marks = {device.name: device.process.mark() for device in (self.one, self.two)}
        director_mark = self.m.director.mark()
        rc, _ = self.sounds_cli("set", "end", self.end_mp3)
        pushed = self.m.director.wait_for("Νέοι ήχοι", since=director_mark, timeout=15)
        manifest = self.manifest()
        got = all(self.wait_files(device, manifest) for device in (self.one, self.two))
        logged = all(device.process.wait_for(DOWNLOADED, since=marks[device.name], timeout=5)
                     for device in (self.one, self.two))
        return rc == 0 and pushed is not None and got and bool(logged), \
            "ο Manager έστειλε τη λίστα· και οι δύο κατέβασαν τον ήχο λήξης (SHA-256 OK)"

    def s06(self):
        return self.coverage({"start": "2/2", "end": "2/2", "alarm": "2/2"})

    def s07(self):
        self.two.stop()
        rc, _ = self.sounds_cli("set", "start", self.start_mp3)
        manifest = self.manifest()
        got = self.wait_files(self.one, manifest)
        covered, text = self.coverage({"start": "1/1", "end": "1/1", "alarm": "1/1"})
        return rc == 0 and got and covered, \
            f"{self.two.name} κλειστός: μετρά μόνο η ενεργή αίθουσα · {text}"

    def s08(self):
        mark = self.m.director.mark()
        self.joined_mark = mark
        self.start(self.two)
        got = self.wait_files(self.two, self.manifest())
        covered, text = self.coverage({"start": "2/2", "end": "2/2", "alarm": "2/2"})
        return got and covered, f"στη σύνδεση κατέβασε τον νέο ήχο έναρξης (>256 KB) · {text}"

    def s09(self):
        self.joined_mark = self.m.director.mark()
        process = self.start(self.one)
        mark = process.mark()
        time.sleep(6)
        quiet = not process.seen(DOWNLOADED, since=mark)
        covered, text = self.coverage({"start": "2/2", "end": "2/2", "alarm": "2/2"})
        return quiet and covered, f"επανεκκίνηση: καμία νέα λήψη · {text}"

    def s10(self):
        self.two.stop()
        digest = self.manifest()["end"]["sha256"]
        (self.two.cache / f"{digest}.mp3").write_bytes(b"corrupted")
        self.joined_mark = self.m.director.mark()
        process = self.start(self.two)
        line = process.wait_for(DOWNLOADED, digest[:12], timeout=30)
        once = sum(1 for text in process.lines if DOWNLOADED in text) == 1
        return line is not None and once and self.two.has(digest), \
            "αλλοιωμένο αρχείο σβήστηκε στην εκκίνηση και ξανακατέβηκε μόνο αυτό"

    def s11(self):
        digest = self.manifest()["end"]["sha256"]
        rc, _ = self.sounds_cli("default", "end")
        manifest = self.manifest()
        got = all(self.wait_files(device, manifest) for device in (self.one, self.two))
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and any(
                (device.cache / f"{digest}.mp3").exists() for device in (self.one, self.two)):
            time.sleep(0.3)
        removed = not any((device.cache / f"{digest}.mp3").exists()
                          for device in (self.one, self.two))
        return rc == 0 and got and removed and manifest["end"] == ds.default_entry("end"), \
            "«Προεπιλογή»: προκαθορισμένος ήχος λήξης, το παλιό αρχείο σβήστηκε στους Clients"

    def s12(self):
        start = self.manifest()["start"]
        self.m.stop()
        self.joined_mark = 0
        self.m.start()
        joined = all(self.m.director.wait_for(device.client_id, JOINED, timeout=60)
                     for device in (self.one, self.two))
        covered, text = self.coverage({"start": "2/2", "end": "2/2", "alarm": "2/2"})
        return (joined and covered and self.manifest()["start"] == start), \
            f"μετά την επανεκκίνηση του Manager ο δικός μας ήχος έμεινε · {text}"

    def s13(self):
        from director.sounds_view import LocalPlayer
        player = LocalPlayer()
        for role in ds.ROLES:
            print(f"    ▶ {ds.ROLE_TITLES[role]} ({ds.DEFAULT_LABELS[role]})…", flush=True)
            player.play(ds.default_path(role))
            while player.progress is not None:
                time.sleep(0.1)
            time.sleep(0.5)
        answer = input("\nΑκούσατε καθαρά τρεις ήχους (ντιν-ντον, ντον-ντιν, σειρήνα); "
                       "[ν/ο]: ").strip().lower()
        return answer in ("ν", "n", "y", "ναι", "yes"), f"απάντηση: {answer or '—'}"

    def run(self) -> int:
        steps = [
            ("Manager με θύρα ήχων", self.s01),
            ("Δύο Clients σε δύο αίθουσες, εγκεκριμένοι και συνδεδεμένοι", self.s02),
            ("Προκαθορισμένοι ήχοι: καμία λήψη, 2/2 ενεργές αίθουσες", self.s03),
            ("Απόρριψη αρχείου (διάρκεια, όχι MP3)", self.s04),
            ("Αλλαγή ήχου λήξης: λήψη στους συνδεδεμένους με έλεγχο SHA-256", self.s05),
            ("Κάλυψη αιθουσών μετά την αλλαγή", self.s06),
            ("Κλειστός υπολογιστής: μετράνε μόνο οι ενεργές αίθουσες", self.s07),
            ("Σύνδεση αργότερα: λήψη του ήχου που έλειπε", self.s08),
            ("Επανεκκίνηση Client: καμία περιττή λήψη", self.s09),
            ("Αλλοιωμένο αρχείο στον Client: ξανακατεβαίνει", self.s10),
            ("«Προεπιλογή»: επιστροφή στον προκαθορισμένο", self.s11),
            ("Επανεκκίνηση Manager: οι ήχοι μένουν", self.s12),
        ]
        if self.ear:
            steps.append(("Ακρόαση στα ηχεία αυτού του υπολογιστή (ερώτηση)", self.s13))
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
    root = Path(tempfile.mkdtemp(prefix="sch-intercom-sounds-"))
    print(f"Προσωρινός φάκελος: {root}", flush=True)
    try:
        return LiveTest(root, not args.no_ear).run()
    finally:
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(main())
