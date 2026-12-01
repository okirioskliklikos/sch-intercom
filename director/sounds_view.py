"""Λογική (χωρίς Qt) για Ρυθμίσεις → «Ήχοι» (Ζωντανή ανακοίνωση Α1, εγκεκριμένο mockup
zontani-anakoinosi/s-default, s-custom, s-error).

Μία κάρτα «Ήχοι ανακοινώσεων» με τρεις γραμμές (έναρξη, λήξη, συναγερμός): αρχείο, διάρκεια,
σε πόσες ενεργές αίθουσες έχει φτάσει, και «Ακρόαση» / «Αλλαγή…» / «Προεπιλογή».
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from director.sounds import SoundDistributor, SoundError, SoundInfo, SoundStore
from shared.chime import ChimeError, ChimePlayer
from shared.default_sounds import duration_text

TITLE = "Ήχοι ανακοινώσεων"
TEXT_PLAY = "Ακρόαση"
TEXT_STOP = "Διακοπή"
TEXT_CHANGE = "Αλλαγή…"
TEXT_DEFAULT = "Προεπιλογή"
TEXT_DEFAULT_PREFIX = "Προκαθορισμένος · "
TEXT_KEPT = "Κρατήθηκε ο προηγούμενος."
TEXT_ALL_ROOMS = "σε όλες τις ενεργές αίθουσες"
TEXT_NO_ROOMS = "καμία ενεργή αίθουσα"
TEXT_NOT_SERVING = "Τους στέλνει μόνο ο Κύριος όταν εξυπηρετεί"
TEXT_MISSING_ROOMS = "Δεν τους έχουν λάβει ακόμη: "
TEXT_CHOOSE = "Επιλογή ήχου MP3"
#: Α2: η έναρξη/λήξη ακούγεται και στον Director (από προεπιλογή ναι).
TEXT_LOCAL = "Να ακούγονται και σε αυτόν τον υπολογιστή"
FILTER = "Ήχος MP3 (*.mp3)"
ICONS = {"start": "bell", "end": "bell", "alarm": "alert"}


@dataclass(frozen=True)
class SoundRow:
    role: str
    title: str
    file_text: str          # «Προκαθορισμένος · Ντιν-ντον» ή το όνομα του αρχείου
    default: bool
    duration: str           # «0:03»
    dist_text: str
    dist_tone: str          # muted | warn
    dist_tooltip: str = ""
    error: str | None = None
    path: Path | None = None


class SoundsModel:
    """Για το SoundsPanel. ``online``: (UUID, αίθουσα) των συνδεδεμένων Clients."""

    def __init__(self, store: SoundStore, distributor: SoundDistributor | None = None, *,
                 online: Callable[[], list[tuple[str, str]]] = lambda: [],
                 local: "LocalOption | None" = None):
        self.store = store
        self.local = local
        self.distributor = distributor
        self.online = online
        #: Τελευταίο σφάλμα «Αλλαγή…» ανά ρόλο (κόκκινη γραμμή μέχρι την επόμενη ενέργεια).
        self.errors: dict[str, str] = {}

    def rows(self) -> list[SoundRow]:
        coverage = None
        if self.distributor is not None and self.distributor.attached:
            coverage = self.distributor.coverage(self.online())
        rows = []
        for item in self.store.all():
            text, tone, tip = TEXT_NOT_SERVING, "muted", ""
            if coverage is not None:
                cover = coverage[item.role]
                if cover.total == 0:
                    text = TEXT_NO_ROOMS
                elif cover.ok == cover.total:
                    text = TEXT_ALL_ROOMS
                else:
                    text, tone = f"σε {cover.ok}/{cover.total} ενεργές αίθουσες", "warn"
                    tip = TEXT_MISSING_ROOMS + ", ".join(cover.missing)
            rows.append(SoundRow(
                item.role, item.title,
                TEXT_DEFAULT_PREFIX + item.name if item.default else item.name,
                item.default, duration_text(item.duration), text, tone, tip,
                self.errors.get(item.role) or item.error, item.path))
        return rows

    def change(self, role: str, path: Path) -> SoundInfo | None:
        """None αν απορρίφθηκε (το σφάλμα μένει στο ``errors``)."""
        try:
            info = self.store.set_custom(role, path)
        except SoundError as exc:
            self.errors[role] = f"{exc} {TEXT_KEPT}"
            return None
        except OSError as exc:
            self.errors[role] = f"«{Path(path).name}»: {exc.strerror or exc}. {TEXT_KEPT}"
            return None
        self.errors.pop(role, None)
        return info

    def reset(self, role: str) -> SoundInfo:
        self.errors.pop(role, None)
        return self.store.set_default(role)


class LocalOption:
    """Α2: «Να ακούγονται και σε αυτόν τον υπολογιστή» (``sounds_local`` στο director-gui.json)."""

    def __init__(self, value: bool = True, save: Callable[[bool], None] = lambda value: None):
        self.value = bool(value)
        self._save = save

    def set(self, value: bool) -> None:
        self.value = bool(value)
        try:
            self._save(self.value)
        except OSError:
            pass            # η επιλογή ισχύει μέχρι το κλείσιμο ακόμη κι αν δεν αποθηκεύτηκε


class LocalPlayer(ChimePlayer):
    """«Ακρόαση» στον Director (shared.chime)· τα σφάλματα ως ``SoundError`` για την καρτέλα."""

    def play(self, path: Path) -> float:
        try:
            return super().play(path)
        except ChimeError as exc:
            raise SoundError(str(exc)) from exc
