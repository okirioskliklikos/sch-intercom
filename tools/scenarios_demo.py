"""Στιγμιότυπα της σελίδας «Σενάρια» του Manager (σύγκριση με τα mockups
``senaria/vivliothiki-pafsi/v2`` και ``senaria/epexergasia/v9``).

    python -m tools.scenarios_demo --out /tmp/scenarios-shots [--width 1366] [--view ...]

Βγάζει (offscreen, χωρίς δίκτυο, σε προσωρινό φάκελο): library.png, steps.png, paused.png,
running.png, menu.png (⋮ γραμμής), pause.png (διάλογος παύσης), editor.png, editor-step.png,
editor-text.png, editor-sched.png, editor-add.png, preview.png (Προεπισκόπηση στο 0:21),
step.png (Προεπισκόπηση βήματος), live.png / wait.png (Ζωντανή προβολή, στο ✋),
editor-spectrum.png / editor-spectrum-custom.png (Εφέ φάσματος: Χρώματα + Ένταση).
Χωρίς --out ανοίγει το παράθυρο (Linux/Windows) για δοκιμή με το χέρι.
"""
from __future__ import annotations

import argparse
import dataclasses
from datetime import date
import os
from pathlib import Path
import sys
import tempfile
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

VIEWS = ("library", "steps", "paused", "running", "menu", "pause", "editor", "editor-step",
         "editor-text", "editor-sched", "editor-add", "exceptions", "preview", "step", "live",
         "wait", "home", "home-run", "home-choice", "quick-confirm", "quick-stop", "transfer",
         "editor-run", "editor-spectrum", "editor-spectrum-custom", "editor-end",
         "editor-later")


class DemoBroadcaster:
    def __init__(self):
        self.join_hooks = []

    def send_to(self, _client_ids, _frame):
        return 0

    def status_snapshot(self):
        return [("id-1", "C2627-Γ1", True, 0.1), ("id-2", "C2627-Γ2", True, 0.1)]

    def clients_snapshot(self):
        return [("id-1", "C2627-Γ1"), ("id-2", "C2627-Γ2")]

    def set_targets(self, **_kwargs):
        pass

    def publish(self, *_args):
        pass


def fake_stream(_gate, *, stop, ready_callback, level_callback, **_kwargs):
    ready_callback()
    while not stop.wait(0.05):
        level_callback(0.0)


class DemoRunner:
    """Ψεύτικη εκτέλεση: «Εκτέλεση» αλλάζει μόνο την κατάσταση (κανένας ήχος)."""

    def __init__(self, store):
        self.store = store
        self.current = None

    def status(self):
        return self.current

    def start(self, scenario_id, *, source="manual"):
        from director.scenario_runner import RunStatus
        scenario = self.store.get(scenario_id)
        timeline = self.store.timeline(scenario)
        self.current = RunStatus(
            run="demo", scenario_id=scenario_id, name=scenario["name"], mode=scenario["mode"],
            phase=min(3, timeline.phases), phases=timeline.phases,
            title=timeline.phase_title(min(3, timeline.phases) - 1), segment=0,
            position=50.0, elapsed=50.0, waiting=False, paused=False, ducked=False,
            rooms=None, started_at=time.time())
        return self.current

    def continue_(self):
        return False

    def stop(self, *, reason=""):
        self.current = None
        return True


def _image(folder: Path, name: str) -> Path:
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter
    image = QImage(400, 260, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(183, 121, 61))
        painter.drawRoundedRect(QRectF(40, 58, 320, 22), 5, 5)
        painter.setBrush(QColor(154, 99, 49))
        painter.drawRect(QRectF(62, 82, 16, 160))
        painter.drawRect(QRectF(322, 82, 16, 160))
    finally:
        painter.end()
    out = folder / name
    image.save(str(out), "PNG")
    return out


def build_store(root: Path, today: date):
    """Η βιβλιοθήκη των mockups (διάρκειες ήχων όπως εκεί)."""
    from director.scenarios import ScenarioStore
    from director.sounds import SoundStore
    from shared.default_sounds import default_path
    store = ScenarioStore(root / "scenarios", SoundStore(root / "sounds"))

    def audio(kind, name, seconds):
        sha, _entry, _note = store.add_file(default_path(kind), "audio", name)
        doc = store.doc()
        doc["files"][sha]["seconds"] = float(seconds)
        store._save(doc)          # μόνο για την επίδειξη: διάρκεια όπως στα mockups
        return sha

    start = audio("start", "σεισμός-έναρξη.mp3", 42)
    end = audio("end", "σεισμός-λήξη.mp3", 35)
    image, _e, _n = store.add_file(_image(root, "θρανίο.png"), "image")
    quake = [
        {"type": "chime_start", "start": "run"},
        {"type": "step_end"},
        {"type": "audio", "start": "after", "file": start, "title": "Έναρξη άσκησης σεισμού"},
        {"type": "spectrum", "start": "with", "area": [1, 2, 2, 2]},
        {"type": "image", "start": "with", "file": image, "title": "Κάτω από το θρανίο",
         "area": [1, 0, 2, 1]},
        {"type": "step_end"},
        {"type": "wait", "start": "after", "seconds": 60},
        {"type": "step_end"},
        {"type": "clear", "start": "run", "area": [1, 0, 2, 2]},
        {"type": "audio", "start": "after", "file": end, "title": "Λήξη άσκησης σεισμού"},
        {"type": "step_end"},
        {"type": "chime_end", "start": "after"},
        {"type": "text", "start": "with",
         "text": "Η άσκηση σεισμού ολοκληρώθηκε. Οι μαθητές επιστρέφουν στις αίθουσες.",
         "area": [2, 0, 2, 2]},
    ]
    # Κάθε αποθήκευση σβήνει τα αχρησιμοποίητα αρχεία: πρώτα το σενάριο με αυτά.
    store.save_scenario({"name": "Άσκηση σεισμού", "color": "orange", "steps": quake})
    anthem = audio("alarm", "εθνικός-ύμνος.mp3", 65)
    chime = [{"type": "chime_start", "start": "run"}]
    weekdays = {"days": [0, 1, 2, 3, 4]}
    data = [
        {"name": "Εθνικός ύμνος", "steps": [{"type": "audio", "start": "run", "file": anthem,
                                             "title": "Εθνικός ύμνος"}]},
        {"name": "Εκκένωση – φωτιά", "color": "red",
         "steps": [{"type": "alarm", "start": "run"},
                   {"type": "text", "start": "with", "text": "Εκκένωση του κτιρίου",
                    "area": [0, 0, 2, 2], "size": 200},
                   {"type": "manual"}, {"type": "chime_end", "start": "after"}]},
        {"name": "Ενημέρωση εκδρομής", "rooms": ["C2627-Γ1", "C2627-Γ2"],
         "steps": [{"type": "chime_start", "start": "run"},
                   {"type": "text", "start": "with", "text": "Αύριο εκδρομή στις 08:30",
                    "area": [1, 0, 1, 2]},
                   {"type": "wait", "start": "after", "seconds": 45},
                   {"type": "chime_end", "start": "after"}]},
        {"name": "Συγκέντρωση στο προαύλιο",
         "steps": [{"type": "chime_start", "start": "run"},
                   {"type": "wait", "start": "after", "seconds": 40},
                   {"type": "chime_end", "start": "after"}]},
        {"name": "Έναρξη διαλείμματος", "mode": "scheduled",
         "schedule": dict(weekdays, times=["09:30", "11:20", "13:10"]), "steps": chime},
        {"name": "Κουδούνι έναρξης μαθήματος", "mode": "scheduled",
         "schedule": dict(weekdays, times=["08:15", "09:45", "10:40", "11:35", "12:30",
                                           "13:25", "14:20"]), "steps": chime},
        {"name": "Κουδούνι λήξης μαθήματος", "mode": "scheduled",
         "schedule": dict(weekdays, times=["09:00", "09:40", "10:35", "11:30", "12:25",
                                           "13:20", "14:15"]),
         "steps": [{"type": "chime_end", "start": "run"}]},
        {"name": "Λήξη ωραρίου", "mode": "scheduled",
         "schedule": dict(weekdays, times=["14:35"]),
         "steps": [{"type": "chime_end", "start": "run"},
                   {"type": "wait", "start": "after", "seconds": 17}]},
        {"name": "Πρωινή προσευχή", "mode": "scheduled",
         "schedule": dict(weekdays, times=["08:10"]),
         "steps": [{"type": "audio", "start": "run", "file": anthem, "title": "Προσευχή"}]},
    ]
    store.save_exceptions([{"id": "xmas", "from": "24/12", "to": "07/01",
                            "text": "Διακοπές Χριστουγέννων"},
                           {"id": "28oct", "from": "28/10", "to": None,
                            "text": "Εθνική εορτή"}])
    for scenario in data:
        store.save_scenario(scenario)
    return store


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path)
    parser.add_argument("--width", type=int, default=1366)
    parser.add_argument("--height", type=int, default=900)
    parser.add_argument("--view", choices=VIEWS, action="append")
    args = parser.parse_args()
    if args.out is not None:
        from shared.ui.offscreen import use_offscreen
        use_offscreen()
    from director.gui import DirectorMicrophone
    from director.qt_gui import DirectorWindow, create_application
    from PySide6.QtWidgets import QApplication, QWidget
    app = create_application()
    root = Path(tempfile.mkdtemp(prefix="scenarios-demo-"))
    today = date(2026, 12, 9)
    store = build_store(root, today)
    runner = DemoRunner(store)
    broadcaster = DemoBroadcaster()
    shots = []

    def hook(dialog):
        shots.append(dialog)
        if args.out is None:
            return dialog.exec()
        dialog.show()
        return 0

    window = DirectorWindow(broadcaster, DirectorMicrophone(fake_stream, broadcaster),
                            scenarios={"store": store, "runner": runner,
                                       "rooms": lambda: ["C2627-Γ1", "C2627-Γ2", "C2627-Δ1"],
                                       "missing": lambda s: [],
                                       "today": lambda: today,
                                       **({"dialog_hook": hook} if args.out else {})})
    window.resize(args.width, args.height)
    window.show()
    window.show_page("scenarios")
    page = window.scenarios_page
    if args.out is None:
        return app.exec()
    args.out.mkdir(parents=True, exist_ok=True)

    def settle():
        for _ in range(6):
            app.processEvents()
            time.sleep(0.02)

    def grab(name, widget=None):
        settle()
        (widget or window).grab().save(str(args.out / f"{name}.png"))
        print(args.out / f"{name}.png")

    quake = store.find("Άσκηση σεισμού")["id"]
    bell = store.find("Κουδούνι λήξης μαθήματος")["id"]
    def wait(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.02)

    for view in args.view or VIEWS:
        if view.startswith(("home", "quick")):
            runner.current = None
            window.show_page("home")
            if view in ("home-run", "home-choice", "quick-stop"):
                runner.start(quake)
                runner.current = dataclasses.replace(runner.current, phase=2,
                                                     title=store.timeline(store.get(quake))
                                                     .phase_title(1))
            window.refresh()
            settle()
            if view == "home-choice":
                shots.clear()
                window.toggle_announcement()
                grab(view, shots[-1])
                shots[-1].close()
            elif view == "quick-confirm":
                shots.clear()
                window.quick_bar.clicked(window.quick_bar.buttons[0])
                grab(view, shots[-1])
                shots[-1].close()
            elif view == "quick-stop":
                shots.clear()
                window.quick_bar.clicked(window.quick_bar.buttons[0])
                grab(view, shots[-1])
                shots[-1].close()
            else:
                grab(view)
            runner.current = None
            window.show_page("scenarios")
            continue
        if view == "transfer":
            page.edit(store.find("Εθνικός ύμνος")["id"])
            shots.clear()
            page.editor.swatches.buttons["orange"].clicked.emit()
            grab(view, shots[-1])
            shots[-1].close()
            page._editor_done(True)
            continue
        if view == "exceptions":
            page.edit(store.find("Λήξη ωραρίου")["id"])
            shots.clear()
            page.editor.edit_exceptions()
            grab(view, shots[-1])
            shots[-1].close()
            page._editor_done(True)
            continue
        if view in ("preview", "step", "live", "wait"):
            from director.scenario_runner import ScenarioRunner
            if page.viewer is not None:
                page.viewer.close()
            if view == "preview":
                page.open_preview(store.get(quake), None)
                wait(0.3)
                page.viewer.seek(21.0)
                wait(1.2)
            elif view == "step":
                page.open_preview(store.get(quake), 8)
                wait(1.0)
            else:
                real = ScenarioRunner(store, log=lambda _s: None)
                real.attach(broadcaster)
                page.runner = real
                target = quake if view == "live" else store.find("Εκκένωση – φωτιά")["id"]
                real.start(target)
                if view == "live":
                    real._run.base -= 21.0          # μόνο για την επίδειξη: στο 0:21
                page.open_live()
                wait(2.5 if view == "live" else 9.0)
            fraction = 0.55 if view in ("live", "wait") else 0.76
            width = int(args.width * fraction)
            page.viewer.resize(width, int(width * 9 / 16) + page.viewer.stage.parent()
                               .findChild(QWidget, "viewerBar").height() + 1)
            wait(0.3)
            grab(view, page.viewer)
            page.viewer.close()
            if view in ("live", "wait"):
                page.runner.stop()
                page.runner.close()
                page.runner = runner
            continue
        page.library.opened = None
        if page.editor is not None:
            page._editor_done(True)
        runner.current = None
        store.set_paused(bell, None)
        if view in ("paused", "pause"):
            store.set_paused(bell, "2026-12-15")
        if view in ("running", "editor-run"):
            runner.start(quake)
        if view == "steps":
            page.library.opened = quake
        page.refresh(force=True)
        if view == "menu":
            row = next(r for r in page.library.rows if r.row["id"] == bell)
            menu = row.more.menu()
            settle()
            pos = row.more.mapToGlobal(row.more.rect().bottomLeft())
            menu.popup(pos)
            settle()
            grab(view, menu)
            menu.close()
            continue
        if view == "pause":
            shots.clear()
            page.ask_pause(bell)
            grab(view, shots[-1])
            shots[-1].close()
            continue
        if view.startswith("editor"):
            page.edit(quake if view != "editor-sched" else store.find("Λήξη ωραρίου")["id"])
            window.refresh()
            if view == "editor-step":
                page.editor.toggle_step(2)
            elif view == "editor-end":
                page.editor.toggle_step(1)
            elif view.startswith("editor-spectrum"):
                # Εφέ φάσματος (PR 124): Χρώματα + Ένταση· «δικό σας χρώμα» με τιρκουάζ.
                step = page.editor.scenario["steps"][3]
                if view == "editor-spectrum":
                    step.update(palette="alarm", intensity="high")
                else:
                    step.update(palette="custom", color="#0e7490", intensity="mid")
                page.editor.toggle_step(3)
            elif view == "editor-later":
                page.editor.toggle_step(7)
            elif view == "editor-text":
                page.editor.toggle_step(12)
                settle()
                page.editor.scroll.verticalScrollBar().setValue(
                    page.editor.scroll.verticalScrollBar().maximum())
            elif view == "editor-add":
                menu = page.editor.add_button.menu()
                settle()
                button = page.editor.add_button
                menu.popup(button.mapToGlobal(button.rect().center()))
                settle()
                grab(view, menu)
                menu.close()
                continue
        grab(view)
    window.close()
    QApplication.processEvents()
    return 0


if __name__ == "__main__":
    os.environ.setdefault("QT_SCALE_FACTOR_ROUNDING_POLICY", "PassThrough")
    raise SystemExit(main())
