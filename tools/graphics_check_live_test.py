"""Έλεγχος γραφικών του Client (#125): πραγματική δοκιμή, PASS/FAIL ανά βήμα.

Ένας προσωρινός Manager (δοκιμαστικός τόνος) και ένας Client **με tray** σε loopback, όπως
στο tools/popup_live_test. Ελέγχει:

- την πρώτη εκκίνηση (χωρίς προφίλ): ο έλεγχος τρέχει σε ξεχωριστή διεργασία και γράφει το
  προφίλ στο client-settings.json· τυπώνει κάρτα γραφικών, % CPU του «Φάσματος» και πρόταση·
- την επόμενη εκκίνηση (όπως μετά από ενημέρωση): το προφίλ μένει, ο έλεγχος δεν ξανατρέχει·
- τη χειροκίνητη επιλογή που κρατιέται όταν ο έλεγχος ξανατρέξει·
- την ανακοίνωση που σταματά τον έλεγχο (και τον ξανατρέχει στην επόμενη εκκίνηση)·
- το OpenGL λογισμικού (llvmpipe) και τη διεργασία που «σκάει» = «Απουσία OpenGL»·
- **σύγκριση** της CPU του κρυφού ελέγχου με το πραγματικό παράθυρο ανακοίνωσης στον ίδιο
  υπολογιστή, με τον ίδιο ήχο (τυπώνει τη διαφορά).

    python tools/graphics_check_live_test.py [--allow-software-gl] [--keep]

``--allow-software-gl``: μόνο σε μηχάνημα χωρίς κάρτα γραφικών (Xvfb + llvmpipe, το .sh το
βάζει μόνο του): το OpenGL λογισμικού μετρά σαν κανονικό, για να τρέξει η μέτρηση.
"""
from __future__ import annotations

import argparse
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

from client import graphics_check as gc  # noqa: E402
from client import popup as pp  # noqa: E402
from client import status as st  # noqa: E402
from tools.popup_live_test import LiveTest, WINDOWS  # noqa: E402
from tools.mtls_live_test import child_env  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
#: Όσο χρειάζεται ο έλεγχος: εκκίνηση Python/Qt + ζέσταμα + μέτρηση, με περιθώριο.
CHECK_WAIT = gc.TIMEOUT + 15
DELAY = "0.5"


class GraphicsLiveTest(LiveTest):
    def __init__(self, root: Path, *, allow_software: bool):
        super().__init__(root, eye=False, visible=True)
        self.total = 11
        self.allow_software = allow_software
        self.one.graphics_check = True
        self.base_env = {gc.SOFTWARE_OK_ENV: "1"} if allow_software else {}
        self.one.extra_env = dict(self.base_env)
        self.profile: dict | None = None
        self.compare: dict = {}

    # -------------------------------------------------------------- βοηθητικά
    def row(self, data: dict | None) -> dict:
        return next((r for r in (data or {}).get("window", {}).get("info_rows", [])
                     if r["label"] == "Animation"), {})

    def restart(self, settings: dict | None, *extra: str, env: dict | None = None,
                software_ok: bool = True):
        self.one.stop()
        if settings is None:
            self.one.settings_file.unlink(missing_ok=True)
        else:
            self.one.settings_file.write_text(json.dumps(settings), encoding="utf-8")
        self.one.extra_env = dict(self.base_env if software_ok else {}, **(env or {}))
        return self.start_client("--test-graphics-delay", DELAY, *extra)

    def wait_profile(self, timeout: float = CHECK_WAIT) -> dict | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            graphics = self.one.settings().get("graphics")
            data = self.one.dump() or {}
            if graphics and (data.get("animation") or {}).get("check") is None:
                return graphics
            time.sleep(0.2)
        return None

    def settled(self, timeout: float = 10.0) -> dict:
        """Το GUI έδειξε το αποτέλεσμα: η κατάσταση **και** η γραμμή των Ρυθμίσεων (το dump
        γράφεται και από άλλα σημεία, πριν από το refresh του παραθύρου)."""
        return self.wait(lambda d: d["animation"]["check"] is None
                         and "εξέλιξη" not in self.row(d).get("note", ""), timeout) or {}

    def checks_logged(self) -> int:
        return sum(1 for line in list(self.one.process.lines) if "Έλεγχος γραφικών (" in line)

    # -------------------------------------------------------------- βήματα
    def s02(self):
        """Πρώτη εκκίνηση: χωρίς προφίλ → έλεγχος → προφίλ, πρόταση, γραμμή Ρυθμίσεων."""
        mark = self.m.director.mark()
        code = self.one.enroll(self.m.cert)
        approved = self.approve(code, mark)
        self.restart(None)
        running = self.wait(lambda d: d["animation"]["check"] == st.CHECK_RUNNING, 10)
        profile = self.wait_profile()
        self.profile = profile
        data = self.settled()
        row = self.row(data)
        if not profile:
            return False, f"χωρίς προφίλ (εγκρίθηκε: {approved}, έτρεξε: {bool(running)})"
        suggestion = st.graphics_suggestion(profile)
        mode = (data or {}).get("animation", {}).get("mode")
        ok = approved and bool(running) and mode == suggestion and \
            row.get("value") == st.ANIMATION_LABELS[suggestion]
        return ok, (f"{gc.result_text(profile, limit=pp.CPU_LIMIT)} Ρυθμίσεις: "
                    f"{row.get('value', '—')} {row.get('note', '')}")

    def s03(self):
        """Επόμενη εκκίνηση (όπως μετά από ενημέρωση): ίδιο προφίλ, χωρίς νέο έλεγχο."""
        before = self.one.settings().get("graphics")
        self.restart(self.one.settings())
        time.sleep(float(DELAY) + 4)
        data = self.one.dump() or {}
        after = self.one.settings().get("graphics")
        logged = self.checks_logged()
        ok = before is not None and after == before and logged == 0 and \
            (data.get("animation") or {}).get("check") is None
        return ok, f"προφίλ ίδιο: {after == before}, νέοι έλεγχοι: {logged}"

    def s04(self):
        """Χειροκίνητη επιλογή αντίθετη στην πρόταση: κρατιέται και μετά από νέο έλεγχο."""
        suggestion = st.graphics_suggestion(self.profile)
        if suggestion is None or st.gl_missing(self.profile):
            return True, "SKIP: χωρίς OpenGL εδώ, το «Φάσμα» δεν επιλέγεται"
        other = pp.SIMPLE if suggestion == pp.SPECTRUM else pp.SPECTRUM
        self.restart({"animation_manual": other})          # χωρίς προφίλ → νέος έλεγχος
        profile = self.wait_profile()
        data = self.settled()
        settings = self.one.settings()
        row = self.row(data)
        new_suggestion = st.graphics_suggestion(profile)
        expected_note = (f"· ο έλεγχος προτείνει «{st.ANIMATION_LABELS[new_suggestion]}»"
                         if new_suggestion and new_suggestion != other else "")
        ok = (profile is not None and settings.get("animation_manual") == other
              and data.get("animation", {}).get("mode") == other
              and row.get("note") == expected_note)
        return ok, (f"επιλογή «{st.ANIMATION_LABELS[other]}» μένει· Ρυθμίσεις: "
                    f"{row.get('value', '—')} {row.get('note', '')}")

    def s05(self):
        """Ανακοίνωση στη μέση του ελέγχου: σταματά αμέσως, χωρίς προφίλ."""
        self.restart(None)
        running = self.wait(lambda d: d["animation"]["check"] == st.CHECK_RUNNING, 10)
        time.sleep(1.5)                                     # η διεργασία ελέγχου τρέχει
        began = self.announce(talk=1.0)
        stopped = self.wait(lambda d: d["animation"]["check"] == st.CHECK_STOPPED, 10)
        self.closed_after(began)
        settings = self.one.settings()
        stopped_log = self.one.process.seen("διακόπηκε από ανακοίνωση")
        ok = bool(running) and bool(stopped) and settings.get("graphics") is None and stopped_log
        return ok, (f"έτρεχε: {bool(running)}, σταμάτησε: {bool(stopped)}, προφίλ: "
                    f"{settings.get('graphics')}")

    def s06(self):
        """Μετά τη διακοπή: ο έλεγχος ξανατρέχει στην επόμενη εκκίνηση."""
        self.restart(self.one.settings())
        profile = self.wait_profile()
        return profile is not None, (gc.result_text(profile, limit=pp.CPU_LIMIT)
                                     if profile else "χωρίς προφίλ")

    def s07(self):
        """OpenGL λογισμικού (llvmpipe) = «Απουσία OpenGL», η κάρτα «Φάσμα» δεν επιλέγεται."""
        env = {gc.FAKE_RENDERER_ENV: "llvmpipe (LLVM 15.0.7, 256 bits)"}
        self.restart({"animation_manual": pp.SPECTRUM}, env=env, software_ok=False)
        profile = self.wait_profile()
        data = self.settled()
        row = self.row(data)
        settings = self.one.settings()
        ok = (profile is not None and profile["result"] == st.GRAPHICS_NO_GL
              and profile["software"] and data.get("animation", {}).get("mode") == pp.SIMPLE
              and row.get("note") == f"· {st.NO_GL_TEXT}"
              and settings.get("animation_manual") == pp.SPECTRUM)
        return ok, (f"{gc.result_text(profile, limit=pp.CPU_LIMIT) if profile else '—'} "
                    f"Ρυθμίσεις: {row.get('value', '—')} {row.get('note', '')}")

    def s08(self):
        """Η διεργασία ελέγχου «σκάει»: ο Client μένει, «Απουσία OpenGL»."""
        self.restart(None, env={gc.CRASH_ENV: "1"})
        profile = self.wait_profile()
        alive = self.one.process.proc.poll() is None
        ok = profile is not None and profile["result"] == st.GRAPHICS_CRASH and alive
        return ok, (f"προφίλ: {(profile or {}).get('result')}, ο Client τρέχει: "
                    f"{'ναι' if alive else 'όχι'}")

    def s09(self):
        """Μετά από «Απουσία OpenGL», νέος έλεγχος με κάρτα γραφικών επαναφέρει την πρόταση."""
        self.restart(None)
        profile = self.wait_profile()
        if profile is None:
            return False, "χωρίς προφίλ"
        data = self.settled()
        ok = data.get("animation", {}).get("mode") == st.effective_animation(None, profile)
        return ok, gc.result_text(profile, limit=pp.CPU_LIMIT)

    def measure(self, visible: bool, seconds: float = gc.SECONDS) -> dict | None:
        out = self.root / f"compare-{'visible' if visible else 'hidden'}.json"
        env = child_env()
        env.pop("QT_QPA_PLATFORM", None)
        env.update(self.base_env)
        command = [sys.executable, "-m", "client.graphics_check", "--out", str(out),
                   "--seconds", f"{seconds:g}"]
        if visible:
            command.append("--visible")
        subprocess.run(command, cwd=str(ROOT), env=env, timeout=gc.TIMEOUT + 30,
                       stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        try:
            return json.loads(out.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def s10(self):
        """Σύγκριση CPU: κρυφός έλεγχος και πραγματικό παράθυρο, ίδιος ήχος, ίδιος υπολογιστής."""
        self.one.stop()
        hidden = self.measure(False)
        visible = self.measure(True)
        self.compare = {"hidden": hidden, "visible": visible}
        if not hidden or not visible:
            return False, f"κρυφό: {hidden}, ορατό: {visible}"
        if hidden["result"] != "measured" or visible["result"] != "measured":
            return True, (f"SKIP: χωρίς OpenGL εδώ (κρυφό: {hidden['result']}, "
                          f"ορατό: {visible['result']})")
        difference = visible["percent"] - hidden["percent"]
        same = (hidden["percent"] > pp.CPU_LIMIT) == (visible["percent"] > pp.CPU_LIMIT)
        return hidden["fps"] >= 15 and visible["fps"] >= 15, (
            f"κρυφό {hidden['percent']:.1f}% ({hidden['fps']:.0f} καρέ/s, {hidden['size']}) · "
            f"παράθυρο {visible['percent']:.1f}% ({visible['fps']:.0f} καρέ/s, "
            f"{visible['size']}) · διαφορά {difference:+.1f} μονάδες, {hidden['cpus']} πυρήνες· "
            f"ίδια πρόταση με όριο {pp.CPU_LIMIT:.0f}%: {'ναι' if same else 'ΟΧΙ'}")

    def s11(self):
        process = self.one.process
        good = process is None or not process.seen("Traceback")
        return good, "χωρίς σφάλματα στον Client"

    def run(self) -> int:
        steps = [
            ("Manager με δοκιμαστικό τόνο", self.s01),
            ("Πρώτη εκκίνηση: έλεγχος σε ξεχωριστή διεργασία, προφίλ και πρόταση", self.s02),
            ("Επόμενη εκκίνηση (σαν ενημέρωση): χωρίς νέο έλεγχο", self.s03),
            ("Η χειροκίνητη επιλογή κρατιέται μετά από νέο έλεγχο", self.s04),
            ("Ανακοίνωση στη μέση: ο έλεγχος σταματά αμέσως", self.s05),
            ("Ο έλεγχος ξανατρέχει στην επόμενη εκκίνηση", self.s06),
            ("OpenGL λογισμικού (llvmpipe) = «Απουσία OpenGL»", self.s07),
            ("Η διεργασία ελέγχου «σκάει»: ο Client μένει, «Απουσία OpenGL»", self.s08),
            ("Νέος έλεγχος επαναφέρει την πρόταση", self.s09),
            ("Σύγκριση CPU: κρυφός έλεγχος και πραγματικό παράθυρο", self.s10),
            ("Ο Client έμεινε χωρίς σφάλματα", self.s11),
        ]
        try:
            for title, function in steps:
                self.step(title, function)
        finally:
            self.one.stop()
            self.m.stop()
        passed = sum(1 for _, ok, _ in self.results if ok)
        print(f"\nΣΥΝΟΛΟ: {passed}/{self.total} PASS", flush=True)
        return 0 if passed == self.total else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--allow-software-gl", action="store_true",
                        help="μόνο χωρίς κάρτα γραφικών (Xvfb): το llvmpipe μετρά κανονικά")
    parser.add_argument("--keep", action="store_true", help="κράτα τον προσωρινό φάκελο")
    args = parser.parse_args()
    if not WINDOWS and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        parser.exit(2, "Χρειάζεται οθόνη (OpenGL): τρέξτε tools/graphics_check_live_test.sh "
                       "(ανοίγει Xvfb) ή ορίστε DISPLAY.\n")
    root = Path(tempfile.mkdtemp(prefix="sch-intercom-graphics-"))
    print(f"Προσωρινός φάκελος: {root}", flush=True)
    try:
        return GraphicsLiveTest(root, allow_software=args.allow_software_gl).run()
    finally:
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(main())
