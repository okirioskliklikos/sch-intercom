"""Κατάλογος μαθητών της σελίδας «Μηνύματα» (docs/anafores.md §4).

Λογική χωρίς Qt. Οι μαθητές είναι η ενότητα ``students`` του κρυπτογραφημένου
``messages.sicm`` (:mod:`director.messages_store`)· κρατάμε μόνο επώνυμο, όνομα, τμήμα
και αριθμό μητρώου. Αποφάσεις χρήστη 18/12/2026:

- Ο **αριθμός μητρώου δεν είναι μοναδικός**: ένας μαθητής αναγνωρίζεται από ΑΜ, επώνυμο
  και όνομα μαζί (όπως το sch-apps, ``sameStudent``)· διπλός ΑΜ είναι μόνο προειδοποίηση.
- Χειροκίνητη προσθήκη, επεξεργασία και διαγραφή μαθητή.
- Σε νέα εισαγωγή όσοι λείπουν από το αρχείο **προτείνονται για διαγραφή** (τσεκαρισμένοι),
  αλλά ο χρήστης μπορεί να τους κρατήσει (:mod:`director.school_import`).
"""
from __future__ import annotations
from director.messages_store import transactional

from dataclasses import dataclass
from datetime import datetime
import re
import unicodedata
import uuid

from director.messages_store import MessagesError, MessagesStore
from director.teachers import normalize_section, section_problem, sort_key

SECTION = "students"
META = "students_meta"
MAX_TEXT = 60
MAX_AM = 20

TEXT_NO_SURNAME = "Γράψτε το επώνυμο."
TEXT_NO_FIRST = "Γράψτε το όνομα."
TEXT_LONG = f"Το επώνυμο και το όνομα θέλουν έως {MAX_TEXT} χαρακτήρες."
TEXT_NO_SECTION = "Διαλέξτε ή γράψτε το τμήμα (π.χ. Α1, ΣΤ2)."
TEXT_AM = f"Ο αριθμός μητρώου θέλει έως {MAX_AM} γράμματα ή αριθμούς."
TEXT_SAME = "Υπάρχει ήδη μαθητής με αυτό το ονοματεπώνυμο και αριθμό μητρώου."
TEXT_MISSING = "Ο μαθητής δεν υπάρχει"

#: Σειρά τάξεων στο δημοτικό: Α…ΣΤ, μετά οτιδήποτε άλλο αλφαβητικά.
GRADES = ("Α", "Β", "Γ", "Δ", "Ε", "ΣΤ")
SOURCE_NAMES = {"sch-apps": "sch-apps", "myschool": "myschool", "": ""}
WEEKDAYS = ("Δευτέρα", "Τρίτη", "Τετάρτη", "Πέμπτη", "Παρασκευή", "Σάββατο", "Κυριακή")


def _strip_accents(text: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", text)
                   if unicodedata.category(ch) != "Mn")


def name_key(text: str) -> str:
    """Σύγκριση ονομάτων χωρίς τόνους, κεφαλαία/πεζά και πολλά κενά
    («ΒΟΥΖΟΥΚΙΔΟΥ» = «Βουζουκίδου»)."""
    return " ".join(_strip_accents(str(text)).casefold().replace("ς", "σ").split())


def student_key(surname: str, first_name: str, am: str) -> tuple[str, str, str]:
    """Ίδιος μαθητής = ίδιος ΑΜ, επώνυμο και όνομα (απόφαση χρήστη 18/12/2026)."""
    return (str(am).strip(), name_key(surname), name_key(first_name))


def section_sort_key(section: str) -> tuple:
    """Α1, Α2, …, ΣΤ2 με τη σειρά των τάξεων και αριθμητικά· τα άλλα στο τέλος."""
    match = re.fullmatch(r"(ΣΤ|[ΑΒΓΔΕ])(\d+)", section)
    if match:
        return (0, GRADES.index(match.group(1)), int(match.group(2)), "")
    return (1, 0, 0, sort_key(section))


def sort_sections(sections) -> list[str]:
    return sorted({s for s in sections if s}, key=section_sort_key)


def when_text(iso: str | None, now: datetime | None = None) -> str:
    """«σήμερα 10:20», «Τρίτη 15/12 10:20» ή κενό."""
    try:
        when = datetime.fromisoformat(iso or "")
    except (TypeError, ValueError):
        return ""
    now = now or datetime.now()
    if when.date() == now.date():
        return f"σήμερα {when:%H:%M}"
    return f"{WEEKDAYS[when.weekday()]} {when:%d/%m} {when:%H:%M}"


@dataclass(frozen=True)
class Student:
    id: str
    surname: str
    first_name: str
    section: str
    am: str

    @property
    def full_name(self) -> str:
        return f"{self.surname} {self.first_name}".strip()

    @property
    def key(self) -> tuple[str, str, str]:
        return student_key(self.surname, self.first_name, self.am)

    @classmethod
    def from_record(cls, record: dict) -> "Student":
        return cls(id=record["id"], surname=str(record.get("surname", "")),
                   first_name=str(record.get("first_name", "")),
                   section=str(record.get("section", "")), am=str(record.get("am", "")))


def student_record(surname: str, first_name: str, section: str, am: str) -> dict:
    return {"id": uuid.uuid4().hex, "surname": " ".join(surname.split()),
            "first_name": " ".join(first_name.split()),
            "section": normalize_section(section), "am": am.strip()}


def student_problem(surname: str, first_name: str, section: str, am: str) -> str | None:
    if not surname.strip():
        return TEXT_NO_SURNAME
    if not first_name.strip():
        return TEXT_NO_FIRST
    if len(surname.strip()) > MAX_TEXT or len(first_name.strip()) > MAX_TEXT:
        return TEXT_LONG
    section = normalize_section(section)
    if not section:
        return TEXT_NO_SECTION
    problem = section_problem(section)
    if problem:
        return problem
    am = am.strip()
    if am and (len(am) > MAX_AM or not am.isalnum()):
        return TEXT_AM
    return None


class Students:
    """Οι μαθητές στο ``messages.sicm``. Κάθε αλλαγή αποθηκεύεται αμέσως."""

    def __init__(self, store: MessagesStore):
        self.store = store

    # --- ανάγνωση -----------------------------------------------------------------
    def _load(self) -> tuple[dict, list[dict]]:
        content = self.store.load()
        records = content.get(SECTION)
        if not isinstance(records, list):
            records = []
            content[SECTION] = records
        records[:] = [r for r in records if isinstance(r, dict) and "id" in r]
        return content, records

    def all(self) -> list[Student]:
        """Κατά τμήμα, μετά αλφαβητικά κατά επώνυμο και όνομα."""
        _content, records = self._load()
        students = [Student.from_record(r) for r in records]
        return sorted(students, key=lambda s: (section_sort_key(s.section), sort_key(s.surname),
                                               sort_key(s.first_name), s.am))

    def get(self, student_id: str) -> Student:
        for student in self.all():
            if student.id == student_id:
                return student
        raise MessagesError(TEXT_MISSING)

    def sections(self) -> list[str]:
        return sort_sections(s.section for s in self.all())

    def counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for student in self.all():
            counts[student.section] = counts.get(student.section, 0) + 1
        return counts

    def meta(self) -> dict:
        meta = self.store.load().get(META)
        return dict(meta) if isinstance(meta, dict) else {}

    def year(self) -> str:
        return str(self.meta().get("year", ""))

    def duplicate_ams(self) -> dict[str, list[Student]]:
        """ΑΜ που έχουν περισσότεροι από έναν μαθητές (μόνο για προειδοποίηση)."""
        found: dict[str, list[Student]] = {}
        for student in self.all():
            if student.am:
                found.setdefault(student.am, []).append(student)
        return {am: items for am, items in found.items() if len(items) > 1}

    # --- αλλαγές ------------------------------------------------------------------
    def _check(self, records: list[dict], surname: str, first_name: str, section: str,
               am: str, except_id: str | None = None) -> None:
        problem = student_problem(surname, first_name, section, am)
        if problem is None:
            key = student_key(surname, first_name, am)
            if any(r["id"] != except_id and Student.from_record(r).key == key
                   for r in records):
                problem = TEXT_SAME
        if problem:
            raise MessagesError(problem)

    def problem(self, surname: str, first_name: str, section: str, am: str,
                *, except_id: str | None = None) -> str | None:
        _content, records = self._load()
        try:
            self._check(records, surname, first_name, section, am, except_id)
        except MessagesError as exc:
            return str(exc)
        return None

    @transactional
    def add(self, surname: str, first_name: str, section: str, am: str = "") -> Student:
        content, records = self._load()
        self._check(records, surname, first_name, section, am)
        record = student_record(surname, first_name, section, am)
        records.append(record)
        self.store.save(content)
        return Student.from_record(record)

    @transactional
    def update(self, student_id: str, surname: str, first_name: str, section: str,
               am: str = "") -> Student:
        content, records = self._load()
        self._check(records, surname, first_name, section, am, student_id)
        record = next((r for r in records if r["id"] == student_id), None)
        if record is None:
            raise MessagesError(TEXT_MISSING)
        fresh = student_record(surname, first_name, section, am)
        fresh["id"] = student_id
        record.update(fresh)
        self.store.save(content)
        return Student.from_record(record)

    @transactional
    def delete(self, student_id: str) -> None:
        content, records = self._load()
        record = next((r for r in records if r["id"] == student_id), None)
        if record is None:
            raise MessagesError(TEXT_MISSING)
        records.remove(record)
        self.store.save(content)


__all__ = ["Student", "Students", "student_key", "name_key", "student_problem",
           "section_sort_key", "sort_sections", "when_text"]
