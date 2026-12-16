"""Σενάρια στον Manager: αποθήκευση, αρχεία, κατάλογοι για τους Clients, εξαγωγή/εισαγωγή.

Φάκελος ``<δεδομένα Manager>/scenarios/``:
    scenarios.json      σενάρια, κοινή λίστα εξαιρέσεων, αρχεία (sha256 → όνομα, είδος, …)
    files/<sha256>.<ext> τα αρχεία των σεναρίων (κρυφός «φάκελος αρχείων σεναρίων»)

Αρχείο που δεν χρησιμοποιεί κανένα σενάριο σβήνεται αυτόματα στην επόμενη αποθήκευση.

Εφέ φάσματος (PR 124): τα βίντεο που φτιάχνει ο Manager (director.spectrum_video) είναι
αρχεία ``anim`` με ``"gen": <κλειδί>``· κάθε βήμα «spectrum» παίρνει αυτόματα το ``file`` του
κλειδιού του (``sc.spectrum_key``) μόλις υπάρξει. ``on_spectra`` καλείται όταν λείπουν.

Γραμμή εντολών: ``python -m director.scenarios list | show <όνομα> | put <σενάριο.json> |
delete <όνομα> | export <όνομα> <αρχείο.sics> | import <αρχείο.sics>``.
Στο ``put`` τα βήματα με αρχείο μπορούν να έχουν ``"path"`` (τοπικό αρχείο) αντί για ``"file"``.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import threading
import zipfile

from shared import media
from shared import scenario as sc
from shared.scenario import ScenarioError

FOLDER = "scenarios"
CONFIG_FILE = "scenarios.json"
FILES_DIR = "files"
EXPORT_EXTENSION = ".sics"
EXPORT_FORMAT = 1
MAX_IMPORT_BYTES = 512 * 1024 * 1024
CATALOG_VERSION = 1
DRAFTS = 6                    # βίντεο εφέ φάσματος μη αποθηκευμένων βημάτων που κρατιούνται
_GEN = re.compile(r"^s\d{1,3}-[a-z0-9-]{1,40}$")


def scenarios_dir(base: Path) -> Path:
    return Path(base) / FOLDER


def empty_doc() -> dict:
    return {"version": 1, "scenarios": [], "exceptions": [], "files": {}}


def _atomic_json(path: Path, data: dict) -> None:
    from director.updates import _atomic_json as write
    write(path, data)


def sort_key(scenario: dict):
    return (0 if scenario["mode"] == "manual" else 1, scenario["name"].casefold())


def check_file_entry(sha: str, entry) -> dict:
    if not sc.is_hash(sha) or not isinstance(entry, dict):
        raise ScenarioError("Μη έγκυρο αρχείο σεναρίου.")
    kind, ext = entry.get("kind"), entry.get("ext")
    if kind not in media.KINDS or not isinstance(ext, str) or kind not in (
            media.EXTENSIONS.get(ext, ())):
        raise ScenarioError("Μη έγκυρο αρχείο σεναρίου.")
    if type(entry.get("size")) is not int or entry["size"] <= 0:
        raise ScenarioError("Μη έγκυρο αρχείο σεναρίου.")
    name = entry.get("name")
    if not isinstance(name, str) or not name or len(name) > 200:
        raise ScenarioError("Μη έγκυρο όνομα αρχείου σεναρίου.")
    out = {"name": name, "kind": kind, "ext": ext, "size": entry["size"]}
    gen = entry.get("gen")
    if gen is not None:
        if kind != "anim" or not isinstance(gen, str) or not _GEN.fullmatch(gen):
            raise ScenarioError("Μη έγκυρο αρχείο σεναρίου.")
        out["gen"] = gen
    for key in ("seconds",):
        if isinstance(entry.get(key), (int, float)) and not isinstance(entry.get(key), bool):
            out[key] = float(entry[key])
    for key in ("width", "height", "frames"):
        if type(entry.get(key)) is int and entry[key] > 0:
            out[key] = entry[key]
    if kind == "audio" and "seconds" not in out:
        raise ScenarioError("Μη έγκυρο αρχείο ήχου σεναρίου.")
    return out


def check_doc(doc) -> dict:
    """Ελεγμένο scenarios.json (σφάλμα → ScenarioError)."""
    if not isinstance(doc, dict):
        raise ScenarioError("Μη έγκυρο scenarios.json.")
    files = doc.get("files", {})
    if not isinstance(files, dict):
        raise ScenarioError("Μη έγκυρο scenarios.json.")
    files = {sha: check_file_entry(sha, entry) for sha, entry in files.items()}
    exceptions = [sc.check_exception(e) for e in doc.get("exceptions", [])]
    ids = {e["id"] for e in exceptions}
    scenarios = [sc.check_scenario(s, files, ids) for s in doc.get("scenarios", [])]
    names = [s["name"].casefold() for s in scenarios]
    if len(names) != len(set(names)):
        raise ScenarioError("Δύο σενάρια με το ίδιο όνομα.")
    if len({s["id"] for s in scenarios}) != len(scenarios):
        raise ScenarioError("Δύο σενάρια με το ίδιο id.")
    return {"version": 1, "scenarios": scenarios, "exceptions": exceptions, "files": files}


def used_files(doc: dict) -> set[str]:
    return {step["file"] for s in doc["scenarios"] for step in s["steps"] if "file" in step}


def spectrum_files(files: dict) -> dict[str, str]:
    """κλειδί εφέ φάσματος → sha256 του βίντεό του (όσα υπάρχουν)."""
    return {entry["gen"]: sha for sha, entry in sorted(files.items()) if entry.get("gen")}


def attach_spectra(scenario: dict, files: dict) -> bool:
    """Βάζει σε κάθε βήμα «spectrum» το βίντεο του κλειδιού του (ή το αφαιρεί αν δεν υπάρχει
    ακόμη/άλλαξαν οι ρυθμίσεις). Επιστρέφει αν άλλαξε κάτι. Άκυρες ρυθμίσεις μένουν για τον
    έλεγχο του σεναρίου (μήνυμα στον χρήστη)."""
    ready = spectrum_files(files)
    changed = False
    for step in scenario.get("steps", []):
        if not isinstance(step, dict) or step.get("type") != "spectrum":
            continue
        try:
            sha = ready.get(sc.spectrum_key(step))
        except ScenarioError:
            continue
        if step.get("file") != sha:
            changed = True
            if sha is None:
                step.pop("file", None)
            else:
                step["file"] = sha
    return changed


class ScenarioStore:
    """Ασφαλές για νήματα· ξαναδιαβάζει το scenarios.json όταν αλλάξει στον δίσκο (π.χ. από τη
    γραμμή εντολών όσο τρέχει ο Manager).

    ``sounds``: director.sounds.SoundStore (ήχοι έναρξης/λήξης/συναγερμού) ή None.
    """

    def __init__(self, folder: Path, sounds=None):
        self.folder = Path(folder)
        self.sounds = sounds
        self._lock = threading.RLock()
        self._doc = empty_doc()
        self._stamp = None
        self._pending: set[str] = set()
        self.error: str | None = None
        #: Καλείται (χωρίς ορίσματα) μετά από αποθήκευση όταν λείπουν βίντεο εφέ φάσματος.
        self.on_spectra = None
        #: Εφέ φάσματος του επεξεργαστή που δεν έχουν αποθηκευτεί ακόμη (για την Προεπισκόπηση):
        #: κλειδιά που ζητήθηκαν και τα βίντεο που φτιάχτηκαν γι' αυτά (κρατιούνται ως DRAFTS).
        self._wanted: set[str] = set()
        self._drafts: list[str] = []

    # -- αρχεία στον δίσκο ------------------------------------------------------------------
    @property
    def config_file(self) -> Path:
        return self.folder / CONFIG_FILE

    @property
    def files_dir(self) -> Path:
        return self.folder / FILES_DIR

    def _file_stamp(self):
        try:
            info = self.config_file.stat()
        except FileNotFoundError:
            return None
        return (info.st_mtime_ns, info.st_size)

    def doc(self) -> dict:
        """Αντίγραφο του τρέχοντος scenarios.json."""
        with self._lock:
            stamp = self._file_stamp()
            if stamp != self._stamp:
                doc, self.error = empty_doc(), None
                if stamp is not None:
                    try:
                        doc = check_doc(json.loads(self.config_file.read_text(encoding="utf-8")))
                    except (OSError, ValueError) as exc:
                        self.error = f"Δεν διαβάζεται το {CONFIG_FILE}: {exc}"
                        doc, stamp = self._doc, None
                self._doc, self._stamp = doc, stamp
            return copy.deepcopy(self._doc)

    def _save(self, doc: dict) -> None:
        for scenario in doc.get("scenarios", []):
            attach_spectra(scenario, doc.get("files", {}))
        doc = check_doc(doc)
        keep = used_files(doc)
        doc["files"] = {sha: entry for sha, entry in doc["files"].items() if sha in keep
                        or sha in self._pending or sha in self._drafts}
        _atomic_json(self.config_file, doc)
        self._doc, self._stamp = doc, self._file_stamp()
        self.remove_unused()
        if self.on_spectra is not None and self._missing_spectra(doc):
            self.on_spectra()

    def file_path(self, sha: str) -> Path | None:
        entry = self.doc()["files"].get(sha)
        if entry is None:
            return None
        path = self.files_dir / f"{sha}.{entry['ext']}"
        return path if path.is_file() else None

    def remove_unused(self) -> None:
        """Σβήνει αρχεία του φακέλου που δεν αναφέρει το scenarios.json."""
        with self._lock:
            keep = {f"{sha}.{entry['ext']}" for sha, entry in self._doc["files"].items()}
            if not self.files_dir.is_dir():
                return
            for path in self.files_dir.iterdir():
                if path.name not in keep:
                    try:
                        path.unlink()
                    except OSError:
                        pass        # Windows: διαβάζεται αυτή τη στιγμή· την επόμενη φορά

    # -- προσθήκη αρχείου -----------------------------------------------------------------
    def add_file(self, path: Path, kind: str, name: str | None = None) -> tuple[str, dict, str]:
        """Ελέγχει και αντιγράφει αρχείο στον φάκελο αρχείων. Επιστρέφει (sha256, εγγραφή,
        σημείωση για τον χρήστη). Το είδος της εγγραφής μπορεί να διαφέρει (ένα καρέ → εικόνα).

        Το αρχείο κρατιέται ως «εκκρεμές» ώσπου να το χρησιμοποιήσει μια αποθήκευση σεναρίου
        (ή να κλείσει ο Manager), ώστε ο επεξεργαστής να μπορεί να το βάλει σε βήμα.
        """
        prepared = media.prepare(Path(path), kind)
        return self.add_prepared(prepared, name or Path(path).name)

    def add_prepared(self, prepared: media.Prepared, name: str, *,
                     gen: str | None = None) -> tuple[str, dict, str]:
        sha = prepared.sha256
        entry = prepared.entry(name[:200])
        if gen is not None:
            entry["gen"] = gen
        entry = check_file_entry(sha, entry)
        with self._lock:
            self.files_dir.mkdir(parents=True, exist_ok=True)
            target = self.files_dir / f"{sha}.{prepared.ext}"
            if not target.is_file() or target.stat().st_size != len(prepared.data):
                partial = target.with_name(target.name + f".{os.getpid()}.part")
                partial.write_bytes(prepared.data)
                os.replace(partial, target)
            doc = self.doc()
            existing = doc["files"].get(sha)
            if existing is None:
                doc["files"][sha] = entry
            else:
                if gen is not None and not existing.get("gen"):
                    existing["gen"] = gen
                entry = existing
            self._pending.add(sha)
            self._save(doc)
        return sha, entry, prepared.note

    def rename_file(self, sha: str, name: str) -> None:
        name = sc._text(name, 200, "Όνομα αρχείου")
        with self._lock:
            doc = self.doc()
            if sha in doc["files"]:
                doc["files"][sha]["name"] = name
                self._save(doc)

    # -- εφέ φάσματος -----------------------------------------------------------------------
    @staticmethod
    def _missing_spectra(doc: dict) -> set[str]:
        ready = spectrum_files(doc["files"])
        keys = set()
        for scenario in doc["scenarios"]:
            for step in scenario["steps"]:
                if step["type"] == "spectrum":
                    key = sc.spectrum_key(step)
                    if key not in ready:
                        keys.add(key)
        return keys

    def missing_spectra(self) -> set[str]:
        """Κλειδιά εφέ φάσματος χωρίς βίντεο ακόμη: των αποθηκευμένων σεναρίων και όσων ζήτησε
        ο επεξεργαστής για μη αποθηκευμένο βήμα (``request_spectrum``)."""
        doc = self.doc()
        with self._lock:
            ready = spectrum_files(doc["files"])
            self._wanted = {key for key in self._wanted if key not in ready}
            return self._missing_spectra(doc) | self._wanted

    def request_spectrum(self, step: dict) -> bool:
        """Ο επεξεργαστής δείχνει βήμα χωρίς βίντεο (ίσως μη αποθηκευμένο): να φτιαχτεί τώρα,
        ώστε να παίζει στην Προεπισκόπηση πριν από την αποθήκευση. True αν είναι ήδη έτοιμο."""
        try:
            key = sc.spectrum_key(step)
        except ScenarioError:
            return False
        if key in spectrum_files(self.doc()["files"]):
            return True
        with self._lock:
            new = key not in self._wanted
            self._wanted.add(key)
        if new and self.on_spectra is not None:
            self.on_spectra()
        return False

    def spectrum_ready(self, step: dict) -> bool:
        """Υπάρχει ήδη το βίντεο για αυτές τις ρυθμίσεις (και για μη αποθηκευμένο βήμα);"""
        try:
            return sc.spectrum_key(step) in spectrum_files(self.doc()["files"])
        except ScenarioError:
            return False

    def add_spectrum(self, key: str, path: Path) -> str:
        """Βίντεο που έφτιαξε το director.spectrum_video: μπαίνει στα αρχεία και σε όλα τα
        βήματα με αυτό το κλειδί. Επιστρέφει το sha256."""
        from director.spectrum_video import file_name
        prepared = media.prepare(Path(path), "anim")
        if prepared.kind != "anim":
            raise ScenarioError("Το εφέ φάσματος δεν βγήκε κινούμενο.")
        with self._lock:
            sha, _entry, _note = self.add_prepared(prepared, file_name(key), gen=key)
            doc = self.doc()
            self._pending.discard(sha)
            if key in self._wanted:
                # Για βήμα του επεξεργαστή: μένει (έως DRAFTS τα πιο πρόσφατα) ώσπου να το
                # χρησιμοποιήσει μια αποθήκευση ή να κλείσει ο Manager.
                self._wanted.discard(key)
                self._drafts = [d for d in self._drafts if d != sha][-(DRAFTS - 1):] + [sha]
            self._save(doc)              # το _save βάζει το αρχείο στα βήματα
        return sha

    # -- σενάρια ----------------------------------------------------------------------------
    def scenarios(self) -> list[dict]:
        return sorted(self.doc()["scenarios"], key=sort_key)

    def get(self, scenario_id: str) -> dict | None:
        for scenario in self.doc()["scenarios"]:
            if scenario["id"] == scenario_id:
                return scenario
        return None

    def find(self, name: str) -> dict | None:
        wanted = name.strip().casefold()
        for scenario in self.doc()["scenarios"]:
            if scenario["name"].casefold() == wanted or scenario["id"] == name:
                return scenario
        return None

    def save_scenario(self, scenario: dict) -> dict:
        with self._lock:
            doc = self.doc()
            scenario = copy.deepcopy(scenario)
            attach_spectra(scenario, doc["files"])
            checked = sc.check_scenario(scenario, doc["files"],
                                        {e["id"] for e in doc["exceptions"]})
            for other in doc["scenarios"]:
                if other["id"] != checked["id"] and \
                        other["name"].casefold() == checked["name"].casefold():
                    raise ScenarioError(f"Υπάρχει ήδη σενάριο με όνομα «{checked['name']}».")
            doc["scenarios"] = [s for s in doc["scenarios"] if s["id"] != checked["id"]]
            if checked.get("color"):
                # Ένα γρήγορο κουμπί ανά χρώμα: το χρώμα «μεταφέρεται» (απόφαση 19, 9/12/2026).
                for other in doc["scenarios"]:
                    if other.get("color") == checked["color"]:
                        other["color"] = None
            doc["scenarios"].append(checked)
            self._pending = set()
            self._save(doc)
        return checked

    def rename_room(self, old: str, new: str) -> int:
        """Μετονομασία (ή συγχώνευση) αίθουσας από τη σελίδα «Αίθουσες»: τα σενάρια που
        στοχεύουν στο ``old`` στοχεύουν πλέον στο ``new`` (χωρίς διπλοεγγραφή στη συγχώνευση).
        Αλλιώς το σενάριο χάνει σιωπηλά τους αποδέκτες του (εύρημα review 10/12/2026).
        Επιστρέφει πόσα σενάρια άλλαξαν."""
        if not old or not new or old == new:
            return 0
        with self._lock:
            doc = self.doc()
            changed = 0
            for scenario in doc["scenarios"]:
                rooms = scenario.get("rooms")
                if rooms is None or old not in rooms:
                    continue
                # Ίδια μορφή με το sc.check_scenario (ταξινομημένες, χωρίς διπλές).
                scenario["rooms"] = sorted({new if room == old else room for room in rooms})
                changed += 1
            if changed:
                # Τα ``_pending`` (αρχεία προσχεδίου στον επεξεργαστή) μένουν: αλλιώς η
                # αποθήκευση εδώ σβήνει από τον δίσκο εικόνα που μόλις προστέθηκε σε σενάριο
                # που δεν έχει αποθηκευτεί ακόμη (review 10/12/2026, PR 117).
                self._save(doc)
        return changed

    def delete(self, scenario_id: str) -> bool:
        with self._lock:
            doc = self.doc()
            before = len(doc["scenarios"])
            doc["scenarios"] = [s for s in doc["scenarios"] if s["id"] != scenario_id]
            if len(doc["scenarios"]) == before:
                return False
            self._save(doc)
        return True

    def unique_name(self, name: str, *, suffix: str = "") -> str:
        names = {s["name"].casefold() for s in self.doc()["scenarios"]}
        base = (name + suffix)[:sc.MAX_NAME]
        if base.casefold() not in names:
            return base
        number = 2
        while True:
            tail = f" ({number})"
            candidate = base[:sc.MAX_NAME - len(tail)] + tail
            if candidate.casefold() not in names:
                return candidate
            number += 1

    def duplicate(self, scenario_id: str) -> dict:
        original = self.get(scenario_id)
        if original is None:
            raise ScenarioError("Το σενάριο δεν βρέθηκε.")
        copy_ = copy.deepcopy(original)
        copy_["id"] = sc.new_id()
        copy_["name"] = self.unique_name(original["name"], suffix=" – αντίγραφο")
        copy_["color"] = None          # ένα γρήγορο κουμπί ανά σενάριο· το αντίγραφο χωρίς
        return self.save_scenario(copy_)

    def set_paused(self, scenario_id: str, paused: str | None) -> dict:
        scenario = self.get(scenario_id)
        if scenario is None or scenario["mode"] != "scheduled":
            raise ScenarioError("Μόνο τα προγραμματισμένα σενάρια έχουν παύση.")
        scenario["schedule"]["paused"] = paused
        return self.save_scenario(scenario)

    # -- κοινή λίστα εξαιρέσεων --------------------------------------------------------------
    def exceptions(self) -> list[dict]:
        return self.doc()["exceptions"]

    def exception_usage(self, exception_id: str) -> int:
        return sum(1 for s in self.doc()["scenarios"]
                   if s["mode"] == "scheduled" and exception_id in s["schedule"]["exceptions"])

    def save_exceptions(self, exceptions: list[dict], *, ticked_for: str | None = None,
                        ticked: list[str] | None = None) -> list[dict]:
        """Αποθηκεύει όλη τη λίστα (από τον διάλογο Εξαιρέσεις)· οι διαγραμμένες φεύγουν και
        από όλα τα σενάρια. ``ticked_for``/``ticked``: ποιες ισχύουν για αυτό το σενάριο."""
        with self._lock:
            doc = self.doc()
            doc["exceptions"] = [sc.check_exception(e) for e in exceptions]
            ids = {e["id"] for e in doc["exceptions"]}
            for scenario in doc["scenarios"]:
                if scenario["mode"] != "scheduled":
                    continue
                current = [e for e in scenario["schedule"]["exceptions"] if e in ids]
                if ticked_for is not None and scenario["id"] == ticked_for:
                    current = [e for e in (ticked or []) if e in ids]
                scenario["schedule"]["exceptions"] = sorted(set(current))
            self._save(doc)
            return doc["exceptions"]

    # -- διάρκειες και χρονοδιάγραμμα ----------------------------------------------------------
    def sound_seconds(self) -> dict:
        if self.sounds is None:
            from shared.default_sounds import ROLES
            return {role: 0.0 for role in ROLES}
        return {item.role: float(item.duration) for item in self.sounds.all()}

    def timeline(self, scenario: dict) -> sc.Timeline:
        return sc.scenario_timeline(scenario, self.doc()["files"], self.sound_seconds())

    def missing_files(self, scenario: dict) -> list[str]:
        """Αρχεία του σεναρίου που λείπουν από τον δίσκο του Manager."""
        doc = self.doc()
        missing = []
        for step in scenario["steps"]:
            sha = step.get("file")
            if sha is None:
                continue
            entry = doc["files"].get(sha)
            if entry is None or not (self.files_dir / f"{sha}.{entry['ext']}").is_file():
                missing.append(sha)
        return missing

    # -- κατάλογος για τους Clients ---------------------------------------------------------
    def _resolve(self, scenario: dict, doc: dict, sounds: dict) -> tuple[dict, dict]:
        """Εγγραφή καταλόγου ενός σεναρίου (βήματα με ``dur`` και λυμένους ήχους) + αρχεία."""
        files: dict[str, dict] = {}
        steps = []
        for step in scenario["steps"]:
            resolved = dict(step)
            kind = step["type"]
            if kind in sc.CHIME_STEPS:
                info = sounds.get(sc.CHIME_STEPS[kind])
                if info is not None:
                    resolved["file"] = info.sha256
                    resolved["dur"] = round(float(info.duration), 3)
                    files[info.sha256] = {"kind": "sound", "ext": "mp3", "size": info.size}
                else:
                    resolved["dur"] = 0.0
            else:
                resolved["dur"] = sc.step_duration(step, doc["files"])
                if "file" in step and step["file"] in doc["files"]:
                    entry = doc["files"][step["file"]]
                    files[step["file"]] = {"kind": entry["kind"], "ext": entry["ext"],
                                           "size": entry["size"]}
            steps.append(resolved)
        item = {"id": scenario["id"], "name": scenario["name"], "steps": steps}
        item["srev"] = sc.digest(item)
        return item, files

    def _sound_items(self) -> dict:
        if self.sounds is None:
            return {}
        return {item.role: item for item in self.sounds.all()}

    def catalog(self, room: str) -> tuple[dict, str]:
        """Τα σενάρια μιας αίθουσας έτοιμα για αναπαραγωγή (docs/scenarios.md §4) και το rev."""
        doc = self.doc()
        sounds = self._sound_items()
        files: dict[str, dict] = {}
        entries = []
        for scenario in sorted(doc["scenarios"], key=lambda s: s["id"]):
            if scenario["rooms"] is not None and room not in scenario["rooms"]:
                continue
            item, needed = self._resolve(scenario, doc, sounds)
            files.update(needed)
            entries.append(item)
        catalog = {"v": CATALOG_VERSION, "scenarios": entries, "files": files}
        return catalog, sc.digest(catalog)

    def preview_item(self, scenario: dict) -> dict:
        """Εγγραφή καταλόγου για Προεπισκόπηση (και μη αποθηκευμένου σεναρίου του
        επεξεργαστή): ίδια μορφή με αυτή που παίζουν οι Clients."""
        data = copy.deepcopy(scenario)
        attach_spectra(data, self.doc()["files"])
        data.setdefault("id", "preview")
        data.setdefault("name", "")
        return self._resolve(data, self.doc(), self._sound_items())[0]

    def any_file(self, sha: str) -> Path | None:
        """Αρχείο για αναπαραγωγή στον Manager: σεναρίου ή ήχος ανακοινώσεων."""
        path = self.file_path(sha)
        if path is None and self.sounds is not None:
            path = self.sounds.path_for_hash(sha)
        return path

    def catalog_entry(self, scenario_id: str) -> tuple[dict, dict] | None:
        """(εγγραφή καταλόγου, αρχεία) ενός σεναρίου· ίδια για όλες τις αίθουσες-αποδέκτες."""
        doc = self.doc()
        for scenario in doc["scenarios"]:
            if scenario["id"] == scenario_id:
                return self._resolve(scenario, doc, self._sound_items())
        return None

    # -- εξαγωγή / εισαγωγή ------------------------------------------------------------------
    def export(self, scenario_id: str, out: Path) -> Path:
        scenario = self.get(scenario_id)
        if scenario is None:
            raise ScenarioError("Το σενάριο δεν βρέθηκε.")
        out = Path(out)
        if out.suffix.lower() != EXPORT_EXTENSION:
            out = out.with_name(out.name + EXPORT_EXTENSION)
        doc = self.doc()
        exported = copy.deepcopy(scenario)
        if exported["schedule"] is not None:
            exported["schedule"]["exceptions"] = []
            exported["schedule"]["paused"] = None
        shas = sorted({step["file"] for step in scenario["steps"] if "file" in step})
        files = {sha: doc["files"][sha] for sha in shas}
        temp = out.with_name(out.name + ".tmp")
        with zipfile.ZipFile(temp, "w", zipfile.ZIP_STORED) as archive:
            archive.writestr("scenario.json", json.dumps(
                {"format": EXPORT_FORMAT, "scenario": exported, "files": files},
                ensure_ascii=False, indent=2, sort_keys=True))
            for sha in shas:
                path = self.file_path(sha)
                if path is None:
                    temp.unlink(missing_ok=True)
                    raise ScenarioError(f"Λείπει το αρχείο «{files[sha]['name']}».")
                archive.write(path, f"files/{sha}.{files[sha]['ext']}")
        os.replace(temp, out)
        return out

    def import_file(self, path: Path) -> dict:
        path = Path(path)
        try:
            if path.stat().st_size > MAX_IMPORT_BYTES:
                raise ScenarioError("Το αρχείο σεναρίου είναι υπερβολικά μεγάλο.")
            archive = zipfile.ZipFile(path)
        except (OSError, zipfile.BadZipFile) as exc:
            raise ScenarioError(f"«{path.name}» δεν είναι αρχείο σεναρίου (.sics).") from exc
        with archive:
            try:
                header = json.loads(archive.read("scenario.json").decode("utf-8"))
            except (KeyError, ValueError, UnicodeError) as exc:
                raise ScenarioError(f"«{path.name}» δεν είναι αρχείο σεναρίου (.sics).") from exc
            if not isinstance(header, dict) or header.get("format") != EXPORT_FORMAT:
                raise ScenarioError("Μη υποστηριζόμενη μορφή αρχείου σεναρίου.")
            files = header.get("files")
            if not isinstance(files, dict):
                raise ScenarioError("Μη έγκυρο αρχείο σεναρίου.")
            prepared = []
            for sha, entry in files.items():
                entry = check_file_entry(sha, entry)
                try:
                    data = archive.read(f"files/{sha}.{entry['ext']}")
                except KeyError:
                    raise ScenarioError(f"Λείπει το «{entry['name']}» από το αρχείο.") from None
                if hashlib.sha256(data).hexdigest() != sha:
                    raise ScenarioError(f"Το «{entry['name']}» είναι κατεστραμμένο.")
                media.check_stored(data, entry)
                media.validate(data, entry)
                prepared.append((sha, entry, data))
        scenario = header.get("scenario")
        if not isinstance(scenario, dict):
            raise ScenarioError("Μη έγκυρο αρχείο σεναρίου.")
        with self._lock:
            for sha, entry, data in prepared:
                result = media.Prepared(data, entry["ext"], entry["kind"],
                                        seconds=entry.get("seconds"),
                                        width=entry.get("width"), height=entry.get("height"),
                                        frames=entry.get("frames", 1))
                self.add_prepared(result, entry["name"], gen=entry.get("gen"))
            scenario = dict(scenario)
            scenario["id"] = sc.new_id()
            scenario["name"] = self.unique_name(str(scenario.get("name", "Σενάριο")).strip()
                                                or "Σενάριο")
            if isinstance(scenario.get("schedule"), dict):
                scenario["schedule"] = dict(scenario["schedule"], exceptions=[], paused=None)
            taken = {s["color"] for s in self.doc()["scenarios"] if s.get("color")}
            if scenario.get("color") in taken:
                scenario["color"] = None
            return self.save_scenario(scenario)

    # -- για το backup ----------------------------------------------------------------------
    def backup_files(self) -> dict[str, bytes]:
        """Όνομα αρχείου → περιεχόμενο, μόνο όσα αναφέρει το scenarios.json και υπάρχουν."""
        doc = self.doc()
        out = {}
        for sha, entry in doc["files"].items():
            path = self.files_dir / f"{sha}.{entry['ext']}"
            try:
                data = path.read_bytes()
            except OSError:
                continue
            if hashlib.sha256(data).hexdigest() == sha:
                out[path.name] = data
        return out


# --- γραμμή εντολών ------------------------------------------------------------------------
def _store(args) -> ScenarioStore:
    from director.sounds import SoundStore, sounds_dir
    base = Path(args.registry_file).expanduser().parent
    return ScenarioStore(scenarios_dir(base), SoundStore(sounds_dir(base)))


def describe(store: ScenarioStore, scenario: dict) -> str:
    timeline = store.timeline(scenario)
    lines = [f"{scenario['name']}  ({sc.schedule_text(scenario)} · "
             f"{sc.rooms_text(scenario['rooms'])} · {sc.steps_text(timeline.phases)} · "
             f"{sc.time_text(timeline.duration)})"]
    for row in timeline.rows:
        number = str(row.phase) if row.phase_first else ""
        span = sc.span_text(row, scheduled=scenario["mode"] == "scheduled")
        labels = sc.START_LABELS if row.phase <= 1 else sc.START_LABELS_LATER
        start = "" if row.step["type"] in sc.STEP_BREAKS else labels[row.step["start"]]
        lines.append(f"  {number:>3}  {sc.step_title(row.step)[:60]:<60}  "
                     f"{start:<24} {span}")
    return "\n".join(lines)


def _put(store: ScenarioStore, source: Path) -> dict:
    data = json.loads(Path(source).read_text(encoding="utf-8"))
    base = Path(source).parent
    for step in data.get("steps", []):
        if "path" in step:
            kind = sc.FILE_KINDS.get(step["type"])
            if kind is None:
                raise ScenarioError(f"Το βήμα {step['type']} δεν έχει αρχείο.")
            sha, entry, _note = store.add_file(base / step.pop("path"), kind)
            step["file"] = sha
            if entry["kind"] != kind:
                step["type"] = "image" if entry["kind"] == "image" else "anim"
    existing = store.find(data.get("name", ""))
    if existing is not None and "id" not in data:
        data["id"] = existing["id"]
    return store.save_scenario(data)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m director.scenarios",
                                     description="Σενάρια του Manager")
    parser.add_argument("--registry-file", type=Path,
                        default=Path.home() / ".school-intercom" / "clients-registry.json",
                        help="μητρώο του Manager· τα σενάρια είναι στον ίδιο φάκελο")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    show = sub.add_parser("show")
    show.add_argument("name")
    put = sub.add_parser("put")
    put.add_argument("file")
    delete = sub.add_parser("delete")
    delete.add_argument("name")
    export = sub.add_parser("export")
    export.add_argument("name")
    export.add_argument("out")
    imp = sub.add_parser("import")
    imp.add_argument("file")
    args = parser.parse_args(argv)
    store = _store(args)
    try:
        if args.command == "list":
            items = store.scenarios()
            if not items:
                print("Δεν υπάρχουν σενάρια.")
            for scenario in items:
                timeline = store.timeline(scenario)
                print(f"{scenario['name']:<40} {sc.steps_text(timeline.phases):>10}  "
                      f"{sc.time_text(timeline.duration):>7}  {sc.schedule_text(scenario)}")
        elif args.command == "show":
            scenario = store.find(args.name)
            if scenario is None:
                raise ScenarioError(f"Δεν βρέθηκε σενάριο «{args.name}».")
            print(describe(store, scenario))
        elif args.command == "put":
            print(describe(store, _put(store, Path(args.file))))
        elif args.command == "delete":
            scenario = store.find(args.name)
            if scenario is None or not store.delete(scenario["id"]):
                raise ScenarioError(f"Δεν βρέθηκε σενάριο «{args.name}».")
            print(f"Διαγράφηκε: {scenario['name']}")
        elif args.command == "export":
            scenario = store.find(args.name)
            if scenario is None:
                raise ScenarioError(f"Δεν βρέθηκε σενάριο «{args.name}».")
            print(f"Εξαγωγή: {store.export(scenario['id'], Path(args.out))}")
        elif args.command == "import":
            print(describe(store, store.import_file(Path(args.file))))
    except (ScenarioError, media.MediaError, OSError, ValueError) as exc:
        print(f"Σφάλμα: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
