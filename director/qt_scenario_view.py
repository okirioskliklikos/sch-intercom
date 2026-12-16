"""Προεπισκόπηση σεναρίου / βήματος και Ζωντανή προβολή στον Manager (docs/scenarios.md §7,
mockups ``senaria/client/v3`` p-run / p-step και ``zontani-provoli/v4`` m-live / m-wait).

Ίδια σκηνή με τον Client (shared/ui/scenario_stage.py) και ίδιος player
(shared/scenario_player.py), ώστε ό,τι φαίνεται εδώ να είναι ό,τι βλέπουν οι αίθουσες.

- **Προεπισκόπηση:** παίζει το σενάριο από την αρχή (και μη αποθηκευμένο, από τον επεξεργαστή)
  με ήχο στον Manager. Παύση/αναπαραγωγή, γραμμή χρόνου με σημάδια βημάτων (κλικ = μετάβαση),
  «Πλέγμα περιοχών». Στο ✋ σταματά με «Συνέχεια».
- **Προεπισκόπηση βήματος:** μόνο το βήμα, πλέγμα ανοιχτό και η περιοχή του τονισμένη,
  «ξανά».
- **Ζωντανή προβολή:** ακολουθεί την πραγματική εκτέλεση (director.scenario_runner) χωρίς
  παύση/μετάβαση· «Συνέχεια» στο ✋, κόκκινη «Διακοπή» (με επιβεβαίωση), «Κλείσιμο» (το σενάριο
  συνεχίζει). Ήχος σε σίγαση εξ ορισμού (κουμπί ηχείου). 55 % της οθόνης.
"""
from __future__ import annotations

from collections.abc import Callable
import copy
import secrets
import time

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QToolButton, QVBoxLayout, QWidget)

from director import scenarios_view as sv
from shared import scenario as sc
from shared.mixer import Mixer, SpectrumTap
from shared.scenario_player import ScenarioPlayer
from shared.ui import icons, theme
from shared.ui.scenario_stage import QtScenarioListener, ScenarioStage

PREVIEW_TITLE = "Προεπισκόπηση · {name}"
STEP_TITLE = "Προεπισκόπηση βήματος · {name}"
LIVE_TITLE = "Ζωντανή προβολή · {name}"
CONTINUE = "Συνέχεια"
STOP = "Διακοπή"
CLOSE = "Κλείσιμο"
GRID_TIP = "Πλέγμα περιοχών"
DONE = "Ολοκληρώθηκε"
STOPPED = "Διακόπηκε"
#: Πλάτος παραθύρου ως κλάσμα της οθόνης (Ζωντανή προβολή 55 %: απόφαση χρήστη 8/12).
PREVIEW_FRACTION = 0.76
LIVE_FRACTION = 0.55
BAR_H = 60                      # px του mockup
SYNC_DRIFT = 0.4                # s: Ζωντανή προβολή ξανασυγχρονίζεται πάνω από αυτό
TICK_MS = 100


def _px(value: float) -> int:
    from director.qt_gui import px
    return px(value)


class StoreCache:
    """Ο «κατάλογος» του player για τον Manager: ένα σενάριο, αρχεία από το ScenarioStore."""

    def __init__(self, store, item: dict):
        self.store = store
        self.item = item

    def scenario(self, scenario_id: str) -> dict | None:
        return self.item if scenario_id == self.item["id"] else None

    def file_for(self, sha: str):
        return self.store.any_file(sha)


def offsets(timeline: sc.Timeline) -> list[float]:
    """Αρχή κάθε τμήματος στη συνολική διάρκεια (τα τμήματα χωρίζονται στο ✋)."""
    out, total = [], 0.0
    for segment in timeline.segments:
        out.append(total)
        total += segment.end
    return out


def locate(timeline: sc.Timeline, t: float) -> tuple[int, float]:
    """Συνολικός χρόνος → (τμήμα, θέση στο τμήμα)."""
    starts = offsets(timeline)
    for index in range(len(starts) - 1, -1, -1):
        if t >= starts[index] - 1e-6:
            return index, max(0.0, t - starts[index])
    return 0, 0.0


def phase_ticks(timeline: sc.Timeline) -> list[float]:
    """Συνολικός χρόνος όπου αρχίζει κάθε βήμα (φάση) — σημάδια στη γραμμή χρόνου."""
    starts = offsets(timeline)
    return [starts[row.segment] + min(row.start, row.phase_begin) for row in timeline.rows
            if row.phase_first]


class TimeBar(QWidget):
    """Γραμμή χρόνου: πορεία, σημάδια βημάτων και (στην Προεπισκόπηση) λαβή που μετακινείται."""

    seek = Signal(float)

    def __init__(self, *, interactive: bool):
        super().__init__()
        self.interactive = interactive
        self.total = 0.0
        self.value = 0.0
        self.ticks: list[float] = []
        self.setMinimumHeight(_px(14))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        if interactive:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_state(self, total: float, value: float, ticks: list[float] | None = None) -> None:
        self.total = max(0.0, total)
        self.value = min(max(0.0, value), self.total)
        if ticks is not None:
            self.ticks = ticks
        self.update()

    def _x(self, t: float) -> float:
        margin = _px(7)
        width = max(1, self.width() - 2 * margin)
        return margin + (width * t / self.total if self.total else 0.0)

    def paintEvent(self, _event) -> None:   # noqa: N802 (Qt)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        mid = self.height() / 2
        track = _px(4)
        left, right = self._x(0), self._x(self.total)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.CARD_BORDER))
        painter.drawRoundedRect(QRectF(left, mid - track / 2, right - left, track), 2, 2)
        painter.setBrush(QColor(theme.PRIMARY))
        painter.drawRoundedRect(QRectF(left, mid - track / 2, self._x(self.value) - left,
                                       track), 2, 2)
        pen = QPen(QColor(theme.TEXT_MUTED))
        pen.setWidthF(1.0)
        painter.setPen(pen)
        for tick in self.ticks:
            x = self._x(tick)
            painter.drawLine(QPointF(x, mid - _px(5)), QPointF(x, mid + _px(5)))
        if self.interactive:
            radius = _px(7)
            pen = QPen(QColor(theme.PRIMARY))
            pen.setWidthF(2.0)
            painter.setPen(pen)
            painter.setBrush(QColor(theme.CARD_BG))
            painter.drawEllipse(QPointF(self._x(self.value), mid), radius, radius)
        painter.end()

    def mousePressEvent(self, event) -> None:   # noqa: N802 (Qt)
        if not self.interactive or not self.total:
            return
        margin = _px(7)
        width = max(1, self.width() - 2 * margin)
        t = (event.position().x() - margin) / width * self.total
        self.seek.emit(min(max(0.0, t), self.total))


def _round_button(icon: str) -> QPushButton:
    button = QPushButton()
    button.setObjectName("roundPlay")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setFixedSize(_px(36), _px(36))
    button.setIcon(icons.icon(icon, theme.WHITE, size=_px(16)))
    button.setIconSize(QSize(_px(16), _px(16)))
    return button


def _square_button(icon: str, tip: str, *, checkable: bool = False) -> QToolButton:
    button = QToolButton()
    button.setObjectName("squareTool")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setCheckable(checkable)
    button.setToolTip(tip)
    button.setFixedSize(_px(36), _px(36))
    button.setIcon(icons.icon(icon, theme.TEXT_MUTED, selected_color=theme.PRIMARY,
                              size=_px(18)))
    button.setIconSize(QSize(_px(18), _px(18)))
    return button


class ScenarioViewer(QWidget):
    """Παράθυρο Προεπισκόπησης (``kind`` preview / step) ή Ζωντανής προβολής (live)."""

    closed = Signal()

    def __init__(self, store, kind: str, *, scenario: dict | None = None,
                 step_index: int | None = None, runner=None,
                 on_stop: Callable[[], None] | None = None,
                 mixer_factory: Callable[[SpectrumTap], object] | None = None,
                 parent: QWidget | None = None, autoplay: bool = True,
                 clock: Callable[[], float] = time.monotonic):
        super().__init__(parent, Qt.WindowType.Window)
        self.setObjectName("scenarioViewer")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowIcon(icons.app_icon())
        self.store = store
        self.kind = kind
        self.runner = runner
        self.on_stop = on_stop
        self.clock = clock
        self.step_index = step_index
        self.run_id: str | None = None
        self.started = False
        self.paused = False
        self.waiting = False
        self.ended: str | None = None        # None / "done" / "stopped"
        self.phase_text = ""
        self.closing = False
        if kind == "live":
            entry = runner.entry() if runner is not None else None
            if entry is None:
                raise ValueError("Δεν τρέχει σενάριο.")
            self.item = entry[0]
            status = runner.status()
            name = status.name if status else self.item["name"]
            title = LIVE_TITLE
        else:
            scenario = copy.deepcopy(scenario)
            name = scenario.get("name") or "Νέο σενάριο"
            self.full = scenario
            if kind == "step":
                step = dict(scenario["steps"][step_index])
                step["start"], step["delay"] = "run", 0      # κρατά το «Σβήνει μετά από» (§12.22)
                scenario = dict(scenario, steps=[step])
            self.item = store.preview_item(scenario)
            title = STEP_TITLE if kind == "step" else PREVIEW_TITLE
        self.name = name
        self.setWindowTitle(title.format(name=name))
        steps = self.item["steps"]
        self.timeline = sc.timeline(steps, [step.get("dur") for step in steps])
        self.total = self.timeline.duration
        self.tap = SpectrumTap()
        self.mixer = (mixer_factory or (lambda tap: Mixer(tap=tap)))(self.tap)
        if kind == "live":
            self.mixer.muted = True
        self.listener = QtScenarioListener()
        self.listener.event.connect(self._handle, Qt.ConnectionType.QueuedConnection)
        end_sound = None
        sounds = getattr(store, "sounds", None)
        if sounds is not None:
            end_sound = lambda: sounds.info("end").path   # noqa: E731
        self.player = ScenarioPlayer(StoreCache(store, self.item), self.mixer,
                                     listener=self.listener, end_sound=end_sound,
                                     log=lambda _s: None)
        self._build()
        self._fit_to_screen()
        self.timer = QTimer(self)
        self.timer.setInterval(TICK_MS)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        if kind == "live":
            self._sync()
        elif autoplay:
            self.start()
        self._refresh_bar()

    # -- κατασκευή --------------------------------------------------------------------------
    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.stage = ScenarioStage(self, clock=self.clock, levels=self.tap.levels)
        self.stage.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout.addWidget(self.stage, 1)
        line = QFrame()
        line.setObjectName("dialogSeparator")
        line.setFixedHeight(1)
        layout.addWidget(line)
        bar = QWidget()
        bar.setObjectName("viewerBar")
        bar.setFixedHeight(_px(BAR_H))
        row = QHBoxLayout(bar)
        row.setContentsMargins(_px(18), _px(8), _px(18), _px(8))
        row.setSpacing(_px(12))
        self.play_button = None
        if self.kind == "preview":
            self.play_button = _round_button("pause")
            self.play_button.clicked.connect(self.toggle)
            row.addWidget(self.play_button)
        elif self.kind == "step":
            self.play_button = _round_button("replay")
            self.play_button.setToolTip("Ξανά")
            self.play_button.clicked.connect(self.start)
            row.addWidget(self.play_button)
        middle_box = QWidget()
        middle_box.setMinimumWidth(_px(200))
        middle = QVBoxLayout(middle_box)
        middle.setContentsMargins(0, 0, 0, 0)
        middle.setSpacing(_px(2))
        label_row = QHBoxLayout()
        label_row.setSpacing(_px(6))
        self.label_icon = QLabel()
        self.label = QLabel()
        self.label.setMinimumWidth(1)
        self.label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        label_row.addWidget(self.label_icon)
        label_row.addWidget(self.label, 1)
        middle.addLayout(label_row)
        self.bar = TimeBar(interactive=self.kind == "preview")
        self.bar.seek.connect(self.seek)
        self.bar.setVisible(self.kind != "step")
        self.bar.set_state(self.total, 0.0, phase_ticks(self.timeline))
        middle.addWidget(self.bar)
        row.addWidget(middle_box, 1)
        self.time_label = QLabel()
        self.time_label.setObjectName("muted")
        self.time_label.setVisible(self.kind != "step")
        row.addWidget(self.time_label)
        self.continue_button = QPushButton(CONTINUE)
        self.continue_button.setObjectName("primaryAction")
        self.continue_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.continue_button.clicked.connect(self.continue_)
        self.continue_button.hide()
        row.addWidget(self.continue_button)
        self.grid_button = None
        self.mute_button = None
        self.stop_button = None
        self.close_button = None
        if self.kind in ("preview", "step"):
            self.grid_button = _square_button("grid", GRID_TIP, checkable=True)
            self.grid_button.toggled.connect(self._grid)
            row.addWidget(self.grid_button)
            if self.kind == "step":
                self.grid_button.setChecked(True)
        else:
            self.mute_button = _square_button("vol_off", "Ήχος στον Manager", checkable=True)
            self.mute_button.toggled.connect(self._mute)
            row.addWidget(self.mute_button)
            self.stop_button = QPushButton(STOP)
            self.stop_button.setObjectName("pill")
            self.stop_button.setProperty("tone", "stop")
            self.stop_button.setIcon(icons.icon("stop", theme.LIVE, size=_px(14)))
            self.stop_button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.stop_button.clicked.connect(self.ask_stop)
            row.addWidget(self.stop_button)
            self.close_button = QPushButton(CLOSE)
            self.close_button.setObjectName("pill")
            self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.close_button.clicked.connect(self.close)
            row.addWidget(self.close_button)
        layout.addWidget(bar)

    def _fit_to_screen(self) -> None:
        fraction = LIVE_FRACTION if self.kind == "live" else PREVIEW_FRACTION
        screen = self.screen() or QGuiApplication.primaryScreen()
        width = 1040
        limit = 10_000
        if screen is not None:
            area = screen.availableGeometry()
            width = round(area.width() * fraction)
            limit = round(area.height() * 0.9)
        height = round(width * 9 / 16) + _px(BAR_H) + 1
        if height > limit:
            width = round((limit - _px(BAR_H) - 1) * 16 / 9)
            height = limit
        self.resize(width, height)

    # -- έλεγχος (Προεπισκόπηση) ------------------------------------------------------------
    def _command(self, op: str, **fields) -> None:
        data = {"op": op, "run": self.run_id, **fields}
        if op == "run":
            data.update(sid=self.item["id"], srev=self.item["srev"], name=self.name[:40])
        self.player.command(data)

    def start(self) -> None:
        """Από την αρχή (νέα εκτέλεση)."""
        if self.run_id is not None and not self.ended:
            self._command("stop", why="done")
        self.run_id = secrets.token_hex(8)
        self.ended = None
        self.paused = False
        self.waiting = False
        self.started = True
        self.stage.freeze(False)
        self._command("run", seg=0, at=0)
        self._grid(self.grid_button.isChecked() if self.grid_button else False)
        self._refresh_bar()

    def position(self) -> float:
        """Συνολικός χρόνος από την αρχή του σεναρίου."""
        where = self.player.position()
        if where is None:
            return 0.0
        segment, pos = where
        starts = offsets(self.timeline)
        base = starts[segment] if segment < len(starts) else self.total
        return min(self.total, base + pos)

    def toggle(self) -> None:
        if not self.started or self.ended:
            self.start()
            return
        where = self.player.position()
        segment, pos = where if where else (0, 0.0)
        if self.paused:
            self.paused = False
            self.stage.freeze(False)
            self._command("run", seg=segment, at=int(pos * 1000))
        else:
            self.paused = True
            self._command("pause", seg=segment, at=int(pos * 1000))
            self.stage.freeze(True)
        self._refresh_bar()

    def seek(self, t: float) -> None:
        if self.kind != "preview":
            return
        if not self.started or self.ended:
            self.start()
        segment, pos = locate(self.timeline, t)
        self.waiting = False
        self.continue_button.hide()
        self.paused = False
        self.stage.freeze(False)
        self._command("run", seg=segment, at=int(pos * 1000))
        self._refresh_bar()

    def continue_(self) -> None:
        if self.kind == "live":
            if self.runner is not None:
                self.runner.continue_()
            return
        where = self.player.position()
        segment = where[0] if where else 0
        self.waiting = False
        self.continue_button.hide()
        self._command("run", seg=segment + 1, at=0)
        self._refresh_bar()

    def _grid(self, on: bool) -> None:
        highlight = None
        if self.kind == "step" and self.item["steps"]:
            highlight = self.item["steps"][0].get("area")
        self.stage.set_grid(on, highlight if on else None)

    # -- Ζωντανή προβολή --------------------------------------------------------------------
    def _mute(self, on: bool) -> None:
        """Το κουμπί ηχείου: πατημένο = ακούγεται στον Manager."""
        self.mixer.muted = not on
        self.mute_button.setIcon(icons.icon("volume" if on else "vol_off", theme.TEXT_MUTED,
                                            selected_color=theme.PRIMARY, size=_px(18)))

    def ask_stop(self) -> None:
        if self.on_stop is not None:
            self.on_stop()
        self._sync()

    def _sync(self) -> None:
        """Ακολουθεί την πραγματική εκτέλεση (κάθε TICK_MS)."""
        runner = self.runner
        status = runner.status() if runner is not None else None
        if status is None or (self.run_id is not None and status.run != self.run_id):
            if self.run_id is not None and not self.ended:
                why = "done"
                last = getattr(runner, "last_end", None)
                if last is not None and last[0] == self.run_id:
                    why = last[1]
                self._command("stop", why=why)
                self.ended = why
                self._refresh_bar()
            return
        local = self.player.position()
        if self.run_id is None:
            self.run_id = status.run
            self.started = True
            self._command("run", seg=status.segment, at=int(status.position * 1000))
            if status.paused:
                self._command("pause", seg=status.segment, at=int(status.position * 1000))
                self.paused = True
            return
        if status.paused != self.paused:
            self.paused = status.paused
            op = "pause" if status.paused else "run"
            self._command(op, seg=status.segment, at=int(status.position * 1000))
            return
        if status.paused or status.waiting:
            return
        if local is None or local[0] != status.segment or \
                abs(local[1] - status.position) > SYNC_DRIFT:
            self.waiting = False
            self._command("run", seg=status.segment, at=int(status.position * 1000))

    # -- γεγονότα του player --------------------------------------------------------------
    def _handle(self, name: str, args: tuple) -> None:
        getattr(self, f"_on_{name}")(*args)

    def _on_prepare(self, items) -> None:
        self.stage.prepare(items, self.stage.size())

    def _on_started(self, _run, _name, _phases) -> None:
        self.stage.reset()

    def _on_phase(self, number, total, title) -> None:
        if self.kind == "step":
            return
        self.phase_text = f"Βήμα {number}/{total}" + (f" · {title}" if title else "")
        row = next((r for r in self.timeline.rows if r.phase == number and r.phase_first),
                   None)
        self._set_label(self.phase_text, sv.STEP_ICONS[row.step["type"]] if row else None)

    def _on_show(self, key, step, path, instant) -> None:
        self.stage.show_step(key, step, path, instant=instant)

    def _on_hide(self, key, instant) -> None:
        self.stage.hide_step(key, instant=instant)

    def _on_clear(self, area, instant) -> None:
        self.stage.clear(area, instant=instant)

    def _on_waiting(self) -> None:
        if self.kind != "live":          # στη Ζωντανή προβολή αποφασίζει η πραγματική εκτέλεση
            self.waiting = True
        where = self.player.position()
        number = self.timeline.phases
        if where is not None:
            later = [r.phase for r in self.timeline.rows if r.segment > where[0]]
            number = min(later) if later else number
        self._set_label(f"Βήμα {number}/{self.timeline.phases} · "
                        f"{sc.TYPE_LABELS['manual']}", "hand")
        self.continue_button.setVisible(self.waiting)
        self._refresh_bar()

    def _on_paused(self, _paused) -> None:
        pass

    def _on_finished(self, stopped) -> None:
        if self.kind != "live":
            self.ended = "stopped" if stopped else "done"
        self.waiting = False
        self.continue_button.hide()
        self._refresh_bar()

    # -- εμφάνιση -------------------------------------------------------------------------
    def _set_label(self, text: str, icon: str | None) -> None:
        self.label.setText(text)
        self.label.setToolTip(text)
        if icon:
            self.label_icon.setPixmap(icons.icon(icon, theme.TEXT, size=_px(16)).pixmap(
                _px(16), _px(16)))
        self.label_icon.setVisible(bool(icon))

    def _refresh_bar(self) -> None:
        if self.kind == "step" and not self.label.text():
            self._set_label(*self._step_label())
        if self.kind == "preview" and self.play_button is not None:
            playing = self.started and not self.paused and not self.ended and not self.waiting
            self.play_button.setIcon(icons.icon(
                "pause" if playing else ("replay" if self.ended else "play"), theme.WHITE,
                size=_px(16)))
            self.play_button.setToolTip(
                "Παύση" if playing else ("Ξανά" if self.ended else "Αναπαραγωγή"))
        if self.kind == "live":
            if self.ended:
                self._set_label(DONE if self.ended == "done" else STOPPED, None)
            self.stop_button.setEnabled(not self.ended)
            self.continue_button.setVisible(self.waiting and not self.ended)
        now = self.total if self.ended == "done" else self.position()
        self.bar.set_state(self.total, now)
        self.time_label.setText(f"{sc.time_text(now)} / {sc.time_text(self.total)}")

    def _step_label(self) -> tuple[str, str]:
        """«Βήμα 5/5 · Κείμενο · Κάτω-Αριστερά → Κάτω-Δεξιά» (mockup p-step)."""
        step = self.full["steps"][self.step_index]
        resolved = self.store.preview_item(self.full)["steps"]
        full_timeline = sc.timeline(resolved, [s.get("dur") for s in resolved])
        row = full_timeline.rows[self.step_index]
        detail = (sc.area_label(step.get("area")) if step["type"] in sc.VISUAL_STEPS
                  else sc.step_title(step))
        return (f"Βήμα {row.phase}/{full_timeline.phases} · {sc.TYPE_LABELS[step['type']]}"
                f" · {detail}", sv.STEP_ICONS[step["type"]])

    def _tick(self) -> None:
        if self.kind == "live":
            status = self.runner.status() if self.runner is not None else None
            if status is not None and not self.ended:
                self.waiting = status.waiting
            # Όπως στους Clients (§12.31): όσο γίνεται ζωντανή ανακοίνωση το φάσμα σβήνει.
            self.stage.hide_spectrum(bool(getattr(self.runner, "live_announcement", False))
                                     and status is not None)
            self._sync()
        self._refresh_bar()

    def closeEvent(self, event) -> None:   # noqa: N802 (Qt)
        if not self.closing:
            self.closing = True
            self.timer.stop()
            try:
                self.player.close()
                self.mixer.close()
            except Exception:  # noqa: BLE001
                pass
            self.closed.emit()
        super().closeEvent(event)

    def dump(self) -> dict:
        return {"kind": self.kind, "title": self.windowTitle(), "label": self.label.text(),
                "time": self.time_label.text(), "paused": self.paused,
                "waiting": self.waiting, "ended": self.ended,
                "muted": getattr(self.mixer, "muted", None),
                "continue": self.continue_button.isVisible(),
                "visible": self.stage.visible_keys(), "grid": self.stage.grid}


__all__ = ["ScenarioViewer", "StoreCache", "TimeBar", "locate", "offsets", "phase_ticks"]
