"""Client: μικρότερα αντίγραφα κινούμενων εικόνων σεναρίων (docs/scenarios.md §3.5).

Μετά από κάθε ενημέρωση σεναρίων (και στην εκκίνηση) ο ``Deriver`` υπολογίζει για κάθε
GIF/WebM τη **μεγαλύτερη** εμφάνισή του σε όλα τα σενάρια της αίθουσας, σε πραγματικά pixel
του παραθύρου σεναρίου αυτού του υπολογιστή (``set_stage``), και φτιάχνει στο παρασκήνιο
ένα αντίγραφο με ``shared.anim_derive``, όταν κερδίζει ≥ 25 % σε pixel. Απόφαση 15/12/2026:
πάντα (όχι μόνο σε αδύναμα PC), ένα αντίγραφο ανά αρχείο, σβήνεται μαζί με το source.

- Αρχεία: ``<σενάρια>/derived/<sha>-<π>x<υ>.<ext>``· ``.skip`` όταν δεν αξίζει (βγήκε
  μεγαλύτερο σε bytes ή απέτυχε), ώστε να μην ξαναδοκιμάζεται.
- Σταματά αμέσως όσο παίζει ανακοίνωση ή σενάριο (``busy``) και ξαναρχίζει μετά.
- Μέχρι να είναι έτοιμο, ή αν αποτύχει, η αναπαραγωγή χρησιμοποιεί το source
  (``ScenarioCache.file_for``).
"""
from __future__ import annotations

from pathlib import Path
import threading
from typing import Callable

DERIVED_DIR = "derived"
SKIP = "skip"
QUIET_POLL = 0.5


def derived_name(sha: str, size: tuple[int, int], ext: str) -> str:
    return f"{sha}-{size[0]}x{size[1]}.{ext}"


def plan(catalog: dict, stage: tuple[int, int],
         natural: Callable[[str], tuple[int, int] | None]) -> dict[str, tuple[int, int]]:
    """``{sha: μέγεθος αντιγράφου}`` για τα αρχεία που αξίζει να μικρύνουν σε σκηνή
    ``stage`` (pixel). Μεγαλύτερη εμφάνιση = μεγαλύτερο ορθογώνιο σε όλα τα βήματα.
    ``natural(sha)``: διαστάσεις του source (ο κατάλογος του Manager δεν τις έχει)."""
    from PySide6.QtCore import QSize
    from shared.anim_derive import target_size
    from shared.ui.scenario_stage import area_rect, fit_box
    files = catalog.get("files", {})
    largest: dict[str, tuple[int, int]] = {}
    sizes: dict[str, tuple[int, int] | None] = {}
    for scenario in catalog.get("scenarios", []):
        for step in scenario.get("steps", []):
            sha = step.get("file")
            entry = files.get(sha) if isinstance(sha, str) else None
            if step.get("type") != "anim" or entry is None or entry.get("kind") != "anim":
                continue
            if not step.get("area"):
                continue
            if sha not in sizes:
                sizes[sha] = natural(sha)
            if sizes[sha] is None:
                continue
            rect = fit_box(area_rect(stage[0], stage[1], step["area"]), step, QSize(*sizes[sha]))
            box = (int(rect.width() + 0.999), int(rect.height() + 0.999))
            old = largest.get(sha)
            if old is None or box[0] * box[1] > old[0] * old[1]:
                largest[sha] = box
    result = {}
    for sha, box in largest.items():
        size = target_size(sizes[sha], box)
        if size is not None:
            result[sha] = size
    return result


class Deriver:
    """Ένα νήμα παρασκηνίου· ``trigger()`` μετά από κάθε αλλαγή σεναρίων."""

    def __init__(self, cache, *, busy: Callable[[], bool] = lambda: False,
                 log: Callable[[str], None] = lambda s: print(s, flush=True)):
        self.cache = cache
        self.busy = busy
        self.log = log
        self.stage: tuple[int, int] | None = None
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.idle = threading.Event()           # για tests: τίποτα σε εκκρεμότητα
        self.made: list[Path] = []
        self._natural: dict[str, tuple[int, int] | None] = {}
        self.cancelled = 0

    # -- έλεγχος ----------------------------------------------------------------------------
    def set_stage(self, width: int, height: int) -> None:
        """Μέγεθος σκηνής του παραθύρου σεναρίου σε πραγματικά pixel (από το GUI thread)."""
        self.stage = (int(width), int(height))
        self.trigger()

    def trigger(self) -> None:
        self.idle.clear()
        self._wake.set()

    def start(self) -> "Deriver":
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, daemon=True,
                                            name="client-anim-derive")
            self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=5)

    # -- νήμα -------------------------------------------------------------------------------
    def _loop(self) -> None:
        while not self._stop.is_set():
            self._wake.wait()
            self._wake.clear()
            if self._stop.is_set():
                return
            try:
                again = self.run_once()
            except Exception as exc:  # noqa: BLE001 — ποτέ σιωπηλός θάνατος του νήματος
                self.log(f"[Σενάρια] Σφάλμα στα μικρότερα αντίγραφα: {exc}")
                again = False
            if again:
                self._wake.set()
            elif not self._wake.is_set():
                self.idle.set()

    def _wait_quiet(self) -> bool:
        while not self._stop.is_set():
            try:
                if not self.busy():
                    return True
            except Exception:  # noqa: BLE001
                return True
            self._stop.wait(QUIET_POLL)
        return False

    def _cancel(self) -> bool:
        if self._stop.is_set() or self._wake.is_set():
            return True
        try:
            return bool(self.busy())
        except Exception:  # noqa: BLE001
            return False

    def natural(self, sha: str, catalog: dict) -> tuple[int, int] | None:
        """Διαστάσεις του source (μόνο πρώτο καρέ), μία φορά ανά αρχείο."""
        if sha not in self._natural:
            from shared.anim_decode import AnimError, probe
            path = self.cache.path(sha, catalog["files"][sha]["ext"])
            if not path.is_file():
                return None
            try:
                info = probe(path)
                self._natural[sha] = (info.width, info.height)
            except AnimError:
                self._natural[sha] = None
        return self._natural[sha]

    def run_once(self) -> bool:
        """Ένα πέρασμα· ``True`` = διακόπηκε και πρέπει να ξανατρέξει."""
        from shared.anim_decode import AnimError
        from shared.anim_derive import DeriveCancelled, derive
        if self.stage is None:
            return False
        catalog = self.cache.catalog()
        wanted = plan(catalog, self.stage, lambda sha: self.natural(sha, catalog))
        folder = self.cache.derived_dir
        keep = set()
        for sha, size in wanted.items():
            ext = catalog["files"][sha]["ext"]
            keep.add(derived_name(sha, size, ext))
            keep.add(derived_name(sha, size, SKIP))
        self.cache.prune_derived(keep)
        for sha, size in sorted(wanted.items()):
            ext = catalog["files"][sha]["ext"]
            target = folder / derived_name(sha, size, ext)
            skip = folder / derived_name(sha, size, SKIP)
            if target.is_file() or skip.is_file():
                continue
            source = self.cache.path(sha, ext)
            if not source.is_file():
                continue
            if not self._wait_quiet():
                return False
            folder.mkdir(parents=True, exist_ok=True)
            name = catalog["files"][sha].get("name", sha[:12])
            try:
                result = derive(source, target, size, cancel=self._cancel)
            except DeriveCancelled:
                self.cancelled += 1
                self.log(f"[Σενάρια] Το μικρότερο αντίγραφο του «{name}» διακόπηκε· "
                         "συνεχίζει όταν ησυχάσει ο υπολογιστής.")
                return not self._stop.is_set()
            except (AnimError, OSError) as exc:
                self.log(f"[Σενάρια] Δεν φτιάχτηκε μικρότερο αντίγραφο του «{name}»: {exc}· "
                         "παίζει το αρχικό.")
                skip.write_text(str(exc)[:500], encoding="utf-8")
                continue
            if result is None:
                skip.write_text("μεγαλύτερο σε bytes", encoding="utf-8")
                self.log(f"[Σενάρια] «{name}»: το μικρότερο αντίγραφο δεν βγήκε μικρότερο σε "
                         "bytes· παίζει το αρχικό.")
                continue
            self.made.append(result.path)
            self.log(f"[Σενάρια] «{name}»: αντίγραφο {result.width}×{result.height}, "
                     f"{result.size} bytes (αρχικό {source.stat().st_size}).")
        return False


__all__ = ["DERIVED_DIR", "Deriver", "derived_name", "plan"]
