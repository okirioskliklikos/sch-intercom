"""5C1: κατάσταση Client για το tray/παράθυρο και τοπικό ιστορικό ανακοινώσεων.

Χωρίς Qt, ώστε να ελέγχεται παντού. Το δίκτυο/ήχος ενημερώνει το ``ClientStatus`` από
τα δικά του threads· το GUI ακούει αλλαγές (listener) και διαβάζει ``snapshot()``.
Εμφάνιση και κείμενα: docs/phase5.md §6, docs/ui-style.md §10.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import threading
import time
from collections.abc import Callable

from shared.room_names import room_title, short_room

#: Μόνο για δοκιμές/ανάπτυξη: 1 = χωρίς tray, όπως πριν από το 5C1.
NO_TRAY_ENV = "SCH_INTERCOM_NO_TRAY"

# --- Καταστάσεις σύνδεσης ------------------------------------------------------------
SEARCHING = "searching"        # discovery, κανένας Manager ακόμη
CONNECTING = "connecting"      # TLS/HELLO σε εξέλιξη
CONNECTED = "connected"
UNAPPROVED = "unapproved"      # δεν είναι εγκεκριμένη (χρειάζεται κωδικός εγκατάστασης)
REVOKED = "revoked"            # ήταν εγκεκριμένη (είδε μητρώο) και πλέον απορρίπτεται
INCOMPATIBLE = "incompatible"  # άλλο πρωτόκολλο ήχου· αναμονή ενημέρωσης
FULL = "full"                  # ο Manager έχει ήδη 70 υπολογιστές
ERROR = "error"                # π.χ. ξένος Manager, δύο Managers
NAMING = "naming"              # 5C3: κλώνος· αναμονή ονόματος στο παράθυρο πριν από το αίτημα

LABELS = {
    SEARCHING: "Αναζήτηση Manager…",
    CONNECTING: "Σύνδεση…",
    CONNECTED: "Συνδεδεμένος",
    UNAPPROVED: "Χωρίς εγγραφή",
    REVOKED: "Ανακλήθηκε",
    INCOMPATIBLE: "Ασύμβατη έκδοση",
    FULL: "Ο Manager είναι γεμάτος",
    ERROR: "Σφάλμα σύνδεσης",
    NAMING: "Αναμονή ονόματος",
}
#: Χρώμα κουκκίδας/κειμένου: ok = πράσινο, wait = κίτρινο, bad = κόκκινο.
TONES = {
    SEARCHING: "wait", CONNECTING: "wait", CONNECTED: "ok",
    FULL: "wait", NAMING: "wait", UNAPPROVED: "bad", REVOKED: "bad", INCOMPATIBLE: "bad", ERROR: "bad",
}
NEW_COMPUTER = "Νέος υπολογιστής"

# --- Ενημέρωση (από τον Updater) ------------------------------------------------------
UPDATE_CURRENT = "current"
UPDATE_STATES = ("current", "downloading", "waiting", "ready", "installed", "failed")

WEEKDAYS = ("Δευτέρα", "Τρίτη", "Τετάρτη", "Πέμπτη", "Παρασκευή", "Σάββατο", "Κυριακή")


class ClientStatus:
    """Thread-safe κατάσταση· κάθε αλλαγή ειδοποιεί τους listeners (χωρίς polling)."""

    FIELDS = ("state", "since", "detail", "room", "name", "manager", "fingerprint",
              "version", "update", "volume", "mute_others", "device", "client_id",
              "live_since", "approved_before",
              # Δ: κωδικός στην κάρτα «Επανεγγραφή» {state: busy|wrong|error|done, detail}.
              "reenroll",
              # 5C2: κλίμακα παραθύρου (%) και αίτημα αλλαγής {room, name, state}.
              "scale", "change",
              # 5C3: κλώνος που περιμένει όνομα {origin_room, origin_name, room, name, deadline}.
              "naming",
              # Α3: animation του παραθύρου ανακοίνωσης {mode, manual, graphics, check}.
              "animation",
              # Α4: κείμενο της τρέχουσας ανακοίνωσης {id, mode, text} ή None.
              "live_text",
              # Επιβεβαίωση ακρόασης {id, question, deadline, state} ή None (client.confirm).
              "confirm")

    def __init__(self, *, clock: Callable[[], float] = time.time, **initial):
        self.clock = clock
        self._lock = threading.Lock()
        self._listeners: list[Callable[[], None]] = []
        self._data: dict = dict.fromkeys(self.FIELDS)
        self._data.update(state=SEARCHING, since=clock(), detail="", update=None,
                          mute_others=False, approved_before=False)
        self._data.update(initial)
        self.changes = 0

    def add_listener(self, listener: Callable[[], None]) -> None:
        with self._lock:
            self._listeners.append(listener)

    def snapshot(self) -> dict:
        with self._lock:
            data = dict(self._data)
        if data["update"] is not None:
            data["update"] = dict(data["update"])
        if data["reenroll"] is not None:
            data["reenroll"] = dict(data["reenroll"])
        if data["change"] is not None:
            data["change"] = dict(data["change"])
        if data["naming"] is not None:
            data["naming"] = dict(data["naming"])
        if data["animation"] is not None:
            data["animation"] = dict(data["animation"])
        if data["live_text"] is not None:
            data["live_text"] = dict(data["live_text"])
        if data["confirm"] is not None:
            data["confirm"] = dict(data["confirm"])
        return data

    def update(self, **fields) -> bool:
        unknown = set(fields) - set(self.FIELDS)
        if unknown:
            raise KeyError(", ".join(sorted(unknown)))
        with self._lock:
            changed = {k: v for k, v in fields.items() if self._data.get(k) != v}
            if not changed:
                return False
            self._data.update(changed)
            self.changes += 1
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener()
            except Exception:  # noqa: BLE001 — το GUI δεν σταματά ποτέ το δίκτυο
                pass
        return True

    def set_state(self, state: str, detail: str = "") -> None:
        if state not in LABELS:
            raise ValueError(state)
        with self._lock:
            same = self._data["state"] == state
        fields = {"state": state, "detail": detail}
        if not same:
            fields["since"] = self.clock()
        if state == CONNECTED:
            fields["approved_before"] = True
        self.update(**fields)

    def set_update(self, state: str, version: str | None = None, detail: str = "",
                   progress: int | None = None) -> None:
        current = self.snapshot()["update"] or {}
        if state == "failed" and not detail and current.get("state") == "failed" \
                and current.get("version") == version:
            detail = current.get("detail", "")   # ίδια αποτυχία, χωρίς νέα αιτία
        self.update(update={"state": state, "version": version, "detail": detail,
                            "progress": progress})


# --- Κείμενα (ίδια σε tray, παράθυρο και live test) -----------------------------------
def tone(snap: dict) -> str:
    """Χρώμα κουκκίδας tray: κόκκινη και για αποτυχία ενημέρωσης (phase5 §6.1)."""
    base = TONES[snap["state"]]
    if base == "ok" and (snap.get("update") or {}).get("state") == "failed":
        return "bad"
    return base


def title(snap: dict) -> str:
    """«Γ1 · Board1»: η αίθουσα σύντομα για την τρέχουσα σχολική χρονιά (shared.room_names)."""
    if snap.get("room") and snap.get("name"):
        return room_title(snap["room"], snap["name"])
    return NEW_COMPUTER


def status_label(snap: dict) -> str:
    return LABELS[snap["state"]]


#: Πρώτη γραμμή του tooltip του tray (απόφαση χρήστη 4/12/2026).
TOOLTIP_APP = "School Intercom Client"


def tooltip(snap: dict) -> str:
    """«School Intercom Client» και από κάτω «αίθουσα · PC — κατάσταση»."""
    text = f"{TOOLTIP_APP}\n{title(snap)} — {status_label(snap)}"
    if (snap.get("update") or {}).get("state") == "failed":
        text += " · αποτυχία ενημέρωσης"
    return text


def menu_title(snap: dict) -> str:
    """Η γκρι γραμμή του μενού tray, με κουκκίδα ``tone`` (4/12/2026: χωρίς δεύτερη γραμμή
    κατάστασης· ακολουθούν «Ιστορικό…» και «Ρυθμίσεις…», χωρίς Έξοδο)."""
    return title(snap)


def clock_text(when: float, *, now: float | None = None) -> str:
    """«08:02» σήμερα, αλλιώς «26/11 08:02»."""
    now = time.time() if now is None else now
    moment = time.localtime(when)
    if time.strftime("%Y%m%d", moment) == time.strftime("%Y%m%d", time.localtime(now)):
        return time.strftime("%H:%M", moment)
    return time.strftime("%d/%m %H:%M", moment)


def short_fingerprint(fingerprint: str | None) -> str:
    """«84:28:5C:A1 … 7E:41:9D:33» από hex SHA-256 (mockup Πληροφορίες)."""
    if not fingerprint:
        return ""
    pairs = [fingerprint[i:i + 2].upper() for i in range(0, len(fingerprint), 2)]
    if len(pairs) <= 8:
        return ":".join(pairs)
    return ":".join(pairs[:4]) + " … " + ":".join(pairs[-4:])


def update_text(update: dict | None) -> tuple[str, str, str]:
    """(κείμενο, tone, αιτία) για τη γραμμή «Ενημέρωση»."""
    if not update:
        return "—", "muted", ""
    state, version = update.get("state"), update.get("version") or ""
    if state in (UPDATE_CURRENT, "installed"):
        return "Ενημερωμένη", "ok", ""
    if state == "downloading":
        progress = update.get("progress")
        suffix = f" · {progress}%" if isinstance(progress, int) else ""
        return f"Λήψη {version}{suffix}", "", ""
    if state == "waiting":
        return f"Λήψη {version} σε παύση", "muted", update.get("detail") or ""
    if state == "ready":
        return f"Έτοιμη η {version}· εναλλαγή μετά τις ανακοινώσεις", "", ""
    if state == "failed":
        return f"Αποτυχία ενημέρωσης {version}".rstrip(), "err", update.get("detail") or ""
    if state == "none":
        return "Χωρίς εγκατάσταση (ανάπτυξη)", "muted", ""
    return str(state), "", ""


def volume_text(snap: dict) -> str:
    volume = snap.get("volume")
    if volume is None:
        text = "Χωρίς αλλαγή έντασης"
    else:
        text = f"{volume}%"
    if snap.get("mute_others"):
        text += " · σίγαση άλλων ήχων"
    return text


def info_rows(snap: dict, *, now: float | None = None) -> list[dict]:
    """Γραμμές της καρτέλας «Ρυθμίσεις» (ετικέτα, τιμή, tone, mono, σημείωση)."""
    rows = [{"label": "Κατάσταση", "value": status_label(snap), "tone": tone_name(snap),
             "dot": True, "note": f"από {clock_text(snap['since'], now=now)}"
             if snap.get("since") else ""}]
    if snap.get("detail") and snap["state"] != CONNECTED:
        rows[0]["note"] = (rows[0]["note"] + " · " if rows[0]["note"] else "") + snap["detail"]
    rows.append({"label": "Αίθουσα", "value": short_room(snap.get("room")) or "—"})
    # 5C2: «Αλλαγή…» τέρμα δεξιά στη γραμμή του Υπολογιστή (δεν κρύβεται ποτέ) και
    # «Κλίμακα» ακριβώς πάνω από τον Director (αποφάσεις χρήστη 28/11/2026).
    naming = snap["state"] == NAMING
    # 5C3 (mockup): στην αναμονή ονόματος το όνομα δίνεται στην κάρτα από πάνω.
    rows.append({"label": "Υπολογιστής", "value": snap.get("name") or "—",
                 "action": ACTION_CHANGE if change_mode(snap) == MODE_CHANGE else ""})
    if not naming:
        rows.append({"label": "Κλίμακα", "value": scale_text(snap.get("scale")),
                     "action": ACTION_SCALE})
        animation = snap.get("animation")
        if animation:
            # Α3: κάτω από την Κλίμακα· σημείωση από τον έλεγχο γραφικών (mockup 5-grafika).
            value, note, tone = animation_row(animation)
            rows.append({"label": "Animation", "value": value, "note": note,
                         "note_tone": tone, "action": ACTION_ANIMATION})
    rows.append({"label": "Manager", "value": snap.get("manager") or "—"})
    if snap.get("fingerprint"):
        rows.append({"label": "Αποτύπωμα Manager",
                     "value": short_fingerprint(snap["fingerprint"]), "mono": True})
    rows.append({"label": "Έκδοση", "value": snap.get("version") or "—"})
    if snap["state"] == CONNECTED or snap.get("update"):
        text, update_tone, reason = update_text(snap.get("update"))
        rows.append({"label": "Ενημέρωση", "value": text, "tone": update_tone, "note": reason})
    if snap["state"] == CONNECTED or snap.get("approved_before"):
        rows.append({"label": "Ένταση ανακοίνωσης", "value": volume_text(snap)})
        rows.append({"label": "Συσκευή ήχου", "value": snap.get("device") or "Προεπιλογή"})
    rows.append({"label": "ID υπολογιστή", "value": snap.get("client_id") or "—", "mono": True})
    for row in rows:
        row.setdefault("action", "")
        row.setdefault("tone", "")
        row.setdefault("mono", False)
        row.setdefault("note", "")
        row.setdefault("dot", False)
        row.setdefault("note_tone", "")
    return rows


ACTION_CHANGE = "change"
ACTION_SCALE = "scale"
ACTION_ANIMATION = "animation"
#: Α3: τα δύο animation του παραθύρου ανακοίνωσης (client/popup.py).
ANIMATION_SPECTRUM = "spectrum"
ANIMATION_SIMPLE = "simple"
ANIMATION_LABELS = {ANIMATION_SPECTRUM: "Φάσμα", ANIMATION_SIMPLE: "Απλό"}
#: Βαθμονόμηση γραφικών (#125): ο έλεγχος στην πρώτη εκκίνηση (client.graphics_check) γράφει
#: ένα προφίλ ``graphics`` στο client-settings.json· η χειροκίνητη επιλογή κερδίζει πάντα,
#: εκτός αν λείπει το OpenGL (τότε παίζει «Απλό» μέχρι τον επόμενο επανέλεγχο).
GRAPHICS_OK = "ok"            # OpenGL με κάρτα γραφικών, «Φάσμα» κάτω από το όριο
GRAPHICS_CPU = "cpu"          # «Φάσμα» πάνω από το όριο CPU
GRAPHICS_TIMEOUT = "timeout"  # δεν τελείωσε στα 30 s
GRAPHICS_NO_GL = "nogl"       # χωρίς OpenGL ή μόνο OpenGL λογισμικού (llvmpipe κ.λπ.)
GRAPHICS_CRASH = "crash"      # ο οδηγός γραφικών «έσκασε» στον έλεγχο
GRAPHICS_RUNTIME = "runtime"  # σφάλμα OpenGL σε πραγματική ανακοίνωση
GRAPHICS_RESULTS = (GRAPHICS_OK, GRAPHICS_CPU, GRAPHICS_TIMEOUT, GRAPHICS_NO_GL,
                    GRAPHICS_CRASH, GRAPHICS_RUNTIME)
GRAPHICS_MISSING_GL = (GRAPHICS_NO_GL, GRAPHICS_CRASH, GRAPHICS_RUNTIME)
#: Κατάσταση ελέγχου που δεν αποθηκεύεται: τρέχει / διακόπηκε από ανακοίνωση.
CHECK_RUNNING = "running"
CHECK_STOPPED = "stopped"
NO_GL_TEXT = "Απουσία OpenGL"


def clean_graphics(profile) -> dict | None:
    """``graphics`` του client-settings.json: {result, date, renderer, vendor, percent,
    software} ή None (δεν έγινε ακόμη έλεγχος ή άκυρο)."""
    if not isinstance(profile, dict) or profile.get("result") not in GRAPHICS_RESULTS:
        return None
    percent = profile.get("percent")
    if isinstance(percent, bool) or not isinstance(percent, (int, float)) or \
            not 0 <= percent <= 1000:
        percent = None
    if profile["result"] in (GRAPHICS_OK, GRAPHICS_CPU) and percent is None:
        return None             # μέτρηση χωρίς έγκυρο ποσοστό: άκυρο, ξανά έλεγχος
    return {"result": profile["result"], "date": str(profile.get("date") or "")[:32],
            "renderer": str(profile.get("renderer") or "")[:200],
            "vendor": str(profile.get("vendor") or "")[:200],
            "percent": None if percent is None else round(float(percent), 1),
            "software": bool(profile.get("software"))}


def gl_missing(profile: dict | None) -> bool:
    return bool(profile) and profile["result"] in GRAPHICS_MISSING_GL


def graphics_suggestion(profile: dict | None) -> str | None:
    """Τι προτείνει ο έλεγχος (None: δεν έχει γίνει)."""
    if not profile:
        return None
    return ANIMATION_SPECTRUM if profile["result"] == GRAPHICS_OK else ANIMATION_SIMPLE


def effective_animation(manual: str | None, profile: dict | None) -> str:
    """Ποιο animation παίζει: χωρίς OpenGL πάντα «Απλό»· αλλιώς η χειροκίνητη επιλογή, αλλιώς
    η πρόταση του ελέγχου, αλλιώς «Φάσμα» (μέχρι να τελειώσει ο πρώτος έλεγχος)."""
    if gl_missing(profile):
        return ANIMATION_SIMPLE
    if manual in ANIMATION_LABELS:
        return manual
    return graphics_suggestion(profile) or ANIMATION_SPECTRUM


def animation_row(animation: dict) -> tuple[str, str, str]:
    """(τιμή, σημείωση, χρώμα σημείωσης) της γραμμής «Animation» (mockup 5-grafika r1–r5)."""
    mode = animation.get("mode")
    value = ANIMATION_LABELS.get(mode, "—")
    profile = animation.get("graphics")
    if animation.get("check") == CHECK_RUNNING:
        return value, "· έλεγχος γραφικών σε εξέλιξη…", ""
    if gl_missing(profile):
        return value, f"· {NO_GL_TEXT}", ""
    suggestion = graphics_suggestion(profile)
    manual = animation.get("manual")
    if manual in ANIMATION_LABELS and suggestion and manual != suggestion:
        return value, f"· ο έλεγχος προτείνει «{ANIMATION_LABELS[suggestion]}»", "wait"
    if manual not in ANIMATION_LABELS and mode == ANIMATION_SIMPLE and profile:
        percent = profile.get("percent")
        return value, ("· από έλεγχο" + (f" ({percent:.0f}% CPU)" if percent is not None
                                         else "")), ""
    return value, "", ""


CHANGE_BUTTON = "Αλλαγή…"


def scale_text(scale) -> str:
    return f"{scale}%" if isinstance(scale, int) else "—"


# --- 5C2: «Αλλαγή…» αίθουσας/ονόματος ------------------------------------------------------
#: Τι κάνει το «Αλλαγή…» ανάλογα με την κατάσταση (phase5.md §6.5).
MODE_CHANGE = "change"   # εγκεκριμένος: αίτημα αλλαγής στον Manager, χωρίς κωδικό
MODE_NAME = "name"       # 5C3: κλώνος σε αναμονή ονόματος· το πρώτο αίτημα (με σύσταση)
MODE_NONE = ""           # ανακλήθηκε / χωρίς εγγραφή: μόνο η κάρτα με τον κωδικό
CHANGE_TITLE = "Αλλαγή αίθουσας ή ονόματος"
CHANGE_DIALOG = {
    MODE_CHANGE: ("Θα σταλεί αίτημα στον Manager. Τα στοιχεία αλλάζουν μόνο όταν το εγκρίνει.",
                  "Αποστολή αιτήματος"),
}
SCALE_TITLE = "Κλίμακα"
SCALE_INTRO = "Μέγεθος κειμένων και στοιχείων σε αυτό το παράθυρο."
SCALE_NOTE = "Ισχύει αμέσως· η σύνδεση και οι ανακοινώσεις δεν διακόπτονται."
SCALE_APPLY = "Εφαρμογή"


def change_mode(snap: dict) -> str:
    if snap["state"] == NAMING:
        return MODE_NAME
    if snap["state"] in (REVOKED, UNAPPROVED):
        return MODE_NONE
    if snap.get("approved_before") or snap["state"] == CONNECTED:
        return MODE_CHANGE
    return MODE_NONE


# --- Δ: κάρτα «Επανεγγραφή» με τον κωδικό εγκατάστασης (mockup kodikos-egkatastasis/client) ----
REENROLL_TITLE = "Επανεγγραφή"
ENROLL_TITLE = "Εγγραφή"
REENROLL_NOTE = "Από τον Manager: Ασφάλεια → Πιστοποιητικά"
REENROLL_BUSY = "Έλεγχος κωδικού…"
REENROLL_WRONG = "Ο κωδικός δεν έγινε δεκτός."
REENROLLED = "Ο υπολογιστής εγκρίθηκε ξανά με νέα ταυτότητα."
ENROLLED = "Ο υπολογιστής εγκρίθηκε."


def code_card(snap: dict) -> dict | None:
    """Η κάρτα κωδικού: {title, text (rich), button, status, tone} ή None αν δεν χρειάζεται."""
    state = snap["state"]
    if state not in (REVOKED, UNAPPROVED):
        return None
    revoked = state == REVOKED
    who = room_title(snap.get("room") or "", snap.get("name") or "")
    target = f" ως <b>{_html(who)}</b>" if snap.get("room") and snap.get("name") else ""
    text = ("Γράψτε τον κωδικό εγκατάστασης του Manager. Ο υπολογιστής θα πάρει νέα ταυτότητα"
            f"{target} και θα εγκριθεί αυτόματα." if revoked else
            f"Γράψτε τον κωδικό εγκατάστασης του Manager. Ο υπολογιστής θα εγγραφεί{target} "
            "και θα εγκριθεί αυτόματα.")
    reenroll = snap.get("reenroll") or {}
    status, tone_ = "", ""
    if reenroll.get("state") == "busy":
        status, tone_ = REENROLL_BUSY, "busy"
    elif reenroll.get("state") == "wrong":
        status, tone_ = REENROLL_WRONG, "bad"
    elif reenroll.get("state") == "error":
        status, tone_ = reenroll.get("detail") or "Δεν έγινε σύνδεση με τον Manager.", "bad"
    title_ = REENROLL_TITLE if revoked else ENROLL_TITLE
    return {"title": title_, "text": text, "button": title_, "status": status, "tone": tone_}


def ok_bar(snap: dict) -> str | None:
    """Πράσινη μπάρα μετά από επιτυχημένη επανεγγραφή (μέχρι την επόμενη αλλαγή)."""
    reenroll = snap.get("reenroll") or {}
    if snap["state"] == CONNECTED and reenroll.get("state") == "done":
        return REENROLLED if reenroll.get("revoked") else ENROLLED
    return None


# --- 5C3: όνομα κλώνου (mockup 5C3 c3-clone-name, απόφαση χρήστη 28/11/2026) ------------------
#: Αν κανείς δεν πατήσει «Αποστολή», το αίτημα φεύγει μόνο του με τις προτεινόμενες τιμές.
CLONE_NAME_SECONDS = 300
NAME_SEND = "Αποστολή"


def naming_countdown(deadline: float, *, now: float | None = None) -> str:
    """«Αποστέλλεται αυτόματα σε <b>4:32</b> με αυτά τα στοιχεία» (rich text)."""
    left = max(0, int(round(deadline - (time.time() if now is None else now))))
    return (f"Αποστέλλεται αυτόματα σε <b>{left // 60}:{left % 60:02d}</b> "
            "με αυτά τα στοιχεία")


def _html(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def window_bars(snap: dict) -> tuple[str | None, str | None]:
    """(κόκκινη, μπλε) μπάρα του παραθύρου (rich text)."""
    state = snap["state"]
    if state == REVOKED:
        return "Ο υπολογιστής ανακλήθηκε από τον Manager και δεν λαμβάνει ανακοινώσεις.", None
    if state == UNAPPROVED:
        return "Ο υπολογιστής δεν είναι εγγεγραμμένος στον Manager.", None
    if state == INCOMPATIBLE:
        return ("Η έκδοση δεν είναι συμβατή με τον Manager· αναμονή ενημέρωσης από τον "
                "Manager."), None
    if state == ERROR:
        return "Δεν έγινε σύνδεση: " + _html(snap.get("detail") or "άγνωστο σφάλμα"), None
    change = snap.get("change") or {}
    target = f"<b>{_html(room_title(change.get('room', ''), change.get('name', '')))}</b>"
    if change.get("state") == "denied":
        return (f"Η αλλαγή σε {target} απορρίφθηκε από τον Manager. "
                "Τα στοιχεία έμειναν ως είχαν."), None
    if change.get("state") == "failed":
        return (f"Η αλλαγή σε {target} δεν στάλθηκε: "
                + _html(change.get("detail") or "άγνωστο σφάλμα")), None
    info = None
    if state == NAMING:
        source = room_title((snap.get("naming") or {}).get("origin_room") or "",
                            (snap.get("naming") or {}).get("origin_name") or "")
        info = ((f"Αυτός ο υπολογιστής είναι αντίγραφο του <b>{_html(source)}</b> "
                 if source else "Αυτός ο υπολογιστής είναι αντίγραφο άλλου ")
                + "και χρειάζεται δικό του όνομα. Ο Manager τον εγκρίνει αυτόματα.")
    elif state == FULL:
        info = ("Ο Manager έχει συμπληρώσει το όριο υπολογιστών· νέα προσπάθεια "
                "κάθε 30 δευτερόλεπτα.")
    elif change.get("state") == "pending":
        info = f"Αίτημα αλλαγής σε {target}: αναμονή έγκρισης από τον Manager"
    elif change.get("state") == "queued":
        info = f"Αίτημα αλλαγής σε {target}: θα σταλεί στον Manager στην επόμενη σύνδεση"
    return None, info


def tone_name(snap: dict) -> str:
    """tone της κατάστασης (όχι της κουκκίδας tray): ok/wait/bad."""
    return TONES[snap["state"]]


# --- Ιστορικό ανακοινώσεων -------------------------------------------------------------
HISTORY_FILE = "history.jsonl"
HISTORY_DAYS = 30
HISTORY_VERSION = 1
KIND_LIVE = "live"
#: Επιβεβαίωση ακρόασης (client.confirm): στιγμιαίο γεγονός με ``answer`` yes/other/expired.
KIND_CONFIRM = "confirm"
#: Γνωστά είδη· άγνωστο είδος (νεότερης έκδοσης) δείχνεται γενικά με τον τίτλο του.
KINDS = {KIND_LIVE: "Ζωντανή ανακοίνωση", KIND_CONFIRM: "Επιβεβαίωση ακρόασης"}
#: «Επιβεβαίωση ακρόασης · Ναι» (mockup v7)· ``other`` = απάντησε άλλος υπολογιστής της αίθουσας.
CONFIRM_ANSWERS = {"yes": "Ναι", "other": "Ναι (άλλος υπολογιστής)",
                   "expired": "χωρίς απάντηση"}
GENERIC_KIND = "Ανακοίνωση"


class History:
    """Μία γραμμή JSON ανά γεγονός: ``{"v":1,"kind":"live","start":..,"end":..}``.

    Επεκτάσιμο (απόφαση χρήστη 28/11/2026): προαιρετικά ``title``, ``text``, ``source``
    και άγνωστα πεδία διατηρούνται στον καθαρισμό· άγνωστο ``kind`` δείχνεται γενικά.
    Μόνο τοπικά· δεν στέλνεται στον Manager.
    """

    def __init__(self, path: Path, *, clock: Callable[[], float] = time.time,
                 days: int = HISTORY_DAYS):
        self.path = Path(path)
        self.clock = clock
        self.days = days
        self._lock = threading.Lock()
        self.events: list[dict] = []
        self.current: dict | None = None

    def load(self, *, prune: bool = True) -> "History":
        """Διαβάζει το αρχείο· με ``prune`` σβήνει όσα είναι παλαιότερα των 30 ημερών."""
        events, dropped = [], 0
        cutoff = self.clock() - self.days * 86400
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except (FileNotFoundError, OSError, UnicodeError):
            lines = []
        for line in lines:
            try:
                event = json.loads(line)
            except ValueError:
                dropped += 1
                continue
            if not isinstance(event, dict) or not isinstance(event.get("start"), (int, float)):
                dropped += 1
                continue
            if event["start"] < cutoff:
                dropped += 1
                continue
            events.append(event)
        with self._lock:
            self.events = sorted(events, key=lambda item: item["start"])
        if prune and dropped:
            self._rewrite()
        return self

    def _rewrite(self) -> None:
        with self._lock:
            text = "".join(json.dumps(event, ensure_ascii=False) + "\n" for event in self.events)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_name(self.path.name + ".tmp")
            temp.write_text(text, encoding="utf-8")
            os.replace(temp, self.path)
        except OSError:
            pass

    def begin(self, kind: str = KIND_LIVE, *, text: str = "") -> None:
        """``text``: Α4, το κείμενο της ανακοίνωσης (δείχνεται στη θέση του τίτλου)."""
        with self._lock:
            if self.current is None:
                self.current = {"v": HISTORY_VERSION, "kind": kind, "start": self.clock()}
                if text:
                    self.current["text"] = text

    def add(self, kind: str, **fields) -> dict:
        """Στιγμιαίο γεγονός (``end`` = ``start``), π.χ. επιβεβαίωση ακρόασης."""
        now = self.clock()
        event = {"v": HISTORY_VERSION, "kind": kind, "start": now, "end": now,
                 **{key: value for key, value in fields.items() if value not in (None, "")}}
        with self._lock:
            self.events.append(event)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as stream:
                stream.write(json.dumps(event, ensure_ascii=False) + "\n")
        except OSError:
            pass
        return dict(event)

    def end(self) -> dict | None:
        with self._lock:
            event, self.current = self.current, None
            if event is None:
                return None
            event["end"] = max(event["start"], self.clock())
            self.events.append(event)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as stream:
                stream.write(json.dumps(event, ensure_ascii=False) + "\n")
        except OSError:
            pass
        return event

    def all(self) -> list[dict]:
        with self._lock:
            events = [dict(event) for event in self.events]
            if self.current is not None:
                events.append(dict(self.current))
        return events


def kind_label(event: dict) -> str:
    if event.get("kind") in KINDS:
        return KINDS[event["kind"]]
    return str(event.get("title") or GENERIC_KIND)


def duration_text(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    if seconds >= 3600:
        return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"
    return f"{seconds // 60}:{seconds % 60:02d}"


def _day_index(when: float) -> int:
    moment = time.localtime(when)
    return int(time.mktime((moment.tm_year, moment.tm_mon, moment.tm_mday, 12, 0, 0, 0, 0,
                            -1)) // 86400)


def day_heading(when: float, *, now: float | None = None) -> str:
    now = time.time() if now is None else now
    moment = time.localtime(when)
    date = f"{WEEKDAYS[moment.tm_wday]} {moment.tm_mday}/{moment.tm_mon}"
    diff = _day_index(now) - _day_index(when)
    if diff == 0:
        return f"Σήμερα, {date}"
    if diff == 1:
        return f"Χθες, {date}"
    return date


def history_groups(events: list[dict], *, now: float | None = None) -> list[dict]:
    """Ανά ημέρα, νεότερα πρώτα: [{"day": "Σήμερα, …", "rows": [{time, kind, duration,
    live, title, text}]}]. Η τρέχουσα (χωρίς ``end``) έχει ``live`` True."""
    now = time.time() if now is None else now
    groups: list[dict] = []
    for event in sorted(events, key=lambda item: item["start"], reverse=True):
        heading = day_heading(event["start"], now=now)
        if not groups or groups[-1]["day"] != heading:
            groups.append({"day": heading, "rows": []})
        live = not isinstance(event.get("end"), (int, float))
        if event.get("kind") == KIND_CONFIRM:
            answer = str(event.get("answer") or "expired")
            groups[-1]["rows"].append({
                "time": time.strftime("%H:%M", time.localtime(event["start"])),
                "kind": f"{KINDS[KIND_CONFIRM]} · {CONFIRM_ANSWERS.get(answer, answer)}",
                "known": True, "duration": "", "live": False, "text": "",
                "confirm": answer})
            continue
        groups[-1]["rows"].append({
            "time": time.strftime("%H:%M", time.localtime(event["start"])),
            "kind": kind_label(event),
            "known": event.get("kind") in KINDS,
            "duration": "" if live else duration_text(event["end"] - event["start"]),
            "live": live,
            "text": str(event.get("text") or ""),
        })
    return groups


EMPTY_HISTORY = "Καμία ανακοίνωση τις τελευταίες 30 ημέρες"


def tray_supported(environ=None, platform: str | None = None) -> bool:
    """Υπάρχει γραφικό περιβάλλον; (αλλιώς ο Client τρέχει στην κονσόλα όπως πριν)."""
    import sys
    environ = os.environ if environ is None else environ
    platform = sys.platform if platform is None else platform
    if environ.get(NO_TRAY_ENV) == "1":
        return False
    if platform.startswith("win"):
        return True
    return any(environ.get(name) for name in ("DISPLAY", "WAYLAND_DISPLAY", "QT_QPA_PLATFORM"))
