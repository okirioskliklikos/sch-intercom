"""Κανονικό κλείσιμο του Client όταν το ζητά ο supervisor (VM Windows 10, 29/11/2026).

Ο supervisor σταματούσε τον Client με ``terminate()`` (TerminateProcess στα Windows): ο
Client δεν προλάβαινε να αφαιρέσει το εικονίδιο του tray και τα Windows άφηναν
«φαντάσματα» μέχρι να περάσει το ποντίκι από πάνω. Τώρα ο supervisor γράφει πρώτα ένα
αίτημα με το PID του Client· ο Client το βλέπει, κλείνει κανονικά (σύνδεση, ήχος, tray)
και μόνο αν δεν κλείσει σε λίγα δευτερόλεπτα σταματά απότομα όπως πριν.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import threading
from typing import Callable

#: Μεταβλητή περιβάλλοντος με τη διαδρομή του αιτήματος (την ορίζει ο supervisor).
STOP_ENV = "SCH_INTERCOM_STOP_FILE"
STOP_FILE = "client-stop.json"
POLL_SECONDS = 0.25


def request(path: Path, pid: int) -> bool:
    """Ζητά από τον Client με ``pid`` να κλείσει· False αν δεν γράφτηκε."""
    path = Path(path)
    temp = path.with_name(path.name + ".tmp")
    try:
        temp.write_text(json.dumps({"pid": int(pid)}), encoding="utf-8")
        os.replace(temp, path)
        return True
    except OSError:
        try:
            temp.unlink()
        except OSError:
            pass
        return False


def clear(path: Path) -> None:
    try:
        Path(path).unlink()
    except OSError:
        pass


def requested(path: Path | None, pid: int | None = None) -> bool:
    """Υπάρχει αίτημα κλεισίματος για αυτή τη διεργασία;"""
    if path is None:
        return False
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8")).get("pid")
    except (OSError, ValueError, AttributeError):
        return False
    return value == (os.getpid() if pid is None else pid)


def watch(stop_client: Callable[[], None], done: threading.Event, *,
          path: Path | None = None, poll: float = POLL_SECONDS) -> threading.Thread | None:
    """Thread που καλεί ``stop_client`` μόλις έρθει αίτημα· None χωρίς supervisor."""
    if path is None:
        value = os.environ.get(STOP_ENV)
        path = Path(value) if value else None
    if path is None:
        return None

    def run():
        while not done.wait(poll):
            if requested(path):
                print("[Client] Κλείσιμο κατά αίτημα του supervisor.", flush=True)
                stop_client()
                return

    thread = threading.Thread(target=run, name="client-stop-request", daemon=True)
    thread.start()
    return thread
