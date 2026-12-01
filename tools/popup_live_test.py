"""Ζωντανή ανακοίνωση Α3: πραγματική δοκιμή του παραθύρου ανακοίνωσης, PASS/FAIL ανά βήμα.

Ένας προσωρινός Manager (δοκιμαστικός τόνος αντί για μικρόφωνο) και ένας Client **με tray**,
σε loopback. Οι ανακοινώσεις γίνονται με την εντολή ``announce`` του Manager (ήχος έναρξης →
φωνή → ήχος λήξης). Ο Client γράφει με τα κρυφά ``--status-dump`` και ``--test-report`` τι
έδειξε το παράθυρο (πότε άνοιξε/έκλεισε, καρέ, animation, μέτρηση CPU) και πότε έπαιξε κάθε
ήχος· η δοκιμή τα συγκρίνει.

Το «Φάσμα» ζωγραφίζεται σε GPU (OpenGL)· η δοκιμή τυπώνει ποιον οδηγό βρήκε (renderer/vendor,
π.χ. «llvmpipe» = χωρίς πραγματική κάρτα γραφικών) και την CPU του Client με «Φάσμα». Χρειάζεται
οθόνη: στα Windows το παράθυρο εμφανίζεται κανονικά, στο Linux τρέχει στο $DISPLAY (το .sh
ανοίγει Xvfb αν δεν υπάρχει). Στα Windows ανοίγει και το Σημειωματάριο και ελέγχεται ότι το
παράθυρο ανακοίνωσης **παίρνει** την εστίαση και ότι το ✕ (WM_CLOSE) δεν το κλείνει όσο παίζει η
ανακοίνωση (απόφαση χρήστη 1/12/2026). Το τελευταίο βήμα ρωτά αν το animation κινήθηκε με τον ήχο (μόνο Windows).

    python tools/popup_live_test.py [--no-eye] [--keep]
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

from client import popup as pp  # noqa: E402
from client import status as st  # noqa: E402
from shared.ui.offscreen import windows_fonts_dir  # noqa: E402
from tools.chime_live_test import START_SECONDS, ChimeDevice, now_us  # noqa: E402
from tools.manager_role_live_test import ROOM  # noqa: E402
from tools.mtls_live_test import JOINED, Process, child_env  # noqa: E402
from tools.sounds_live_test import SoundMachine  # noqa: E402
from tools import sounds_live_test  # noqa: E402

UPDATE_PORT = 52260
sounds_live_test.UPDATE_PORT = UPDATE_PORT      # δικές του θύρες, ανεξάρτητες από Α1/Α2
WINDOWS = sys.platform.startswith("win")
POPUP_TITLE = pp.TITLE
TALK = 5.0          # δευτερόλεπτα φωνής στις ανακοινώσεις που μετρούν CPU


# --- Windows: ενεργό παράθυρο ---------------------------------------------------------------
def foreground() -> tuple[int, str, str]:
    """(hwnd, κλάση, τίτλος) του ενεργού παραθύρου (μόνο Windows)."""
    import ctypes
    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()
    name = ctypes.create_unicode_buffer(256)
    title = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, name, 256)
    user32.GetWindowTextW(hwnd, title, 256)
    return int(hwnd or 0), name.value, title.value


NOTEPAD_CLASS = "Notepad"


def bring_to_front(hwnd: int) -> None:
    """SetForegroundWindow από διεργασία που δεν είναι η ενεργή: τα Windows το αρνούνται
    (π.χ. όταν είναι ανοιχτό το μενού του tray). Πάτημα Alt και σύνδεση με το νήμα του
    ενεργού παραθύρου για μια στιγμή, όπως κάνει και ο Client."""
    import ctypes
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.keybd_event(0x12, 0, 0, 0)               # Alt κάτω
    user32.keybd_event(0x12, 0, 2, 0)               # Alt πάνω
    current = user32.GetForegroundWindow()
    theirs = user32.GetWindowThreadProcessId(current, None)
    ours = kernel32.GetCurrentThreadId()
    attached = bool(theirs and theirs != ours and user32.AttachThreadInput(ours, theirs, True))
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(ours, theirs, False)


def activate_notepad(timeout: float = 10.0) -> tuple[int, str, str]:
    """Περιμένει το παράθυρο του Σημειωματαρίου και το κάνει ενεργό (αλλιώς ο έλεγχος του
    βήματος 4 θα μετρούσε ό,τι άλλο ήταν ενεργό, π.χ. το μενού του tray)."""
    import ctypes
    user32 = ctypes.windll.user32
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        hwnd = user32.FindWindowW(NOTEPAD_CLASS, None)
        if hwnd:
            user32.ShowWindow(hwnd, 9)              # SW_RESTORE
            bring_to_front(hwnd)
            time.sleep(0.3)
            current = foreground()
            if current[1] == NOTEPAD_CLASS:
                time.sleep(1.0)                     # σταθεροποίηση πριν από την ανακοίνωση
                return foreground()
        time.sleep(0.2)
    return foreground()


def announcement_cpu(events: list[dict]) -> tuple[float, float] | None:
    """(% CPU του Client, δευτερόλεπτα) από τον ήχο έναρξης ως τον ήχο λήξης, από το «cpu»
    των γεγονότων του --test-report: ίδιο παράθυρο χρόνου με ή χωρίς παράθυρο ανακοίνωσης."""
    chimes = {e.get("role"): e for e in events if e["ev"] == "chime" and "cpu" in e}
    start, end = chimes.get("start"), chimes.get("end")
    if start is None or end is None or end["t"] <= start["t"]:
        return None
    wall = (end["t"] - start["t"]) / 1e6
    return 100.0 * (end["cpu"] - start["cpu"]) / 1e6 / (wall * (os.cpu_count() or 1)), wall


def usage_text(data: dict | None) -> str:
    """CPU του Client σε όλη την εμφάνιση του «Απλού»: μόνο πληροφορία, χωρίς όριο."""
    usage = ((data or {}).get("popup") or {}).get("usage")
    if not usage:
        return "CPU —"
    seconds, percent = usage
    return f"CPU του Client με «Απλό»: {percent:.1f}% σε {seconds:.0f} s, {os.cpu_count()} πυρήνες"


class PopupDevice(ChimeDevice):
    """Client με tray και ``--status-dump`` (offscreen ή στην οθόνη)."""

    visible = True
    extra: list[str] = []

    @property
    def dump_file(self) -> Path:
        return self.dir / "status-dump.json"

    @property
    def settings_file(self) -> Path:
        return self.dir / "client-settings.json"

    def env(self) -> dict:
        env = child_env()
        env.pop(st.NO_TRAY_ENV, None)
        if self.visible:
            env.pop("QT_QPA_PLATFORM", None)     # πραγματική οθόνη: OpenGL για το «Φάσμα»
        else:
            env["QT_QPA_PLATFORM"] = "offscreen"
            fonts = windows_fonts_dir()
            if fonts:
                env.setdefault("QT_QPA_FONTDIR", fonts)
        return env

    def start(self, trust: Path) -> Process:
        self.stop()
        self.dump_file.unlink(missing_ok=True)
        self.process = Process(["-m", "client.main", *self.args(trust), "--room", ROOM,
                                "--test-report", str(self.report),
                                "--status-dump", str(self.dump_file), *self.extra],
                               label=f"Client {self.name}", env=self.env())
        self.process.wait_for("Client ID:", timeout=30)
        return self.process

    def dump(self) -> dict | None:
        try:
            return json.loads(self.dump_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def settings(self) -> dict:
        try:
            return json.loads(self.settings_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}


class LiveTest:
    def __init__(self, root: Path, *, eye: bool, visible: bool):
        self.root = root
        self.eye = eye
        self.visible = visible
        self.total = 14 if eye else 13
        self.m = SoundMachine(root, "manager", 52255, 52256, 52259, 52257, 52267)
        self.one = PopupDevice(root, "Board1").use(self.m)
        self.one.visible = visible
        self.results: list[tuple[str, bool, str]] = []
        self.joined_mark = 0
        self.first: dict = {}
        self.focus: dict = {}
        self.load: dict = {}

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

    def start_client(self, *extra: str) -> Process:
        self.one.extra = list(extra)
        self.joined_mark = self.m.director.mark()
        process = self.one.start(self.m.cert)
        if self.m.director.wait_for(self.one.client_id, JOINED, since=self.joined_mark,
                                    timeout=40) is None:
            raise RuntimeError(f"Ο {self.one.name} δεν συνδέθηκε")
        return process

    def approve(self, code: str, mark: int) -> bool:
        line = self.m.director.wait_for("Νέο αίτημα", f"| {ROOM} | {self.one.name}", since=mark,
                                        timeout=15)
        if line is None:
            return False
        short = line.split("Νέο αίτημα")[1].split("|")[0].strip()
        return self.m.command(f"approve {short} {code}", "Εγκρίθηκε:")

    def popup(self) -> dict:
        return (self.one.dump() or {}).get("popup") or {}

    def wait(self, check, timeout: float = 15.0) -> dict | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            data = self.one.dump()
            try:
                if data is not None and check(data):
                    return data
            except (KeyError, TypeError):
                pass
            time.sleep(0.1)
        return None

    def announce(self, *, talk: float = 2.0, watch=None) -> int:
        """Ολόκληρη ανακοίνωση· ``watch()`` καλείται συνεχώς όσο διαρκεί."""
        began = now_us()
        if not self.m.command("announce", "Ανακοίνωση σε"):
            raise RuntimeError("Η εντολή announce δεν απάντησε")
        until = time.monotonic() + START_SECONDS + talk
        while time.monotonic() < until:
            if watch is not None:
                watch()
            time.sleep(0.1)
        if not self.m.command("announce stop", "Λήξη ανακοίνωσης"):
            raise RuntimeError("Η εντολή announce stop δεν απάντησε")
        return began

    def closed_after(self, began: int, timeout: float = 15.0) -> dict | None:
        return self.wait(lambda d: d["popup"]["closed_t"] is not None
                         and d["popup"]["opened_t"] >= began and not d["popup"]["visible"],
                         timeout)

    def chimes(self, began: int) -> dict:
        events = self.one.events(began)
        chimes = [e for e in events if e["ev"] == "chime"]
        plays = [e["t"] for e in events if e["ev"] == "play"]
        return {"start": next((e for e in chimes if e["role"] == "start"), None),
                "end": next((e for e in chimes if e["role"] == "end"), None),
                "cancel": next((e for e in events if e["ev"] == "chime-cancel"), None),
                "first": min(plays) if plays else None}

    # -------------------------------------------------------------- βήματα
    def s01(self):
        ok = self.m.create_identity()
        self.m.start()
        return ok, "Manager 127.0.0.1:52255 με δοκιμαστικό τόνο"

    def s02(self):
        mark = self.m.director.mark()
        code = self.one.enroll(self.m.cert)
        approved = self.approve(code or "", mark)
        self.start_client()
        data = self.wait(lambda d: any(r["label"] == "Animation"
                                       for r in d["window"]["info_rows"]))
        row = next((r for r in (data or {}).get("window", {}).get("info_rows", [])
                    if r["label"] == "Animation"), {})
        gl = (data or {}).get("gl")
        self.gl = gl
        ok = approved and row.get("value") == "Φάσμα" and data["popup"] is not None and bool(gl)
        where = (f"OpenGL: {gl['renderer']} | {gl['vendor']} | {gl['version']}" if gl
                 else "ΧΩΡΙΣ OpenGL")
        return ok, f"Animation: {row.get('value', '—')} · {where}"

    def s03(self):
        notepad = None
        if WINDOWS and self.visible:
            notepad = subprocess.Popen(["notepad.exe"])
            self.focus["before"] = activate_notepad()
            self.focus["during"] = set()

        self.focus.setdefault("during", set())
        self.focus["active"] = False

        def watch():
            popup = self.popup()
            if not popup.get("visible"):
                return
            self.focus["active"] = self.focus["active"] or bool(popup.get("active"))
            if WINDOWS and self.visible:
                current = foreground()
                self.focus["during"].add(current)
                if current[2] == POPUP_TITLE and not self.focus.get("close_sent"):
                    # Σαν να πάτησε κάποιος το ✕ όσο παίζει η ανακοίνωση.
                    import ctypes
                    ctypes.windll.user32.PostMessageW(current[0], 0x0010, 0, 0)   # WM_CLOSE
                    self.focus["close_sent"] = True

        try:
            began = self.announce(talk=TALK, watch=watch)
            data = self.closed_after(began)
        finally:
            if notepad is not None:
                notepad.kill()
        info = self.chimes(began)
        self.first = {"began": began, "data": data, "info": info}
        self.load["spectrum"] = announcement_cpu(self.one.events(began))
        if data is None or info["start"] is None or info["first"] is None:
            return False, f"λείπουν στοιχεία: popup={self.popup()} ήχοι={info}"
        opened = data["popup"]["opened_t"]
        after_start = (opened - info["start"]["t"]) / 1e6
        before_voice = (info["first"] - opened) / 1e6
        # Το συμβάν «chime» γράφεται αφού ανοίξει η ροή ήχου· στα Windows αυτό (και η πρώτη
        # αποκωδικοποίηση του MP3) παίρνει ~0.4 s, ενώ το παράθυρο ανοίγει με την εντολή.
        ok = -0.8 <= after_start <= 1.0 and before_voice > 1.5 and \
            data["popup"]["mode"] == pp.SPECTRUM
        popup = data["popup"]
        screen = popup.get("screen") or ["?", "?"]
        return ok, (f"άνοιξε {after_start:+.2f} s από τον ήχο έναρξης, {before_voice:.2f} s "
                    f"πριν από τη φωνή, «{pp.LABELS[popup['mode']]}»· οθόνη "
                    f"{screen[0]}×{screen[1]} → παράθυρο {popup['width']}×{popup['height']}")

    def s04(self):
        data = self.first.get("data") or {}
        blocked = (data.get("popup") or {}).get("close_blocked", 0)
        if not (WINDOWS and self.visible):
            active = self.focus.get("active")
            return bool(active), (f"ενεργό παράθυρο: {'ναι' if active else 'όχι'} "
                                  "(✕ ελέγχεται μόνο στα Windows· unit test παντού)")
        before = self.focus.get("before")
        during = self.focus.get("during") or set()
        if not before or before[1] != NOTEPAD_CLASS:
            return False, (f"το Σημειωματάριο δεν έγινε ενεργό πριν από την ανακοίνωση "
                           f"(ενεργό: «{(before or (0, '', ''))[2]}», κλάση "
                           f"{(before or (0, '', ''))[1]}): ο έλεγχος δεν έγινε")
        took = any(item[2] == POPUP_TITLE for item in during)
        sent = bool(self.focus.get("close_sent"))
        ok = took and sent and blocked >= 1
        return ok, (f"πήρε την εστίαση από το Σημειωματάριο: {'ναι' if took else 'όχι'}· "
                    f"✕ στη διάρκεια: {'αγνοήθηκε' if blocked else 'δεν δοκιμάστηκε'} "
                    f"({blocked} φορές)")

    def s05(self):
        data = self.first.get("data")
        if data is None:
            return False, "δεν έκλεισε το παράθυρο"
        popup = data["popup"]
        seconds = (popup["closed_t"] - popup["opened_t"]) / 1e6
        fps = popup["frames"] / max(seconds, 0.1)
        drawn = popup.get("gl_frames") or 0
        gpu = drawn / max(seconds, 0.1)
        return fps >= 15 and gpu >= 10, (f"{popup['frames']} καρέ σε {seconds:.1f} s "
                                         f"({fps:.1f} fps), {drawn} από την GPU ({gpu:.1f}/s)")

    def s06(self):
        data, info = self.first.get("data"), self.first.get("info") or {}
        if data is None or info.get("end") is None:
            return False, f"λείπουν στοιχεία: {info}"
        end = info["end"]
        finished = end["t"] + end.get("seconds", 0) * 1e6
        delay = (data["popup"]["closed_t"] - finished) / 1e6
        return 0.7 <= delay <= 2.0, f"έκλεισε {delay:.2f} s μετά το τέλος του ήχου λήξης"

    def s07(self):
        settings = self.one.settings()
        last = ((self.one.dump() or {}).get("animation") or {}).get("last")
        if settings.get("spectrum_checks") != 1 or not last:
            return False, f"χωρίς μέτρηση: {settings}"
        seconds, percent = last
        ok = percent <= pp.CPU_LIMIT and settings.get("animation") == pp.SPECTRUM
        renderer = (getattr(self, "gl", None) or {}).get("renderer", "—")
        return ok, (f"CPU του Client με «Φάσμα» (GPU: {renderer}): {percent:.1f}% του υπολογιστή "
                    f"σε {seconds:.0f} s, {os.cpu_count()} πυρήνες (όριο {pp.CPU_LIMIT:.0f}%, "
                    f"μέτρηση 1/{pp.SPECTRUM_CHECKS})")

    def s08(self):
        began = now_us()
        self.m.command("announce", "Ανακοίνωση σε")
        time.sleep(1.0)
        self.m.command("announce stop", "Λήξη ανακοίνωσης")
        data = self.closed_after(began, 10)
        info = self.chimes(began)
        if data is None or info["cancel"] is None:
            return False, f"popup={self.popup()} ήχοι={info}"
        delay = (data["popup"]["closed_t"] - info["cancel"]["t"]) / 1e6
        ok = info["end"] is None and 0.9 <= delay <= 2.5
        return ok, f"άνοιξε, χωρίς ήχο λήξης· έκλεισε {delay:.2f} s μετά τη λήξη"

    def s09(self):
        # Ψεύτικο όριο CPU: η επόμενη χρήση του «Φάσματος» «ξεπερνά» και περνά μόνιμα στο «Απλό».
        self.start_client("--test-cpu-limit", "0.0001")
        began = self.announce()
        data = self.closed_after(began)
        # Η ειδοποίηση και η γραμμή των Πληροφοριών ενημερώνονται σε διαφορετικά καρέ του Qt.
        data = self.wait(lambda d: d["toasts"] and any(
            r["label"] == "Animation" and r["value"] == "Απλό"
            for r in d["window"]["info_rows"]), 5) or data
        settings = self.one.settings()
        row = next((r for r in (data or {}).get("window", {}).get("info_rows", [])
                    if r["label"] == "Animation"), {})
        ok = (settings.get("animation") == pp.SIMPLE and settings.get("animation_auto")
              and settings.get("spectrum_checks") == 2 and data is not None
              and data["toasts"] == [[pp.TOAST_TITLE, pp.TOAST_TEXT]]
              and row.get("value") == "Απλό" and row.get("note") == pp.AUTO_NOTE)
        return ok, (f"ρύθμιση: {settings.get('animation')}, ειδοποίηση: "
                    f"{len((data or {}).get('toasts') or [])}, Πληροφορίες: "
                    f"{row.get('value', '—')} {row.get('note', '')}")

    def s10(self):
        began = self.announce(talk=TALK)
        data = self.closed_after(began)
        self.load["simple"] = announcement_cpu(self.one.events(began))
        settings = self.one.settings()
        ok = (data is not None and data["popup"]["mode"] == pp.SIMPLE
              and len(data["toasts"]) == 1 and settings.get("spectrum_checks") == 2)
        return ok, ("επόμενη ανακοίνωση με «Απλό», χωρίς νέα μέτρηση και χωρίς νέα ειδοποίηση· "
                    + usage_text(data))

    def s11(self):
        # Σαν υπολογιστής χωρίς OpenGL: κατευθείαν «Απλό», μόνιμα, χωρίς ειδοποίηση.
        self.one.stop()
        self.one.settings_file.write_text(json.dumps({"animation": pp.SPECTRUM,
                                                      "spectrum_checks": 3}), encoding="utf-8")
        self.start_client("--test-no-gl")
        data = self.wait(lambda d: d["animation"]["mode"] == pp.SIMPLE)
        began = self.announce(talk=1.0)
        closed = self.closed_after(began)
        settings = self.one.settings()
        row = next((r for r in (data or {}).get("window", {}).get("info_rows", [])
                    if r["label"] == "Animation"), {})
        ok = (data is not None and closed is not None and closed["popup"]["mode"] == pp.SIMPLE
              and (settings.get("animation_auto") or {}).get("reason") == "gl"
              and row.get("note") == st.ANIMATION_GL_NOTE and closed["toasts"] == [])
        return ok, (f"Πληροφορίες: {row.get('value', '—')} {row.get('note', '')}, χωρίς "
                    f"ειδοποίηση· {usage_text(closed)}")

    def s12(self):
        process = self.one.process
        good = not process.seen("Traceback")
        alive = process.proc.poll() is None
        return good and alive, "ο Client έμεινε συνδεδεμένος, χωρίς σφάλματα"

    def s13(self):
        """Ίδια ανακοίνωση χωρίς παράθυρο: η διαφορά από αυτήν είναι η επιβάρυνση του animation."""
        self.one.stop()
        self.start_client("--test-no-popup")
        began = self.announce(talk=TALK)
        time.sleep(5)                                   # ήχος λήξης
        self.load["none"] = announcement_cpu(self.one.events(began))
        opened = self.popup().get("opened_t")
        base = self.load.get("none")
        if base is None or opened is not None and opened >= began:
            return False, f"χωρίς μέτρηση ή άνοιξε παράθυρο: {self.load}"
        parts = [f"χωρίς παράθυρο {base[0]:.1f}%"]
        for key, label in (("spectrum", "Φάσμα"), ("simple", "Απλό")):
            value = self.load.get(key)
            if value is not None:
                parts.append(f"«{label}» {value[0]:.1f}% (animation {value[0] - base[0]:+.1f})")
        return True, (f"CPU του Client από τον ήχο έναρξης ως τον ήχο λήξης (~{base[1]:.0f} s), "
                      f"{os.cpu_count()} πυρήνες: " + " · ".join(parts))

    def s14(self):
        self.one.stop()
        self.one.settings_file.write_text(json.dumps({"animation": pp.SPECTRUM,
                                                      "spectrum_checks": 3}), encoding="utf-8")
        self.start_client()
        print("\n    ▶ Ανακοίνωση με «Φάσμα» και μετά με «Απλό». Κοιτάξτε το παράθυρο στο κέντρο "
              "της οθόνης.", flush=True)
        self.announce(talk=3.0)
        self.closed_after(0)
        time.sleep(2)
        self.one.stop()
        self.one.settings_file.write_text(json.dumps({"animation": pp.SIMPLE,
                                                      "spectrum_checks": 3}), encoding="utf-8")
        self.start_client()
        self.announce(talk=3.0)
        time.sleep(3)
        answer = input("\nΆνοιξε το παράθυρο με τον ήχο έναρξης, κινήθηκαν η μωβ κορδέλα και μετά "
                       "τα κόκκινα κύματα με τον ήχο και έκλεισε μόνο του; [ν/ο]: ").strip().lower()
        return answer in ("ν", "n", "y", "ναι", "yes"), f"απάντηση: {answer or '—'}"

    def run(self) -> int:
        steps = [
            ("Manager με δοκιμαστικό τόνο", self.s01),
            ("Client με tray, εγκεκριμένος, «Animation: Φάσμα» στις Πληροφορίες", self.s02),
            ("Το παράθυρο ανοίγει με τον ήχο έναρξης, πριν από τη φωνή", self.s03),
            ("Παίρνει την εστίαση και δεν κλείνει με ✕ όσο παίζει η ανακοίνωση", self.s04),
            ("Το animation τρέχει (≥ 15 καρέ/s)", self.s05),
            ("Κλείνει μόνο του ~1 s μετά τον ήχο λήξης", self.s06),
            ("Μέτρηση CPU του «Φάσματος» ≤ 15%", self.s07),
            ("Λήξη μέσα στον ήχο έναρξης: ανοίγει και κλείνει χωρίς ήχο λήξης", self.s08),
            ("Πάνω από το όριο: μόνιμα «Απλό», μία ειδοποίηση, σημείωση στις Πληροφορίες",
             self.s09),
            ("Επόμενη ανακοίνωση με «Απλό», χωρίς νέα μέτρηση/ειδοποίηση", self.s10),
            ("Χωρίς OpenGL: κατευθείαν μόνιμα «Απλό», χωρίς ειδοποίηση", self.s11),
            ("Ο Client έμεινε σταθερός", self.s12),
            ("Επιβάρυνση του animation (σύγκριση με ανακοίνωση χωρίς παράθυρο)", self.s13),
        ]
        if self.eye:
            steps.append(("Ματιά στην οθόνη (ερώτηση)", self.s14))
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
    parser.add_argument("--no-eye", action="store_true",
                        help="χωρίς το τελευταίο βήμα (ματιά στην οθόνη και ερώτηση)")
    parser.add_argument("--keep", action="store_true", help="κράτα τον προσωρινό φάκελο")
    args = parser.parse_args()
    if not WINDOWS and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        parser.exit(2, "Χρειάζεται οθόνη (OpenGL): τρέξτε tools/popup_live_test.sh "
                       "(ανοίγει Xvfb) ή ορίστε DISPLAY.\n")
    visible = True
    eye = not args.no_eye and WINDOWS
    root = Path(tempfile.mkdtemp(prefix="sch-intercom-popup-"))
    print(f"Προσωρινός φάκελος: {root}", flush=True)
    try:
        return LiveTest(root, eye=eye, visible=visible).run()
    finally:
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(main())
