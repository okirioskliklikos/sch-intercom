"""Σενάρια: ό,τι δείχνουν η σελίδα «Σενάρια» και ο επεξεργαστής, χωρίς Qt (για tests).

Mockups ``senaria/vivliothiki-pafsi/v4`` (βιβλιοθήκη) και ``senaria/epexergasia/v9``
(επεξεργαστής), docs/scenarios.md §7.
"""
from __future__ import annotations

from datetime import date

from shared import scenario as sc
from shared.room_names import short_room

#: Εικονίδιο γραμμής βήματος (shared.ui.icons).
STEP_ICONS = {"chime_start": "bell", "chime_end": "bell", "alarm": "alert", "audio": "music",
              "text": "text_lines", "image": "image", "anim": "film", "spectrum": "spectrum",
              "clear": "eraser", "wait": "wait", "step_end": "flag", "manual": "hand"}
#: Μενού «Προσθήκη βήματος» (None = διαχωριστικό), όπως στο mockup edit-add.
ADD_MENU = ["chime_start", "chime_end", "alarm", None, "audio", "text", "image", "anim",
            "spectrum", "clear", None, "wait", "step_end", "manual"]
ADD_LABELS = {**sc.TYPE_LABELS, "audio": "Αρχείο ήχου…", "image": "Εικόνα…",
              "anim": "Κινούμενη εικόνα…", "clear": "Καθαρισμός περιοχής",
              "manual": "Χειροκίνητη συνέχεια"}


def new_step(kind: str, *, first: bool = False) -> dict:
    """Νέο βήμα με τις προεπιλογές του επεξεργαστή."""
    step = {"id": sc.new_id(8), "type": kind, "start": "run" if first else "after", "delay": 0}
    if kind in sc.VISUAL_STEPS:
        low, high, default = sc.TEXT_SIZE if kind == "text" else sc.IMAGE_SIZE
        step.update(area=[1, 0, 1, 2] if kind == "text" else [0, 0, 2, 2],
                    halign="center", valign="middle", size=default, hide=None)
        if kind == "spectrum":
            step.update(size=80, palette="violet", intensity="mid")
    if kind == "text":
        step["text"] = ""
    if kind in ("audio", "image", "anim"):
        step["title"] = ""
    if kind == "clear":
        step["area"] = None
    if kind == "wait":
        step["seconds"] = 60
    if kind in sc.STEP_BREAKS:
        return {"id": step["id"], "type": kind}
    if not first and kind in sc.VISUAL_STEPS:
        step["start"] = "with"
    return step


def step_detail(step: dict, files: dict) -> str:
    """Ό,τι ακολουθεί τον τίτλο σε γκρι: « · αρχείο · περιοχή»."""
    parts = []
    if step["type"] == "spectrum":
        parts.append(sc.spectrum_label(step))      # το βίντεο το φτιάχνει ο Manager
    elif step.get("file"):
        entry = files.get(step["file"])
        parts.append(entry["name"] if entry else "λείπει το αρχείο")
    if step["type"] in sc.VISUAL_STEPS and step["type"] != "text":
        parts.append(sc.area_label(step["area"]))
    if step["type"] == "clear":
        parts.append(sc.area_label(step.get("area")))
    return "".join(f" · {part}" for part in parts)


def step_lines(steps: list[dict], files: dict, sounds: dict | None,
               *, scheduled: bool = False) -> list[dict]:
    """Οι γραμμές του πίνακα βημάτων (βιβλιοθήκη και επεξεργαστής)."""
    timeline = sc.timeline(steps, [sc.step_duration(step, files, sounds) for step in steps])
    lines = []
    for row in timeline.rows:
        step = row.step
        kind = step["type"]
        labels = sc.START_LABELS if row.phase <= 1 else sc.START_LABELS_LATER
        title = sc.step_title(step)
        if kind == "step_end":
            title = f"-- {title} --"
        lines.append({"index": row.index, "icon": STEP_ICONS[kind],
                      "number": str(row.phase) if row.phase_first else "",
                      "phase": row.phase, "title": title, "marker": kind == "step_end",
                      "detail": step_detail(step, files),
                      "start": "" if kind in sc.STEP_BREAKS else labels[step.get("start", "after")],
                      "span": sc.span_text(row, scheduled=scheduled)})
    return lines


def library_rows(store, status=None, *, today: date | None = None) -> list[dict]:
    """Γραμμές της βιβλιοθήκης: χειροκίνητα πρώτα, μετά προγραμματισμένα."""
    rows = []
    for scenario in store.scenarios():
        timeline = store.timeline(scenario)
        running = status is not None and status.scenario_id == scenario["id"]
        paused = scenario["mode"] == "scheduled" and _paused(scenario, today)
        rows.append({
            "id": scenario["id"], "name": scenario["name"], "mode": scenario["mode"],
            "color": scenario.get("color"), "steps": timeline.phases,
            "duration": sc.time_text(timeline.duration),
            "rooms": sc.rooms_text(_ordered(scenario["rooms"]), short_room),
            "rooms_full": sc.rooms_text(_ordered(scenario["rooms"])),
            "schedule": (status.label if running else sc.schedule_text(scenario, today)),
            "running": running, "paused": paused, "empty": sc.is_empty(scenario["steps"])})
    return rows


def _paused(scenario: dict, today: date | None) -> bool:
    paused = scenario["schedule"].get("paused")
    if paused == "forever":
        return True
    if paused:
        return date.fromisoformat(paused) >= (today or date.today())
    return False


def _ordered(rooms):
    """Αποδέκτες στη σειρά της σελίδας «Αίθουσες» (None = όλες)."""
    if rooms is None:
        return None
    from director.room_order import sort_rooms
    return sort_rooms(rooms)


def missing_text(rooms: list[str]) -> str:
    """Κίτρινη σημείωση κάτω από τη γραμμή (απόφαση 8/12)."""
    names = ", ".join(short_room(room) for room in _ordered(rooms))
    where = "στην αίθουσα" if len(rooms) == 1 else "στις αίθουσες"
    return f"Λείπουν αρχεία {where} {names}"


__all__ = ["ADD_LABELS", "ADD_MENU", "STEP_ICONS", "library_rows",
           "missing_text", "new_step", "step_detail", "step_lines"]
