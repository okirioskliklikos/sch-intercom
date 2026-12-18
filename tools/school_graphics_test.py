"""Βήμα 6 (docs/scenarios.md §3.7): μετρήσεις γραφικών σε σχολικό PC, PASS/FAIL ανά βήμα.

Όλα στον ίδιο υπολογιστή, σε loopback 127.0.0.1 (χωρίς δίκτυο, laptop ή ερώτηση firewall):
ένας προσωρινός Manager με δοκιμαστικό τόνο και ένας Client με tray, όπως στα
``tools/popup_live_test`` και ``tools/graphics_check_live_test``. Επιβεβαιώνει σε πραγματικό
σχολικό PC όσα αποφασίστηκαν στα βήματα 1–5 της ενσωμάτωσης κινούμενων εικόνων:

1. Στοιχεία υπολογιστή: CPU, πυρήνες, RAM, Windows, οθόνη, κάρτα γραφικών και driver,
   OpenGL όπως το βλέπει το Qt.
2. Ο κρυφός έλεγχος γραφικών (#125) δύο φορές: % CPU, πρόταση, ίδια πρόταση και τις δύο.
   Με OpenGL λογισμικού (llvmpipe) η πρόταση είναι «Απουσία OpenGL»· τότε μετρά και
   αναγκαστικά, μόνο για να φανεί το κόστος.
3. Κρυφός έλεγχος και πραγματικό παράθυρο ανακοίνωσης: ίδια πρόταση με όριο 25%.
4. Manager και Client εγκεκριμένος.
5–7. Πραγματικές ανακοινώσεις με «Φάσμα», με «Απλό» και χωρίς παράθυρο (βάση σύγκρισης):
   CPU του Client από τον ήχο έναρξης ως τον ήχο λήξης, καρέ/s, κενά ήχου.
8. Αποκωδικοποίηση των δειγμάτων (WebM 1920×1080, GIF, Εφέ φάσματος): καρέ/s σε πλήρες
   μέγεθος και στο μέγεθος της σκηνής, αναπαραγωγή σε πραγματικό χρόνο, CPU.
9. Σκηνή σεναρίου με το WebM σε όλη τη σκηνή: αρχικό αρχείο και μικρότερο αντίγραφο
   (χρόνος δημιουργίας, bytes, CPU, καρέ που δεν ήταν έτοιμα).
10. Σενάριο στον πραγματικό Client (κείμενο επάνω, WebM στα 2/3 της σκηνής, Εφέ φάσματος
    δεξιά, ήχος):
    το αντίγραφο που φτιάχνει ο Client, CPU και καρέ.
11. Ανακοίνωση με «Φάσμα» πάνω από το σενάριο: ο ήχος της ανακοίνωσης χωρίς κενά.
12. Ο Client έμεινε σταθερός.
13. Ερώτηση: έπαιξαν ομαλά; (``--no-eye``: παράλειψη)

FAIL μόνο όταν κάτι «σκάσει» ή δεν γίνει, όταν ο κρυφός έλεγχος και το παράθυρο δώσουν
διαφορετική πρόταση ή όταν ο ήχος της ανακοίνωσης έχει κενά. Τα νούμερα CPU είναι μετρήσεις
(όχι PASS/FAIL). Στο τέλος γράφει ``grafika-<υπολογιστής>-<ημερομηνία>.json`` και ``.txt``
στον φάκελο ``--report-dir`` (προεπιλογή: ο τρέχων).

    python tools/school_graphics_test.py [--samples DIR] [--file X.webm] [--no-eye]
                                         [--report-dir DIR] [--keep] [--allow-software-gl]

``--allow-software-gl``: μόνο σε μηχάνημα ανάπτυξης χωρίς κάρτα γραφικών (Xvfb + llvmpipe):
το OpenGL λογισμικού μετρά σαν κανονικό στον κρυφό έλεγχο.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.live_prompt import ask_yes_no  # noqa: E402

from client import graphics_check as gc  # noqa: E402
from client import popup as pp  # noqa: E402
from client import status as st  # noqa: E402
from tests.test_sounds import long_mp3  # noqa: E402
from tools import school_graphics_samples as samples  # noqa: E402
from tools.chime_live_test import now_us  # noqa: E402
from tools.field_test import disable_quick_edit  # noqa: E402
from tools.mtls_live_test import ROOT, child_env  # noqa: E402
from tools.popup_live_test import LiveTest, announcement_cpu  # noqa: E402
from tools.scenarios_live_test import WindowDevice  # noqa: E402

WINDOWS = sys.platform.startswith("win")
TALK = 5.0              # δευτερόλεπτα φωνής στις ανακοινώσεις που μετρούν
DECODE_SECONDS = 4.0    # το πολύ, για την ταχύτητα αποκωδικοποίησης
PLAY_SECONDS = 6.0      # αναπαραγωγή σε πραγματικό χρόνο
TICK_HZ = 30            # όπως ο timer της σκηνής
MEASURE_SECONDS = 8.0   # CPU του Client στο σενάριο
CHECK_WAIT = gc.TIMEOUT + 30
DERIVE_WAIT = 600.0     # αντίγραφα του Client σε αργό PC
SCENARIO = "Μέτρηση γραφικών"
MIN_SHOWN = 0.8
MAX_LATE = 2
#: Περιοχές (πλέγμα 3×3) του σεναρίου του βήματος 10: χωρίς επικάλυψη (μια επικάλυψη
#: αντικαθιστά το προηγούμενο βήμα της περιοχής).
TEXT_AREA = [0, 0, 0, 2]
WEBM_AREA = [1, 0, 2, 1]
FASMA_AREA = [1, 2, 2, 2]
SPECTRUM_STEP = {"type": "spectrum", "palette": "violet", "intensity": "mid"}


# --- λογική χωρίς Qt/διεργασίες (tests/test_school_graphics.py) ------------------------------
def cpu_percent(before: list | None, after: list | None, cores: int) -> float | None:
    """% CPU του υπολογιστή από δύο ``[monotonic, process_time]`` του status dump."""
    if not before or not after or after[0] <= before[0]:
        return None
    return 100.0 * (after[1] - before[1]) / (after[0] - before[0]) / max(1, cores)


def anim_delta(before: dict | None, after: dict | None) -> list[dict]:
    """Καρέ που φάνηκαν και που δεν ήταν έτοιμα ανά κινούμενη εικόνα, ανάμεσα σε δύο dumps
    της σκηνής (ίδιο ``key``)."""
    old = {item["key"]: item for item in (before or {}).get("items", []) if "shown" in item}
    rows = []
    for item in (after or {}).get("items", []):
        if "shown" not in item:
            continue
        prev = old.get(item["key"], {"shown": 0, "late": 0})
        rows.append({"file": item["file"], "type": item["type"],
                     "shown": item["shown"] - prev["shown"],
                     "late": item["late"] - prev["late"], "decode": item.get("decode"),
                     "failed": item.get("failed", False),
                     "derived": bool(re.search(r"-\d+x\d+\.", item["file"]))})
    return rows


# Αποτέλεσμα του μικρότερου αντιγράφου (βήματα 9–10): χωριστά, όχι μόνο «PASS».
COPY_MADE = "made"              # φτιάχτηκε
COPY_NOT_NEEDED = "not-needed"  # κερδίζει < 25% pixel: ο κανόνας λέει χωρίς αντίγραφο
COPY_REJECTED = "rejected"      # βγήκε μεγαλύτερο σε bytes και απορρίφθηκε
COPY_FAILED = "failed"          # σφάλμα FFmpeg
COPY_TIMEOUT = "timeout"        # δεν τελείωσε στον χρόνο αναμονής
COPY_TEXT = {COPY_MADE: "φτιάχτηκε", COPY_NOT_NEEDED: "δεν χρειάζεται (κέρδος < 25%)",
             COPY_REJECTED: "ΑΠΟΡΡΙΦΘΗΚΕ (βγήκε μεγαλύτερο)", COPY_FAILED: "ΑΠΕΤΥΧΕ",
             COPY_TIMEOUT: "ΛΗΞΗ ΧΡΟΝΟΥ ΑΝΑΜΟΝΗΣ"}


def copy_outcome(line: str) -> str | None:
    """Αποτέλεσμα από ένα μήνυμα του ``client.anim_derive``."""
    if "δεν βγήκε μικρότερο" in line:
        return COPY_REJECTED
    if "Δεν φτιάχτηκε" in line:
        return COPY_FAILED
    if "αντίγραφο" in line and "διακόπηκε" not in line:
        return COPY_MADE
    return None


def copies_verdict(outcomes: list[str], expected: int) -> tuple[bool, str]:
    """PASS μόνο αν φτιάχτηκαν όσα αντίγραφα περιμένει ο κανόνας (κανένα, αν κανένα)."""
    made = outcomes.count(COPY_MADE)
    if expected == 0:
        return not any(o in (COPY_FAILED,) for o in outcomes), COPY_TEXT[COPY_NOT_NEEDED]
    if made >= expected:
        return True, COPY_TEXT[COPY_MADE]
    worst = next((o for o in (COPY_FAILED, COPY_REJECTED) if o in outcomes), COPY_TIMEOUT)
    return False, COPY_TEXT[worst]


def expected_mode(client_gl: dict | None) -> str:
    """Τι πρέπει να παίξει το «Φάσμα» του Client: χωρίς OpenGL ο Client δείχνει «Απλό»
    (σωστή συμπεριφορά, περιορισμός υλικού, όχι αποτυχία)."""
    return pp.SPECTRUM if client_gl else pp.SIMPLE


def announcement_verdict(result: dict, wanted: str, *, runtime_gl: bool = False) -> tuple[bool, str]:
    """PASS μόνο με έγκυρη μέτρηση CPU, καρέ στο παράθυρο, χωρίς κενά ήχου και με το
    animation που έπρεπε. ``runtime_gl``: το OpenGL απέτυχε στην ανακοίνωση και ο Client
    γύρισε σωστά στο «Απλό» (περιορισμός υλικού)."""
    mode = result.get("mode")
    if result.get("cpu") is None or not result.get("seconds"):
        return False, "χωρίς έγκυρη μέτρηση CPU (λείπουν οι ήχοι έναρξης/λήξης)"
    if not result.get("fps"):
        return False, "το παράθυρο δεν έδειξε καρέ"
    if result.get("gaps"):
        return False, f"κενά ήχου {result['gaps']}"
    if mode == wanted:
        fallback = wanted == pp.SIMPLE and result.get("asked") == pp.SPECTRUM
        return True, " (χωρίς OpenGL: σωστά «Απλό», περιορισμός υλικού)" if fallback else ""
    if wanted == pp.SPECTRUM and mode == pp.SIMPLE and runtime_gl:
        return True, " (σφάλμα OpenGL στην ανακοίνωση: σωστά «Απλό», περιορισμός υλικού)"
    return False, f"έπαιξε «{pp.LABELS.get(mode, mode)}» αντί για «{pp.LABELS.get(wanted, wanted)}»"


def decode_ok(rows: list[dict]) -> bool:
    """Βήμα 8: «ΔΕΝ προλαβαίνει» είναι όριο του υλικού (μέτρηση, PASS)· σφάλμα ή κανένα
    καρέ είναι αποτυχία."""
    return bool(rows) and all(r.get("error") is None and r.get("shown", 0) > 0 for r in rows)


def over_verdict(over: dict, wanted: str, voice: bool) -> tuple[bool, str]:
    """Κριτήριο του βήματος 11 (ανακοίνωση πάνω από σενάριο)· (PASS, προβλήματα)."""
    problems = []
    if not voice:
        problems.append("δεν ακούστηκε φωνή")
    if over.get("cpu") is None:
        problems.append("χωρίς μέτρηση CPU")
    if over.get("mode") != wanted:
        problems.append(f"παράθυρο «{pp.LABELS.get(over.get('mode'), over.get('mode'))}» αντί "
                        f"για «{pp.LABELS.get(wanted, wanted)}»")
    if (over.get("popup_frames") or 0) <= 0:
        problems.append("το παράθυρο ανακοίνωσης δεν κινήθηκε")
    if wanted == pp.SPECTRUM and (over.get("gpu_frames") or 0) <= 0:
        problems.append("το «Φάσμα» δεν ζωγράφισε καρέ")
    rows = over.get("anims") or []
    for kind, label in (("anim", "η κινούμενη εικόνα"), ("spectrum", "το Εφέ φάσματος")):
        mine = [r for r in rows if r.get("type") == kind]
        if not mine or any(r["shown"] <= 0 or r.get("failed") for r in mine):
            problems.append(f"{label} του σεναρίου σταμάτησε")
    if over.get("gaps"):
        problems.append(f"κενά ήχου {over['gaps']}")
    if over.get("underflows"):
        problems.append(f"underflow κάρτας ήχου {over['underflows']}")
    return not problems, "; ".join(problems)


def anim_label(row: dict) -> str:
    if row.get("type") == "spectrum":
        return "Εφέ φάσματος"
    return "αντίγραφο" if row["derived"] else "αρχικό"


def suggestion_of(result: dict | None) -> str | None:
    """Πρόταση (spectrum/simple) από την απάντηση του ``client.graphics_check``."""
    if not result:
        return None
    return st.graphics_suggestion(gc.profile_from(result, limit=pp.CPU_LIMIT))


def verdict(percent: float | None) -> str:
    if percent is None:
        return "—"
    return pp.LABELS[pp.SIMPLE] if percent > pp.CPU_LIMIT else pp.LABELS[pp.SPECTRUM]


def realtime_ok(shown: int, expected: int, late: int) -> bool:
    return expected > 0 and shown >= MIN_SHOWN * expected and late <= MAX_LATE


def derive_lines(lines: list[str]) -> list[str]:
    """Τα τελικά μηνύματα του ``client.anim_derive`` (φτιάχτηκε, δεν βγήκε μικρότερο,
    απέτυχε)· όχι η διακοπή, που ξαναρχίζει."""
    return [line for line in lines if "[Σενάρια]" in line and "αντίγραφο" in line
            and "διακόπηκε" not in line]


def report_name(computer: str, when: _dt.datetime) -> str:
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", computer or "pc").strip("_") or "pc"
    return f"grafika-{safe}-{when:%Y%m%d-%H%M}"


def fit(natural: tuple[int, int], box: tuple[int, int]) -> tuple[int, int]:
    """Μέγεθος μέσα στο ``box`` με ίδια αναλογία, ποτέ μεγαλύτερο από το φυσικό."""
    scale = min(box[0] / natural[0], box[1] / natural[1], 1.0)
    return max(1, round(natural[0] * scale)), max(1, round(natural[1] * scale))


# --- στοιχεία υπολογιστή --------------------------------------------------------------------
def _windows_info() -> dict:
    import ctypes
    import winreg
    info: dict = {}
    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                             r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
        info["cpu"] = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    except OSError:
        pass
    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                             r"SOFTWARE\Microsoft\Windows NT\CurrentVersion")
        values = {}
        for name in ("ProductName", "DisplayVersion", "CurrentBuild", "UBR"):
            try:
                values[name] = winreg.QueryValueEx(key, name)[0]
            except OSError:
                pass
        build = int(values.get("CurrentBuild", 0) or 0)
        product = str(values.get("ProductName", "Windows"))
        if build >= 22000:                              # το ProductName λέει ακόμη «10»
            product = product.replace("Windows 10", "Windows 11")
        info["windows"] = f"{product} {values.get('DisplayVersion', '')} " \
                          f"(build {build}.{values.get('UBR', 0)})".replace("  ", " ")
    except OSError:
        pass

    class _Mem(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
    mem = _Mem()
    mem.dwLength = ctypes.sizeof(_Mem)
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
        info["ram_gb"] = round(mem.ullTotalPhys / 2**30, 1)
    try:
        done = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             # UTF-8 έξοδος (αλλιώς ελληνικά «????»)· ημερομηνία ως κείμενο (αλλιώς «/Date(…)»)
             "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
             "Get-CimInstance Win32_VideoController | Select-Object Name, DriverVersion, "
             "@{n='DriverDate'; e={if ($_.DriverDate) {$_.DriverDate.ToString('yyyy-MM-dd')}}}, "
             "VideoModeDescription | ConvertTo-Json -Compress"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
            creationflags=0x08000000)
        data = json.loads(done.stdout or "null")
        data = [data] if isinstance(data, dict) else (data or [])
        info["gpus"] = [{"name": (g.get("Name") or "").strip(),
                         "driver": g.get("DriverVersion") or "",
                         "date": str(g.get("DriverDate") or "")[:10],
                         "mode": g.get("VideoModeDescription") or ""} for g in data]
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return info


def _linux_info() -> dict:
    info: dict = {}
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                info["cpu"] = line.split(":", 1)[1].strip()
                break
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal"):
                info["ram_gb"] = round(int(line.split()[1]) / 2**20, 1)
                break
    except OSError:
        pass
    if shutil.which("lspci"):
        try:
            out = subprocess.run(["lspci"], capture_output=True, text=True, timeout=10).stdout
            info["gpus"] = [{"name": line.split(": ", 1)[-1], "driver": "", "date": "",
                             "mode": ""} for line in out.splitlines()
                            if "VGA" in line or "3D controller" in line]
        except (OSError, subprocess.SubprocessError):
            pass
    return info


def system_info() -> dict:
    info = {"computer": platform.node(), "os": platform.platform(),
            "python": platform.python_version(), "cores": os.cpu_count() or 1}
    info.update(_windows_info() if WINDOWS else _linux_info())
    return info


def screen_info() -> dict:
    """Οθόνη και OpenGL όπως τα βλέπει το Qt (στη διεργασία της δοκιμής)."""
    from PySide6.QtWidgets import QApplication
    from shared.ui.scenario_stage import window_size
    app = QApplication.instance()
    screen = app.primaryScreen()
    size, area = screen.size(), screen.availableGeometry()
    ratio = screen.devicePixelRatio()
    window = window_size(area.width(), area.height())
    info = {"screen": [size.width(), size.height()], "dpr": ratio,
            "hz": round(screen.refreshRate()),
            "scenario_window": list(window),
            "stage_px": [round(window[0] * ratio), round(window[1] * ratio)]}
    try:
        from client.qt_spectrum_gl import gl_info
        gl = gl_info()
    except Exception as exc:  # noqa: BLE001
        gl = {"error": str(exc)}
    info["gl"] = gl
    return info


# --- η δοκιμή -------------------------------------------------------------------------------
class SchoolDevice(WindowDevice):
    """Client με tray, παράθυρο ανακοίνωσης και σεναρίου, στην πραγματική οθόνη."""

    visible = True


class SchoolTest(LiveTest):
    def __init__(self, root: Path, *, eye: bool, sample_dir: Path, extra: list[Path],
                 allow_software: bool, report_dir: Path):
        super().__init__(root, eye=eye, visible=True)
        self.one = SchoolDevice(root, "Board1").use(self.m)
        self.total = 13 if eye else 12
        self.sample_dir = sample_dir
        self.extra = extra
        self.allow_software = allow_software
        self.report_dir = report_dir
        self.started = _dt.datetime.now()
        self.data: dict = {"version": 1, "started": self.started.isoformat(timespec="seconds"),
                           "steps": []}
        self.samples: dict[str, Path] = {}
        self.forced = False             # OpenGL λογισμικού: μέτρηση «αναγκαστικά»
        self.app = None
        self.stage = None
        self.media = root / "αρχεία"
        self.media.mkdir()

    # -------------------------------------------------------------- βοηθητικά
    def step(self, title, function) -> None:
        super().step(title, function)
        name, ok, detail = self.results[-1]
        self.data["steps"].append({"n": len(self.results), "title": name, "ok": ok,
                                   "detail": detail})

    def cores(self) -> int:
        return os.cpu_count() or 1

    def check(self, *, visible: bool = False, software: bool = False) -> dict | None:
        """Μία εκτέλεση του ``client.graphics_check`` (ίδια με του Client) σε δική της
        διεργασία· ``software``: το OpenGL λογισμικού μετρά (μόνο για να φανεί το κόστος)."""
        out = self.root / f"check-{time.monotonic_ns()}.json"
        env = child_env()
        env.pop("QT_QPA_PLATFORM", None)
        if software or self.allow_software:
            env[gc.SOFTWARE_OK_ENV] = "1"
        command = [sys.executable, "-m", "client.graphics_check", "--out", str(out)]
        if visible:
            command.append("--visible")
        try:
            done = subprocess.run(command, cwd=str(ROOT), env=env, timeout=CHECK_WAIT,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        except subprocess.TimeoutExpired:
            return {"result": st.GRAPHICS_TIMEOUT}
        try:
            return json.loads(out.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"result": st.GRAPHICS_CRASH, "code": done.returncode}

    def restart(self, settings: dict, *extra: str) -> None:
        self.one.stop()
        self.one.settings_file.write_text(json.dumps(settings), encoding="utf-8")
        self.start_client(*extra)

    def measure_announcement(self, key: str) -> tuple[dict | None, dict, dict]:
        """Ανακοίνωση με φωνή ``TALK`` s· (popup dump, ήχοι, μετρήσεις)."""
        began = self.announce(talk=TALK)
        data = self.closed_after(began)
        time.sleep(1.0)
        events = self.one.events(began)
        info = self.chimes(began)
        load = announcement_cpu(events)
        gaps = sum(1 for e in events if e["ev"] == "underrun")
        result = {"cpu": None if load is None else round(load[0], 1),
                  "seconds": None if load is None else round(load[1], 1), "gaps": gaps}
        popup = (data or {}).get("popup") or {}
        result["mode"] = popup.get("mode")
        if popup.get("closed_t") and popup.get("opened_t"):
            seconds = (popup["closed_t"] - popup["opened_t"]) / 1e6
            result["fps"] = round(popup.get("frames", 0) / max(seconds, 0.1), 1)
            result["gpu_fps"] = round((popup.get("gl_frames") or 0) / max(seconds, 0.1), 1)
            result["mode"] = popup.get("mode")
        self.data.setdefault("announcements", {})[key] = result
        return data, info, result

    def ensure_qt(self):
        if self.app is None:
            from client.qt_client import setup_application
            self.app = setup_application()
        return self.app

    def play(self, items, seconds: float) -> dict:
        """Τρέχει τη σκηνή (event loop)· καρέ που φάνηκαν ανά item και CPU του υπολογιστή."""
        shown = {id(i): set() for i in items}
        cpu0, wall0 = time.process_time(), time.perf_counter()
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            self.app.processEvents()
            for item in items:
                if item.frame is not None:
                    shown[id(item)].add((item.frame.loop, item.frame.index))
            time.sleep(0.004)
        cpu = (time.process_time() - cpu0) / (time.perf_counter() - wall0) * 100
        return {"shown": {k: len(v) for k, v in shown.items()}, "cpu": cpu / self.cores()}

    # -------------------------------------------------------------- βήματα
    def s01_info(self):
        info = system_info()
        self.ensure_qt()
        info.update(screen_info())
        self.data["pc"] = info
        gl = info.get("gl") or {}
        gpus = "; ".join(f"{g['name']} (driver {g['driver'] or '—'}, {g['date'] or '—'})"
                         for g in info.get("gpus", [])) or "—"
        where = (f"{gl.get('renderer')} | {gl.get('vendor')} | {gl.get('version')}"
                 if gl and "renderer" in gl else "ΧΩΡΙΣ OpenGL")
        software = gc.is_software(gl) if gl and "renderer" in gl else False
        ok = bool(info.get("cores")) and info["screen"][0] > 0
        return ok, (f"{info.get('cpu', '?')}, {info['cores']} πυρήνες, "
                    f"{info.get('ram_gb', '?')} GB RAM · {info.get('windows', info['os'])} · "
                    f"οθόνη {info['screen'][0]}×{info['screen'][1]} ×{info['dpr']:g} "
                    f"{info['hz']} Hz, σκηνή σεναρίου {info['stage_px'][0]}×"
                    f"{info['stage_px'][1]} · κάρτα: {gpus} · OpenGL: {where}"
                    + (" (λογισμικού)" if software else ""))

    def s02_hidden(self):
        runs = [self.check(), self.check()]
        self.data["hidden"] = runs
        texts = [gc.result_text(gc.profile_from(r, limit=pp.CPU_LIMIT), limit=pp.CPU_LIMIT)
                 for r in runs]
        bad = [r for r in runs if r["result"] not in ("measured", st.GRAPHICS_NO_GL)]
        same = suggestion_of(runs[0]) == suggestion_of(runs[1])
        detail = f"1η: {texts[0]} · 2η: {texts[1]}"
        if runs[0].get("software") and not self.allow_software:
            self.forced = True
            forced = self.check(software=True)
            self.data["hidden_forced"] = forced
            if forced.get("result") == "measured":
                detail += (f" · αναγκαστικά με OpenGL λογισμικού: «Φάσμα» "
                           f"{forced['percent']:.1f}% CPU, {forced['fps']:.0f} καρέ/s")
            else:
                detail += f" · αναγκαστικά: {forced.get('result')}"
        return not bad and same, detail

    def s03_compare(self):
        first = (self.data.get("hidden") or [{}])[0]
        if first.get("result") != "measured" and not self.forced:
            return True, f"SKIP: χωρίς OpenGL εδώ ({first.get('result')})"
        hidden = self.check(software=self.forced)
        visible = self.check(visible=True, software=self.forced)
        self.data["compare"] = {"hidden": hidden, "visible": visible, "forced": self.forced}
        if hidden.get("result") != "measured" or visible.get("result") != "measured":
            return False, f"κρυφό: {hidden.get('result')}, παράθυρο: {visible.get('result')}"
        difference = visible["percent"] - hidden["percent"]
        same = verdict(hidden["percent"]) == verdict(visible["percent"])
        return same, (f"{'αναγκαστικά (OpenGL λογισμικού) · ' if self.forced else ''}"
                      f"κρυφό {hidden['percent']:.1f}% ({hidden['fps']:.0f} καρέ/s, "
                      f"{hidden['size']}) · παράθυρο {visible['percent']:.1f}% "
                      f"({visible['fps']:.0f} καρέ/s, {visible['size']}) · διαφορά "
                      f"{difference:+.1f} μονάδες · πρόταση με όριο {pp.CPU_LIMIT:.0f}%: "
                      f"«{verdict(hidden['percent'])}» / «{verdict(visible['percent'])}»")

    def s04_client(self):
        ok = self.m.create_identity()
        self.m.start()
        mark = self.m.director.mark()
        code = self.one.enroll(self.m.cert)
        approved = self.approve(code, mark)
        self.one.settings_file.write_text(json.dumps({"animation_manual": pp.SPECTRUM}),
                                          encoding="utf-8")
        self.start_client()
        data = self.wait(lambda d: any(r["label"] == "Animation"
                                       for r in d["window"]["info_rows"])) or {}
        gl = data.get("gl")
        self.data["client_gl"] = gl
        where = (f"OpenGL: {gl['renderer']} | {gl['version']}" if gl else "ΧΩΡΙΣ OpenGL")
        return ok and approved, f"Manager 127.0.0.1:52255, Client εγκεκριμένος · {where}"

    def s05_spectrum(self):
        print("\n    ▶ Ανακοινώσεις στο κέντρο της οθόνης (βήματα 5–7). Μην πατάτε τίποτα.",
              flush=True)
        data, info, result = self.measure_announcement("spectrum")
        mode = result.get("mode")
        if data is None or info["start"] is None:
            return False, f"δεν άνοιξε/έκλεισε το παράθυρο: {self.popup()}"
        wanted = expected_mode(self.data.get("client_gl"))
        result["asked"] = pp.SPECTRUM
        runtime = (self.one.settings().get("graphics") or {}).get("result") == \
            st.GRAPHICS_RUNTIME
        ok, why = announcement_verdict(result, wanted, runtime_gl=runtime)
        note = (" (αναγκαστικά: OpenGL λογισμικού)" if self.forced and mode == pp.SPECTRUM
                else "") + why
        return ok, (
            f"«{pp.LABELS.get(mode, mode)}»{note}: CPU του Client {result['cpu']}% σε "
            f"{result['seconds']} s, {result.get('fps')} καρέ/s ({result.get('gpu_fps')} από "
            f"την GPU), κενά ήχου {result['gaps']}, {self.cores()} πυρήνες")

    def s06_simple(self):
        self.restart({"animation_manual": pp.SIMPLE})
        _data, _info, result = self.measure_announcement("simple")
        ok, why = announcement_verdict(result, pp.SIMPLE)
        return ok, (
            f"«Απλό»{why}: CPU του Client {result['cpu']}% σε {result['seconds']} s, "
            f"{result.get('fps')} καρέ/s, κενά ήχου {result['gaps']}")

    def s07_none(self):
        self.restart({"animation_manual": pp.SPECTRUM}, "--test-no-popup")
        began = self.announce(talk=TALK)
        time.sleep(5)                                   # ήχος λήξης
        events = self.one.events(began)
        load = announcement_cpu(events)
        gaps = sum(1 for e in events if e["ev"] == "underrun")
        if load is None:
            return False, "χωρίς μέτρηση"
        base = round(load[0], 1)
        self.data.setdefault("announcements", {})["none"] = {"cpu": base, "gaps": gaps}
        parts = [f"χωρίς παράθυρο {base}%"]
        for key, label in (("spectrum", "Φάσμα"), ("simple", "Απλό")):
            value = (self.data["announcements"].get(key) or {}).get("cpu")
            if value is not None:
                parts.append(f"«{label}» {value}% (animation {value - base:+.1f})")
        return gaps == 0, f"CPU του Client, {self.cores()} πυρήνες: " + " · ".join(parts)

    def s08_decode(self):
        from shared.anim_decode import AnimPlayer, iter_frames, probe
        stage = tuple(self.data["pc"]["stage_px"])
        rows, lines = [], []
        for path in [self.samples[name] for name in samples.NAMES] + self.extra:
            info = probe(path)
            natural = (info.width, info.height)
            box = stage if path.name != samples.FASMA else (stage[0] // 3, stage[1] * 2 // 3)
            size = fit(natural, box)
            speeds = []
            for target in (None, size if size != natural else None):
                if target is None and speeds:
                    break
                started, count, media = time.perf_counter(), 0, 0.0
                for frame in iter_frames(path, target):
                    count += 1
                    media += frame.duration
                    if time.perf_counter() - started > DECODE_SECONDS:
                        break
                speeds.append(count / max(1e-9, time.perf_counter() - started))
            media_fps = count / media if media > 0 else 25.0
            cpu0, wall0 = time.process_time(), time.perf_counter()
            with AnimPlayer(path, size, depth=4, loops=0) as player:
                deadline = time.perf_counter() + 3
                while not player.ready() and time.perf_counter() < deadline:
                    time.sleep(0.005)
                ready = player.ready()
                start, shown = time.perf_counter(), set()
                while ready and (now := time.perf_counter() - start) < PLAY_SECONDS:
                    frame = player.frame_at(now)
                    if frame is not None:
                        shown.add((frame.loop, frame.index))
                    time.sleep(1 / TICK_HZ)
                late, error = player.underruns, player.error
            cpu = (time.process_time() - cpu0) / (time.perf_counter() - wall0) * 100 / self.cores()
            expected = int(min(TICK_HZ, media_fps) * PLAY_SECONDS)
            keeps = ready and error is None and realtime_ok(len(shown), expected, late)
            row = {"file": path.name, "natural": list(natural), "size": list(size),
                   "bytes": path.stat().st_size, "fps_full": round(speeds[0], 1),
                   "fps_stage": round(speeds[-1], 1), "shown": len(shown),
                   "expected": expected, "late": late, "cpu": round(cpu, 1),
                   "keeps_up": keeps, "error": None if error is None else str(error)}
            rows.append(row)
            lines.append(f"{path.name} {natural[0]}×{natural[1]}: {row['fps_full']:.0f} καρέ/s"
                         + (f", σε {size[0]}×{size[1]} {row['fps_stage']:.0f}" if size != natural
                            else "")
                         + f" · αναπαραγωγή {len(shown)}/{expected} καρέ, μη έτοιμα {late}, "
                         f"CPU {cpu:.1f}% → {'προλαβαίνει' if keeps else 'ΔΕΝ προλαβαίνει'}")
        self.data["decode"] = rows
        # «ΔΕΝ προλαβαίνει» = όριο του υλικού (μέτρηση)· κανένα καρέ ή σφάλμα = αποτυχία.
        return decode_ok(rows), " | ".join(lines)

    def s09_stage(self):
        from shared.anim_decode import probe
        from shared.anim_derive import DeriveCancelled, derive, target_size
        from shared.ui.scenario_stage import ScenarioStage
        from tools.anim_stage_live_test import anim_step
        window = self.data["pc"]["scenario_window"]
        stage_px = tuple(self.data["pc"]["stage_px"])
        source = self.samples[samples.WEBM]
        info = probe(source)
        target = target_size((info.width, info.height), stage_px)
        result: dict = {"stage": list(stage_px)}
        derived = None
        outcome = COPY_NOT_NEEDED
        if target is not None:
            started = time.perf_counter()
            deadline = time.monotonic() + DERIVE_WAIT
            try:
                made = derive(source, self.root / "αντίγραφο.webm", target,
                              cancel=lambda: time.monotonic() > deadline)
            except DeriveCancelled:
                made, outcome = None, COPY_TIMEOUT
            else:
                outcome = COPY_MADE if made is not None else COPY_REJECTED
            result["derive_seconds"] = round(time.perf_counter() - started, 1)
            if made is not None:
                derived = made.path
                result["derived"] = {"size": [made.width, made.height], "bytes": made.size}
        result["copy"] = outcome
        copy_ok, copy_text = copies_verdict([outcome], 1 if target is not None else 0)
        self.stage = ScenarioStage()
        self.stage.resize(*window)
        self.stage.setWindowTitle("Μέτρηση γραφικών: σκηνή σεναρίου")
        self.stage.show()
        parts = []
        played_ok = True
        for label, path in (("αρχικό", source), ("αντίγραφο", derived)):
            if path is None:
                continue
            self.stage.reset()
            self.stage.show_step("v", anim_step([0, 0, 2, 2]), path)
            item = self.stage.items[-1]
            run = self.play([item], PLAY_SECONDS)
            late = item.player.underruns if item.player else -1
            shown = run["shown"][id(item)]
            expected = int(25 * (PLAY_SECONDS - 0.6))
            result[label] = {"cpu": round(run["cpu"], 1), "shown": shown, "late": late,
                             "decode": list(item.player_size or ()), "failed": item.failed}
            played_ok = played_ok and shown > 0 and not item.failed
            parts.append(f"{label} {path.stat().st_size / 1e6:.1f} MB: CPU {run['cpu']:.1f}%, "
                         f"{shown} καρέ (~{expected}), μη έτοιμα {late}")
        self.stage.reset()
        self.stage.hide()
        self.data["stage"] = result
        made_text = (f"αντίγραφο {result['derived']['size'][0]}×{result['derived']['size'][1]} "
                     f"{copy_text} σε {result['derive_seconds']} s" if derived is not None
                     else f"αντίγραφο: {copy_text}")
        return copy_ok and played_ok, (f"σκηνή {stage_px[0]}×{stage_px[1]} · {made_text} · "
                                       + " · ".join(parts))

    def put_scenario(self) -> int:
        """Το σενάριο του βήματος 10, όπως το ``python -m director.scenarios put`` (ίδια
        αποθήκευση με τη σελίδα «Σενάρια»), σε αυτή τη διεργασία: πρώτα μπαίνει το βίντεο του
        Εφέ φάσματος του zip (ίδιο κλειδί), ώστε ο Manager να μην το φτιάξει εδώ (~1–3 λεπτά
        CPU πάνω στις μετρήσεις)."""
        from director.scenarios import ScenarioStore, _put, scenarios_dir
        from director.sounds import SoundStore, sounds_dir
        from shared import scenario as sc
        mp3 = long_mp3(self.media, 8, "μουσική.mp3")                   # ~52 s
        shutil.copy2(self.samples[samples.WEBM], self.media / samples.WEBM)
        data = {"name": SCENARIO, "rooms": None, "mode": "manual", "steps": [
            {"type": "audio", "start": "run", "path": mp3.name, "title": "Μουσική"},
            {"type": "text", "start": "with", "text": "Μέτρηση γραφικών", "area": TEXT_AREA},
            {"type": "image", "start": "with", "path": samples.WEBM, "area": WEBM_AREA,
             "title": "Κίνηση"},
            dict(SPECTRUM_STEP, start="with", area=FASMA_AREA)]}
        source = self.media / "σενάριο.json"
        source.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        base = self.m.registry.parent
        store = ScenarioStore(scenarios_dir(base), SoundStore(sounds_dir(base)))
        store.request_spectrum(SPECTRUM_STEP)
        store.add_spectrum(sc.spectrum_key(SPECTRUM_STEP), self.samples[samples.FASMA])
        saved = _put(store, source)
        kinds = [step["type"] for step in saved["steps"]]
        attached = all(step.get("file") for step in saved["steps"]
                       if step["type"] in ("anim", "spectrum"))
        print(f"    [σενάριο] «{saved['name']}»: {', '.join(kinds)}· αρχεία στα βήματα: "
              f"{'ναι' if attached else 'ΟΧΙ'}", flush=True)
        return 0 if attached else 1

    def s10_scenario(self):
        self.restart({"animation_manual": pp.SPECTRUM})
        mark = self.one.process.mark()
        put_at = time.monotonic()
        code = self.put_scenario()
        if code != 0:
            return False, f"director.scenarios put: κωδικός {code}"
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline and not (SCENARIO in self.one.names()
                                                   and self.one.complete()):
            time.sleep(0.5)
        if not (SCENARIO in self.one.names() and self.one.complete()):
            return False, "το σενάριο δεν έφτασε στον Client"
        arrived = time.monotonic() - put_at
        # Αντίγραφα του Client: ένα μήνυμα για κάθε κινούμενη εικόνα που αξίζει να μικρύνει
        # (εκτίμηση με το μέγεθος σκηνής αυτής της οθόνης), και 10 s χωρίς νέο μήνυμα.
        expected = self.expected_copies()
        deadline = time.monotonic() + DERIVE_WAIT
        last, count = time.monotonic(), 0
        while time.monotonic() < deadline:
            lines = derive_lines(self.one.process.lines[mark:])
            if len(lines) != count:
                last, count = time.monotonic(), len(lines)
            # Ο κατάλογος των Clients δεν έχει ονόματα αρχείων: μετράμε μηνύματα.
            if len(lines) >= len(expected) and time.monotonic() - last >= 10:
                break
            time.sleep(0.5)
        derive_seconds = max(0.0, last - put_at - arrived)
        outcomes = [o for o in map(copy_outcome, derive_lines(self.one.process.lines[mark:]))
                    if o is not None]
        copy_ok, copy_text = copies_verdict(outcomes, len(expected))
        print("\n    ▶ Σενάριο στην οθόνη (βήματα 10–11): κινούμενοι κύκλοι, Εφέ φάσματος, "
              "κείμενο και μουσική. Μετά ανακοίνωση από πάνω.", flush=True)
        began = now_us()
        if not self.m.command(f"scenario run {SCENARIO}", f"Ξεκίνησε «{SCENARIO}»"):
            return False, "ο Manager δεν ξεκίνησε το σενάριο"
        self.scenario_began = began
        shown, _window = self.one.wait_window(
            lambda w: w["visible"] and len([i for i in w["stage"]["items"]
                                            if "shown" in i]) >= 2, 15)
        time.sleep(2.0)                                 # fade-in και πρώτα καρέ
        before = self.one.dump() or {}
        time.sleep(MEASURE_SECONDS)
        after = self.one.dump() or {}
        cpu = cpu_percent(before.get("cpu"), after.get("cpu"), self.cores())
        rows = anim_delta((before.get("scenario") or {}).get("stage"),
                          (after.get("scenario") or {}).get("stage"))
        self.data["scenario"] = {"arrived_s": round(arrived, 1),
                                 "derive_s": round(derive_seconds, 1),
                                 "cpu": None if cpu is None else round(cpu, 1), "anims": rows}
        made = [line.split("[Σενάρια]", 1)[1].strip()
                for line in derive_lines(self.one.process.lines[mark:])]
        self.data["scenario"]["derive_log"] = made
        self.data["scenario"]["copies"] = {"expected": len(expected), "outcomes": outcomes,
                                           "ok": copy_ok}
        webm = [r for r in rows if r["type"] == "anim"]
        spectrum = [r for r in rows if r["type"] == "spectrum"]
        # Παίζει το αντίγραφο όταν ο κανόνας το ζητά (αλλιώς το αρχικό).
        plays_copy = bool(webm) and all(r["derived"] == bool(expected) for r in webm)
        anims = " · ".join(f"{anim_label(r)} "
                           f"{(r['decode'] or ['?', '?'])[0]}×{(r['decode'] or ['?', '?'])[1]}: "
                           f"{r['shown']} καρέ σε {MEASURE_SECONDS:.0f} s, μη έτοιμα {r['late']}"
                           for r in rows)
        ok = (bool(shown) and bool(webm) and bool(spectrum) and cpu is not None
              and all(r["shown"] > 0 and not r["failed"] for r in rows)
              and copy_ok and plays_copy)
        cpu_text = "—" if cpu is None else f"{cpu:.1f}%"
        return ok, (f"έφτασε σε {arrived:.0f} s · αντίγραφο: {copy_text} σε "
                    f"{derive_seconds:.0f} s{'' if plays_copy else ' (ΔΕΝ παίζει το αναμενόμενο)'}"
                    f" · CPU του Client {cpu_text} · {anims or 'ΚΑΜΙΑ κινούμενη εικόνα'}")

    def expected_copies(self) -> list[str]:
        """Ποια αρχεία του σεναρίου θα μικρύνει ο Client (ίδιος κανόνας: ≥ 25% λιγότερα
        pixel της μεγαλύτερης εμφάνισης στη σκηνή). Όχι το Εφέ φάσματος (§3.6)."""
        from shared.anim_decode import probe
        from shared.anim_derive import target_size
        from shared.ui.scenario_stage import area_rect, fit_box
        from PySide6.QtCore import QSize
        stage = self.data["pc"]["stage_px"]
        names = []
        for name, area in ((samples.WEBM, WEBM_AREA),):
            info = probe(self.samples[name])
            rect = fit_box(area_rect(stage[0], stage[1], area),
                           {"size": 100, "halign": "center", "valign": "middle"},
                           QSize(info.width, info.height))
            box = (int(rect.width() + 0.999), int(rect.height() + 0.999))
            if target_size((info.width, info.height), box) is not None:
                names.append(name)
        return names

    def s11_announce_over(self):
        """Ανακοίνωση πάνω από το σενάριο. PASS μόνο αν: έγκυρη μέτρηση CPU, το παράθυρο
        ανακοίνωσης έπαιξε το αναμενόμενο animation (καρέ, και από την GPU για «Φάσμα»), η
        κινούμενη εικόνα και το Εφέ φάσματος του σεναρίου συνέχισαν να παίζουν όσο μιλούσε
        η φωνή (§3.6), και ο ήχος της φωνής δεν είχε κενά ούτε underflow της κάρτας ήχου."""
        from tools.chime_live_test import START_SECONDS
        if not getattr(self, "scenario_began", None):
            return False, "δεν έτρεξε σενάριο στο βήμα 10"
        state: dict = {}
        before = self.one.dump() or {}
        started = time.monotonic()

        def watch():
            data = self.one.dump() or {}
            popup = data.get("popup") or {}
            if popup.get("visible"):
                state.setdefault("popup_first", popup)
                state["popup_last"] = popup
            # Η φωνή αρχίζει μετά τον ήχο έναρξης: από εκεί μετρούν σενάριο και underflow.
            if "voice_mark" not in state and time.monotonic() - started > START_SECONDS + 0.5:
                state["voice_mark"] = self.one.process.mark()
                state["voice_before"] = data
                state["voice_t"] = time.monotonic()
            state["voice_after"] = data

        began = self.announce(talk=TALK, watch=watch)
        voice_end = self.one.process.mark()
        voice_seconds = time.monotonic() - state.get("voice_t", time.monotonic())
        time.sleep(5)                                   # ήχος λήξης
        after = self.one.dump() or {}
        events = self.one.events(began)
        # Στη μέση σεναρίου ο Client μπορεί να μην παίξει ήχο έναρξης/λήξης: CPU από τα dumps.
        load = cpu_percent(before.get("cpu"), after.get("cpu"), self.cores())
        plays = [e["t"] for e in events if e["ev"] == "play"]
        gaps = sum(1 for e in events if e["ev"] == "underrun" and plays
                   and e.get("t", plays[0]) >= plays[0])
        underflows = sum(1 for line in self.one.process.lines[state.get("voice_mark", 0):voice_end]
                         if "underflow" in line) if "voice_mark" in state else 0
        rows = anim_delta(((state.get("voice_before") or {}).get("scenario") or {}).get("stage"),
                          ((state.get("voice_after") or {}).get("scenario") or {}).get("stage"))
        first, last = state.get("popup_first") or {}, state.get("popup_last") or {}
        frames = (last.get("frames") or 0) - (first.get("frames") or 0)
        gpu = (last.get("gl_frames") or 0) - (first.get("gl_frames") or 0)
        mode = last.get("mode")
        self.m.command("scenario stop", "[Σενάρια] Διακοπή")
        wanted = expected_mode(self.data.get("client_gl"))
        self.data["over"] = {"cpu": None if load is None else round(load, 1), "gaps": gaps,
                             "underflows": underflows, "anims": rows, "mode": mode,
                             "popup_frames": frames, "gpu_frames": gpu,
                             "voice_s": round(voice_seconds, 1)}
        verdict_ok, problems = over_verdict(self.data["over"], wanted, bool(plays))
        moving = " · ".join(f"{anim_label(r)} {r['shown'] / max(voice_seconds, 0.1):.0f} καρέ/s"
                            f", μη έτοιμα {r['late']}" for r in rows) or "—"
        return verdict_ok, (f"«{pp.LABELS.get(mode, mode)}» πάνω από το σενάριο "
                            f"({frames} καρέ, {gpu} από την GPU): CPU του Client "
                            f"{self.data['over']['cpu']}%, κενά ήχου {gaps}, underflow κάρτας "
                            f"ήχου {underflows} · σενάριο όσο μιλά η φωνή: {moving}"
                            + (f" · ΠΡΟΒΛΗΜΑ: {problems}" if problems else ""))

    def s12_stable(self):
        process = self.one.process
        good = not process.seen("Traceback")
        alive = process.proc.poll() is None
        return good and alive, "ο Client έμεινε σε λειτουργία, χωρίς σφάλματα"

    def s13_eye(self):
        answer = ask_yes_no("\nΣτα βήματα 5–11, το «Φάσμα», το «Απλό» και το σενάριο (κύκλοι, "
                            "Εφέ φάσματος, ανακοίνωση από πάνω) έπαιξαν ομαλά, χωρίς κολλήματα "
                            "σε εικόνα και ήχο;")
        return answer == "ναι", f"απάντηση: {answer}"

    # -------------------------------------------------------------- εκτέλεση
    def write_report(self) -> tuple[Path, Path]:
        computer = (self.data.get("pc") or {}).get("computer") or platform.node()
        name = report_name(computer, self.started)
        self.report_dir.mkdir(parents=True, exist_ok=True)
        passed = sum(1 for _, ok, _ in self.results if ok)
        self.data["total"] = {"passed": passed, "steps": self.total}
        json_path = self.report_dir / f"{name}.json"
        text_path = self.report_dir / f"{name}.txt"
        json_path.write_text(json.dumps(self.data, ensure_ascii=False, indent=1),
                             encoding="utf-8")
        lines = [f"Μετρήσεις γραφικών · {computer} · {self.started:%d/%m/%Y %H:%M}", ""]
        for index, (title, ok, detail) in enumerate(self.results, 1):
            lines.append(f"{'PASS' if ok else 'FAIL'} {index:02d}/{self.total}: {title}"
                         + (f" — {detail}" if detail else ""))
        lines += ["", f"ΣΥΝΟΛΟ: {passed}/{self.total} PASS"]
        text_path.write_bytes(b"\xef\xbb\xbf" + "\r\n".join(lines).encode("utf-8"))
        return json_path, text_path

    def run(self) -> int:
        print("Δείγματα κινούμενων εικόνων:", flush=True)
        self.samples = samples.ensure(self.sample_dir,
                                      report=lambda s: print("    " + s, flush=True))
        # Πραγματικά αρχεία που μπήκαν στο zip (make_portable --sample) μετρούν στο βήμα 8.
        known = {p.resolve() for p in self.extra}
        self.extra += [p.resolve() for p in sorted(self.sample_dir.iterdir())
                       if p.suffix.lower() in (".webm", ".gif") and p.name not in samples.NAMES
                       and p.resolve() not in known]
        steps = [
            ("Στοιχεία υπολογιστή, οθόνης και κάρτας γραφικών", self.s01_info),
            ("Κρυφός έλεγχος γραφικών, δύο φορές", self.s02_hidden),
            ("Κρυφός έλεγχος και πραγματικό παράθυρο: ίδια πρόταση", self.s03_compare),
            ("Manager με δοκιμαστικό τόνο και Client εγκεκριμένος", self.s04_client),
            ("Ανακοίνωση με «Φάσμα»", self.s05_spectrum),
            ("Ανακοίνωση με «Απλό»", self.s06_simple),
            ("Ανακοίνωση χωρίς παράθυρο (βάση σύγκρισης)", self.s07_none),
            ("Αποκωδικοποίηση κινούμενων εικόνων", self.s08_decode),
            ("Σκηνή σεναρίου: αρχικό αρχείο και μικρότερο αντίγραφο", self.s09_stage),
            ("Σενάριο στον Client: κινούμενη εικόνα και Εφέ φάσματος", self.s10_scenario),
            ("Ανακοίνωση πάνω από το σενάριο: ήχος χωρίς κενά", self.s11_announce_over),
            ("Ο Client έμεινε σταθερός", self.s12_stable),
        ]
        if self.eye:
            steps.append(("Ματιά στην οθόνη (ερώτηση)", self.s13_eye))
        try:
            for title, function in steps:
                self.step(title, function)
        finally:
            self.one.stop()
            self.m.stop()
            if self.stage is not None:
                self.stage.release()
                self.stage.close()
        passed = sum(1 for _, ok, _ in self.results if ok)
        json_path, text_path = self.write_report()
        print(f"\nΣΥΝΟΛΟ: {passed}/{self.total} PASS", flush=True)
        print(f"Αναφορά: {text_path}\n         {json_path}", flush=True)
        return 0 if passed == self.total else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--samples", type=Path, default=None,
                        help="φάκελος δειγμάτων (όσα λείπουν φτιάχνονται)")
    parser.add_argument("--file", type=Path, action="append", default=[],
                        help="επιπλέον πραγματικό GIF/WebM για το βήμα 8 (π.χ. bear.webm)")
    parser.add_argument("--no-eye", action="store_true", help="χωρίς την ερώτηση στο τέλος")
    parser.add_argument("--report-dir", type=Path, default=Path.cwd())
    parser.add_argument("--keep", action="store_true", help="κράτα τον προσωρινό φάκελο")
    parser.add_argument("--allow-software-gl", action="store_true",
                        help="μόνο χωρίς κάρτα γραφικών (Xvfb): το llvmpipe μετρά κανονικά")
    args = parser.parse_args(argv)
    # Ένα κλικ στην κονσόλα (QuickEdit, τίτλος «Επιλογή») πάγωνε τη μέτρηση (VM 16/12/2026).
    disable_quick_edit()
    if not WINDOWS and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        parser.exit(2, "Χρειάζεται οθόνη (OpenGL): τρέξτε tools/school_graphics_test.sh "
                       "(ανοίγει Xvfb) ή ορίστε DISPLAY.\n")
    for path in args.file:
        if not path.is_file():
            parser.exit(2, f"Δεν βρέθηκε το {path}\n")
    sample_dir = args.samples or (ROOT.parent / "samples" if (ROOT.parent / "samples").is_dir()
                                  else ROOT / "dist" / "samples")
    root = Path(tempfile.mkdtemp(prefix="sch-intercom-school-"))
    print(f"Προσωρινός φάκελος: {root}", flush=True)
    try:
        return SchoolTest(root, eye=not args.no_eye, sample_dir=sample_dir,
                          extra=[p.resolve() for p in args.file],
                          allow_software=args.allow_software_gl,
                          report_dir=args.report_dir.resolve()).run()
    finally:
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(main())
