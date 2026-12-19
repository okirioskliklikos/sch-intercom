"""Ρόλοι εκπαιδευτικών της σελίδας «Μηνύματα» (docs/anafores.md §3α).

Λογική χωρίς Qt. Mockup: project files roloi/v1 (εγκρίθηκε 19/12/2026).

- Ο **Υπεύθυνος τμήματος** δεν είναι ρόλος που τσεκάρεται: βγαίνει από το πεδίο «Τμήμα»
  του λογαριασμού (ένας εκπαιδευτικός ανά τμήμα), ώστε να μη διαφωνούν τα δύο.
- Οι υπόλοιποι ρόλοι είναι ετικέτες· ένας εκπαιδευτικός μπορεί να έχει πολλούς. Ο
  κατάλογος ρόλων είναι η ενότητα ``teacher_roles`` του κρυπτογραφημένου αρχείου και
  ξεκινά με :data:`DEFAULT_ROLES`. Ο διευθυντής προσθέτει, μετονομάζει ή σβήνει ρόλους
  (Μηνύματα → Ρυθμίσεις → «Διαχείριση ρόλων…»).
- Κάθε λογαριασμός κρατά τα ``id`` των ρόλων του στο πεδίο ``roles``.
- Εισαγωγή από sch-apps: οι προεπιλεγμένοι ρόλοι έχουν κρυφή αντιστοίχιση με το «Είδος
  υπηρεσίας», τον «Κλάδο» και την «Ιδιότητα» του sch-apps (:func:`suggest`). Δεν
  φαίνεται πουθενά στο περιβάλλον (απόφαση χρήστη 19/12/2026). Η εισαγωγή μόνο προσθέτει
  ρόλους.
"""
from __future__ import annotations
from director.messages_store import transactional

from dataclasses import dataclass
import re
import unicodedata
import uuid

from director.messages_store import MessagesError, MessagesStore

SECTION = "teacher_roles"
TEACHERS = "teachers"
MAX_NAME = 40
MAX_ROLES = 60
#: Ψευδο-ρόλος του φίλτρου: όσοι έχουν τμήμα.
SECTION_HEAD = "Υπεύθυνος τμήματος"
SECTION_HEADS = "Υπεύθυνοι τμήματος"

TEXT_NO_NAME = "Γράψτε το όνομα του ρόλου."
TEXT_LONG = f"Το όνομα του ρόλου θέλει έως {MAX_NAME} χαρακτήρες."
TEXT_TAKEN = "Ο ρόλος «{}» υπάρχει ήδη."
TEXT_RESERVED = "Ο Υπεύθυνος τμήματος ορίζεται από το πεδίο «Τμήμα»."
TEXT_TOO_MANY = f"Έως {MAX_ROLES} ρόλοι."
TEXT_MISSING = "Ο ρόλος δεν υπάρχει πια."

# (id, όνομα, είδη υπηρεσίας sch-apps, κλάδοι sch-apps, ιδιότητες sch-apps)
_DEFAULTS = (
    ("english", "Αγγλικών", (), ("ΠΕ06",), ()),
    ("french", "Γαλλικών", (), ("ΠΕ05",), ()),
    ("german", "Γερμανικών", (), ("ΠΕ07",), ()),
    ("informatics", "Πληροφορικής", (), ("ΠΕ86",), ()),
    ("physical", "Φυσικής Αγωγής", (), ("ΠΕ11",), ()),
    ("music", "Μουσικής", (), ("ΠΕ79",), ()),
    ("art", "Καλλιτεχνικών", (), ("ΠΕ08",), ()),
    ("theatre", "Θεατρικής Αγωγής", (), ("ΠΕ91",), ()),
    ("inclusion", "Τμήμα Ένταξης", ("inclusion",), (), ()),
    ("parallel", "Παράλληλη Στήριξη", ("parallel",), (), ()),
    ("zep", "Τμήμα Υποδοχής (ΖΕΠ)", ("zep",), (), ()),
    ("oloimero", "Ολοήμερο", ("oloimero",), (), ()),
    ("deputy", "Υποδιευθυντής", (), (), ("deputy",)),
)
DEFAULT_ROLES = [(key, name) for key, name, *_ in _DEFAULTS]
_BY_SERVICE = {s: key for key, _n, services, _b, _r in _DEFAULTS for s in services}
_BY_BRANCH = {b: key for key, _n, _s, branches, _r in _DEFAULTS for b in branches}
_BY_STAFF_ROLE = {r: key for key, _n, _s, _b, roles in _DEFAULTS for r in roles}

# Λατινικά που μοιάζουν με ελληνικά στο «ΠΕ06» (π.χ. «PE06» ή «ΠE06»).
_LOOKALIKE = str.maketrans({"P": "Π", "E": "Ε"})


def name_key(text: str) -> str:
    """Σύγκριση ονομάτων ρόλων χωρίς τόνους, κεφαλαία και διπλά κενά."""
    text = unicodedata.normalize("NFD", text)
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return " ".join(text.casefold().split())


def branch_key(branch: str) -> str:
    """«ΠΕ79.01» → «ΠΕ79»· κενά και λατινικά P/E διορθώνονται."""
    text = re.sub(r"\s+", "", str(branch or "")).upper().translate(_LOOKALIKE)
    match = re.match(r"^(ΠΕ\d+)", text)
    return match.group(1) if match else ""


def suggest(service_type: str = "", branch: str = "", staff_role: str = "") -> list[str]:
    """Προεπιλεγμένοι ρόλοι (``id``) για έναν εκπαιδευτικό του sch-apps."""
    found = []
    for key in (_BY_SERVICE.get(service_type or ""), _BY_BRANCH.get(branch_key(branch)),
                _BY_STAFF_ROLE.get(staff_role or "")):
        if key and key not in found:
            found.append(key)
    return found


@dataclass(frozen=True)
class Role:
    id: str
    name: str


class TeacherRoles:
    """Ο κατάλογος ρόλων στο ``messages.sicm``. Κάθε αλλαγή αποθηκεύεται αμέσως."""

    def __init__(self, store: MessagesStore):
        self.store = store

    @staticmethod
    def records(content: dict) -> list[dict]:
        """Ο κατάλογος μέσα στο ``content`` (με τους προεπιλεγμένους αν δεν υπάρχει)."""
        records = content.get(SECTION)
        if not isinstance(records, list):
            records = [{"id": key, "name": name} for key, name in DEFAULT_ROLES]
            content[SECTION] = records
        records[:] = [r for r in records if isinstance(r, dict) and r.get("id")
                      and str(r.get("name", "")).strip()]
        return records

    def all(self) -> list[Role]:
        """Με τη σειρά που φτιάχτηκαν (οι προεπιλεγμένοι πρώτοι)."""
        return [Role(str(r["id"]), str(r["name"])) for r in self.records(self.store.load())]

    def names(self) -> dict[str, str]:
        return {role.id: role.name for role in self.all()}

    def counts(self) -> dict[str, int]:
        """Πόσοι **ενεργοί** εκπαιδευτικοί έχουν κάθε ρόλο."""
        content = self.store.load()
        counts = {str(r["id"]): 0 for r in self.records(content)}
        for record in content.get(TEACHERS) or []:
            if isinstance(record, dict) and record.get("active", True):
                for role_id in record.get("roles") or []:
                    if role_id in counts:
                        counts[role_id] += 1
        return counts

    def holders(self, role_id: str) -> tuple[int, int]:
        """(ενεργοί, απενεργοποιημένοι) που έχουν τον ρόλο· η διαγραφή τον αφαιρεί από όλους."""
        active = inactive = 0
        for record in self.store.load().get(TEACHERS) or []:
            if isinstance(record, dict) and role_id in (record.get("roles") or []):
                if record.get("active", True):
                    active += 1
                else:
                    inactive += 1
        return active, inactive

    def problem(self, name: str, except_id: str | None = None) -> str | None:
        name = " ".join(name.split())
        if not name:
            return TEXT_NO_NAME
        if len(name) > MAX_NAME:
            return TEXT_LONG
        if name_key(name) in (name_key(SECTION_HEAD), name_key(SECTION_HEADS)):
            return TEXT_RESERVED
        for role in self.all():
            if role.id != except_id and name_key(role.name) == name_key(name):
                return TEXT_TAKEN.format(role.name)
        return None

    @transactional
    def add(self, name: str) -> Role:
        name = " ".join(name.split())
        problem = self.problem(name)
        if problem:
            raise MessagesError(problem)
        content = self.store.load()
        records = self.records(content)
        if len(records) >= MAX_ROLES:
            raise MessagesError(TEXT_TOO_MANY)
        record = {"id": uuid.uuid4().hex, "name": name}
        records.append(record)
        self.store.save(content)
        return Role(record["id"], name)

    @transactional
    def rename(self, role_id: str, name: str) -> Role:
        name = " ".join(name.split())
        problem = self.problem(name, except_id=role_id)
        if problem:
            raise MessagesError(problem)
        content = self.store.load()
        for record in self.records(content):
            if record["id"] == role_id:
                record["name"] = name
                self.store.save(content)
                return Role(role_id, name)
        raise MessagesError(TEXT_MISSING)

    @transactional
    def delete(self, role_id: str) -> None:
        """Σβήνει τον ρόλο και τον αφαιρεί από όσους εκπαιδευτικούς τον έχουν."""
        content = self.store.load()
        records = self.records(content)
        kept = [r for r in records if r["id"] != role_id]
        if len(kept) == len(records):
            raise MessagesError(TEXT_MISSING)
        records[:] = kept
        for record in content.get(TEACHERS) or []:
            if isinstance(record, dict) and role_id in (record.get("roles") or []):
                record["roles"] = [r for r in record["roles"] if r != role_id]
        self.store.save(content)


def clean_roles(content: dict, roles) -> list[str]:
    """Μόνο ρόλοι που υπάρχουν, χωρίς διπλούς, με τη σειρά του καταλόγου."""
    wanted = set(roles or [])
    return [str(r["id"]) for r in TeacherRoles.records(content) if r["id"] in wanted]


__all__ = ["Role", "TeacherRoles", "DEFAULT_ROLES", "SECTION_HEAD", "SECTION_HEADS",
           "suggest", "branch_key", "clean_roles", "name_key"]
