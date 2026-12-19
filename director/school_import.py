"""Εισαγωγή μαθητών και εκπαιδευτικών από sch-apps (.data) και myschool (CSV).

Λογική χωρίς Qt (docs/anafores.md §4, mockups minimata/v3–v5, αποφάσεις χρήστη 18/12/2026).

**sch-apps .data** (repo okirioskliklikos/sch-apps, ``docs/core/data_model.md``): JSON
``{app:'SchoolSharedData', formatVersion:1, encryption, payload}``· με κωδικό το ``payload``
είναι AES-256-GCM με κλειδί PBKDF2-SHA-256 (``iterations``, ``salt`` 16 bytes, ``iv`` 12 bytes,
base64). Από το ``payload`` διαβάζονται μόνο τα ``studentsByYear[έτος].students``,
``classesByYear[έτος].classes`` (με ``homeroomStaffId``) και ``staffByYear[έτος]``. Το αρχείο
**μόνο διαβάζεται**, ποτέ δεν γράφεται.

**myschool CSV**:

- μαθητές: «Γενικά στοιχεία μαθητών», με γραμμές «Τμήμα: …» και επικεφαλίδα
  «Αριθμός μητρώου» (ίδιος αναλυτής με το ``SchoolStudents.parseCsv`` του sch-apps)·
- εκπαιδευτικοί: «Γενικά στοιχεία εργαζόμενων», επικεφαλίδα ``Α/Α;Επώνυμο;Όνομα;…``,
  χωρίς τμήμα (το τμήμα ορίζεται στον Manager ή έρχεται από το .data).

Κωδικοποίηση UTF-8 ή Windows-1253, διαχωριστικό ``;``, ``,`` ή tab (αυτόματα). Κρατιούνται
μόνο επώνυμο, όνομα, τμήμα και ΑΜ· οι υπόλοιπες στήλες δεν αποθηκεύονται ποτέ.

Η εισαγωγή είναι σε δύο βήματα: :func:`plan_students` / :func:`plan_teachers` φτιάχνουν την
προεπισκόπηση (νέοι, αλλαγή τμήματος, όσοι λείπουν) και :func:`apply_students` /
:func:`apply_teachers` γράφουν μόνο ό,τι τσεκάρισε ο χρήστης, με μία αποθήκευση.
"""
from __future__ import annotations

import base64
import csv
from dataclasses import dataclass, field
from datetime import datetime
import io
import json
from pathlib import Path
import os
import re
import unicodedata
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from director.messages_store import MessagesError, MessagesStore
from director.students import (META, SECTION as STUDENTS, Student, name_key, student_key,
                               student_record)
from director.teacher_roles import DEFAULT_ROLES, clean_roles, suggest as suggest_roles
from director.teachers import (SECTION as TEACHERS, Teacher, hash_password, normalize_section,
                               random_code, section_problem, suggest_username)

SOURCE_SCHAPPS = "sch-apps"
SOURCE_MYSCHOOL = "myschool"
#: Όπου η εισαγωγή θυμάται τη διαδρομή του .data (μέσα στο κρυπτογραφημένο αρχείο).
SCHAPPS = "schapps"
MAX_FILE = 64 * 1024 * 1024
MAX_STUDENTS = 2000
MAX_TEACHERS = 300

TEXT_WRONG_FILE_PASSWORD = "Λάθος κωδικός αρχείου"
TEXT_NEEDS_PASSWORD = "Το αρχείο έχει κωδικό. Γράψτε τον κωδικό του."
TEXT_NOT_DATA = "Δεν είναι αρχείο .data του sch-apps."
TEXT_TOO_BIG = "Το αρχείο είναι πολύ μεγάλο."
TEXT_NO_YEARS = "Το αρχείο δεν έχει σχολικά έτη με μαθητές ή εκπαιδευτικούς."
TEXT_NO_STUDENTS_CSV = ("Δεν βρέθηκαν μαθητές. Βεβαιωθείτε ότι είναι το CSV «Γενικά στοιχεία "
                        "μαθητών» του myschool, με γραμμές «Τμήμα:» και επικεφαλίδα "
                        "«Αριθμός μητρώου».")
TEXT_NO_TEACHERS_CSV = ("Δεν βρέθηκαν εκπαιδευτικοί. Βεβαιωθείτε ότι είναι το CSV «Γενικά "
                        "στοιχεία εργαζόμενων» του myschool, με επικεφαλίδα «Επώνυμο» "
                        "και «Όνομα».")


class ImportProblem(MessagesError):
    """Το αρχείο δεν διαβάζεται· το κείμενο λέει γιατί (για τον διάλογο)."""


class WrongFilePassword(ImportProblem):
    pass


# --- δεδομένα εισαγωγής -----------------------------------------------------------
@dataclass(frozen=True)
class InStudent:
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


@dataclass(frozen=True)
class InTeacher:
    surname: str
    first_name: str
    #: None = η πηγή δεν λέει τμήμα (CSV): το τμήμα στον Manager μένει όπως είναι.
    section: str | None
    #: Είδος υπηρεσίας του sch-apps (classroom, specialty, …): κρατιέται για τους ρόλους.
    service_type: str = ""
    source_id: str = ""
    #: Κλάδος (π.χ. ΠΕ06) και Ιδιότητα (teacher/deputy/director) του sch-apps.
    branch: str = ""
    staff_role: str = ""

    @property
    def suggested_roles(self) -> list[str]:
        """Ρόλοι (``id``) που προτείνονται από τα στοιχεία του sch-apps."""
        return suggest_roles(self.service_type, self.branch, self.staff_role)

    @property
    def full_name(self) -> str:
        return f"{self.surname} {self.first_name}".strip()


@dataclass
class Source:
    """Τι διαβάστηκε από ένα αρχείο (για ένα σχολικό έτος)."""
    kind: str
    path: str
    year: str = ""
    students: list[InStudent] = field(default_factory=list)
    teachers: list[InTeacher] = field(default_factory=list)
    #: Στήλες του CSV: (όνομα, κρατιέται).
    columns: list[tuple[str, bool]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def sections(self) -> list[str]:
        return sorted({s.section for s in self.students})

    @property
    def teachers_with_section(self) -> int:
        return sum(1 for t in self.teachers if t.section)


# --- κείμενο --------------------------------------------------------------------
def _clean(value) -> str:
    return " ".join(str(value if value is not None else "").split())


def header_key(text: str) -> str:
    """Επικεφαλίδα χωρίς τόνους, κενά και σημεία, κεφαλαία («Αριθμός μητρώου» →
    «ΑΡΙΘΜΟΣΜΗΤΡΩΟΥ»), όπως το ``compareKey`` του sch-apps."""
    plain = "".join(ch for ch in unicodedata.normalize("NFD", str(text))
                    if unicodedata.category(ch) != "Mn")
    return re.sub(r"[\W_]+", "", plain.upper())


def class_section(name: str) -> str:
    """Όνομα τμήματος → τμήμα του Manager («Στ1» → «ΣΤ1», «Β'2» → «Β2»)· κενό αν δεν
    είναι τμήμα Γενικής Παιδείας (τάξη Α–ΣΤ και αριθμός)."""
    key = header_key(name)
    match = re.fullmatch(r"(ΣΤ|[ΑΒΓΔΕ])0*(\d+)", key)
    if match and int(match.group(2)) > 0:
        return f"{match.group(1)}{int(match.group(2))}"
    section = normalize_section(name)
    return section if section and section_problem(section) is None else ""


def split_name(full: str) -> tuple[str, str]:
    """Το «Πλήρες Όνομα» του sch-apps → (επώνυμο, όνομα): πρώτη λέξη το επώνυμο
    (πρόταση στο thread, 18/12/2026· διορθώνεται στην Επεξεργασία)."""
    words = _clean(full).split(" ")
    if not words or not words[0]:
        return "", ""
    return words[0], " ".join(words[1:])


def decode_text(data: bytes) -> str:
    """UTF-8 (με ή χωρίς BOM) ή Windows-1253, όπως τα εξάγει το myschool."""
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1253", errors="replace")


def csv_rows(text: str) -> list[list[str]]:
    lines = [line for line in text.splitlines() if line.strip()][:20]
    sample = "\n".join(lines)
    delimiter = max((";", ",", "\t"), key=sample.count)
    rows = csv.reader(io.StringIO(text), delimiter=delimiter)
    return [[_clean(cell) for cell in row] for row in rows if any(c.strip() for c in row)]


def _read(path: str | Path) -> bytes:
    path = Path(path)
    try:
        if path.stat().st_size > MAX_FILE:
            raise ImportProblem(TEXT_TOO_BIG)
        return path.read_bytes()
    except OSError as exc:
        raise ImportProblem(f"Το αρχείο δεν ανοίγει: {exc.strerror or exc}") from exc


def _year_in(cells: list[str]) -> str | None:
    for index, cell in enumerate(cells):
        if header_key(cell) == "ΣΧΟΛΙΚΟΕΤΟΣ":
            for later in cells[index + 1:]:
                if re.fullmatch(r"\d{4}-\d{4}", later):
                    return later
            return ""
    return None


# --- myschool CSV ----------------------------------------------------------------
def parse_students_csv(data: bytes, path: str = "") -> Source:
    source = Source(SOURCE_MYSCHOOL, str(path))
    columns = None
    header: list[str] = []
    current = ""
    seen: dict[tuple, str] = {}
    for line, cells in enumerate(csv_rows(decode_text(data)), 1):
        year = _year_in(cells)
        if year is not None:
            source.year = year or source.year
            continue
        first = header_key(cells[0]) if cells else ""
        if first.startswith("ΤΜΗΜΑ"):
            raw = next((c for c in cells[1:] if c), "") or _clean(cells[0].split(":", 1)[-1])
            current = class_section(raw)
            if not current:
                source.warnings.append(f"Το «{raw or '(κενό)'}» στη γραμμή {line} δεν είναι "
                                       "τμήμα· οι μαθητές του δεν εισάγονται.")
            continue
        keys = [header_key(c) for c in cells]
        if "ΑΡΙΘΜΟΣΜΗΤΡΩΟΥ" in keys:
            def find(test):
                return next((i for i, k in enumerate(keys) if test(k)), -1)
            columns = {
                "am": keys.index("ΑΡΙΘΜΟΣΜΗΤΡΩΟΥ"),
                "surname": find(lambda k: k.startswith("ΕΠΩΝΥΜΟ")),
                "first": find(lambda k: k.startswith("ΟΝΟΜΑ") and "ΠΑΤΕΡΑ" not in k
                              and "ΜΗΤΕΡΑ" not in k),
            }
            if columns["surname"] < 0 or columns["first"] < 0:
                columns = None
                continue
            header = header or cells
            continue
        if columns is None or not cells or not cells[0].isdigit() or not current:
            continue

        def cell(name):
            index = columns[name]
            return cells[index] if 0 <= index < len(cells) else ""
        student = InStudent(cell("surname"), cell("first"), current, cell("am"))
        if not (student.surname and student.first_name and student.am):
            source.warnings.append(f"Η γραμμή {line} ({current}) δεν έχει αριθμό μητρώου, "
                                   "επώνυμο ή όνομα και δεν εισάγεται.")
            continue
        before = seen.get(student.key)
        if before:
            source.warnings.append(f"{student.full_name} (ΑΜ {student.am}) εμφανίζεται δύο "
                                   f"φορές ({before} και {current})· εισάγεται στο {before}.")
            continue
        seen[student.key] = current
        source.students.append(student)
        if len(source.students) > MAX_STUDENTS:
            raise ImportProblem(f"Πάνω από {MAX_STUDENTS} μαθητές: δεν είναι σωστό αρχείο.")
    if not source.students:
        raise ImportProblem(TEXT_NO_STUDENTS_CSV)
    kept = {header[i] for i in (columns["am"], columns["surname"], columns["first"])}
    ordered = [header[columns["surname"]], header[columns["first"]], "Τμήμα",
               header[columns["am"]]]
    source.columns = [(name, True) for name in ordered] + [
        (name, False) for name in header
        if name and name not in kept and header_key(name) != "ΑΑ"]
    source.warnings += duplicate_am_warnings(source.students)
    return source


def duplicate_am_warnings(students) -> list[str]:
    found: dict[str, list] = {}
    for student in students:
        if student.am:
            found.setdefault(student.am, []).append(student)
    return [f"Ο ΑΜ {am} υπάρχει σε {len(items)} μαθητές: "
            + ", ".join(f"{s.full_name} ({s.section})" for s in items) + "."
            for am, items in found.items() if len(items) > 1]


def parse_teachers_csv(data: bytes, path: str = "") -> Source:
    source = Source(SOURCE_MYSCHOOL, str(path))
    columns = None
    header: list[str] = []
    for line, cells in enumerate(csv_rows(decode_text(data)), 1):
        year = _year_in(cells)
        if year is not None:
            source.year = year or source.year
            continue
        keys = [header_key(c) for c in cells]
        if columns is None:
            surname = next((i for i, k in enumerate(keys) if k.startswith("ΕΠΩΝΥΜΟ")), -1)
            first = next((i for i, k in enumerate(keys) if k.startswith("ΟΝΟΜΑ")
                          and "ΠΑΤΕΡΑ" not in k and "ΜΗΤΕΡΑ" not in k), -1)
            if surname >= 0 and first >= 0:
                section = next((i for i, k in enumerate(keys) if k.startswith("ΤΜΗΜΑ")), -1)
                columns = {"surname": surname, "first": first, "section": section}
                header = cells
            continue

        def cell(name):
            index = columns[name]
            return cells[index] if 0 <= index < len(cells) else ""
        surname, first = cell("surname"), cell("first")
        if not surname or not first:
            continue
        section = None
        if columns["section"] >= 0:
            section = class_section(cell("section")) if cell("section") else ""
        source.teachers.append(InTeacher(surname, first, section))
        if len(source.teachers) > MAX_TEACHERS:
            raise ImportProblem(f"Πάνω από {MAX_TEACHERS} εκπαιδευτικοί: δεν είναι σωστό "
                                "αρχείο.")
    if not source.teachers:
        raise ImportProblem(TEXT_NO_TEACHERS_CSV)
    kept_index = [columns["surname"], columns["first"]]
    if columns["section"] >= 0:
        kept_index.append(columns["section"])
    kept = [header[i] for i in kept_index]
    source.columns = [(name, True) for name in kept] + [
        (name, False) for i, name in enumerate(header)
        if name and i not in kept_index and header_key(name) not in ("ΑΑ", "")]
    return source


def read_students_csv(path: str | Path) -> Source:
    return parse_students_csv(_read(path), str(path))


def read_teachers_csv(path: str | Path) -> Source:
    return parse_teachers_csv(_read(path), str(path))


# --- sch-apps .data --------------------------------------------------------------
def _b64(value) -> bytes:
    try:
        return base64.b64decode(str(value), validate=True)
    except (ValueError, TypeError) as exc:
        raise ImportProblem(TEXT_NOT_DATA) from exc


def decrypt_box(box, password: str) -> dict:
    """Το ``payload`` ενός .data (με ή χωρίς κωδικό)· ίδιος αλγόριθμος με το
    ``SchoolDataCodec`` του sch-apps (WebCrypto AES-GCM: tag στο τέλος του ciphertext)."""
    if not isinstance(box, dict) or box.get("app") != "SchoolSharedData":
        raise ImportProblem(TEXT_NOT_DATA)
    if box.get("encryption") == "none":
        payload = box.get("payload")
    else:
        if box.get("encryption") != "AES-256-GCM" or box.get("kdf") != "PBKDF2-SHA-256":
            raise ImportProblem(TEXT_NOT_DATA)
        if not password:
            raise WrongFilePassword(TEXT_NEEDS_PASSWORD)
        salt, iv = _b64(box.get("salt")), _b64(box.get("iv"))
        ciphertext = _b64(box.get("ciphertext"))
        try:
            iterations = int(box.get("iterations"))
        except (TypeError, ValueError) as exc:
            raise ImportProblem(TEXT_NOT_DATA) from exc
        if len(salt) != 16 or len(iv) != 12 or not 1_000 <= iterations <= 10_000_000:
            raise ImportProblem(TEXT_NOT_DATA)
        key = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt,
                         iterations=iterations).derive(password.encode("utf-8"))
        try:
            raw = AESGCM(key).decrypt(iv, ciphertext, None)
        except InvalidTag as exc:
            raise WrongFilePassword(TEXT_WRONG_FILE_PASSWORD) from exc
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise ImportProblem(TEXT_NOT_DATA) from exc
    if not isinstance(payload, dict):
        raise ImportProblem(TEXT_NOT_DATA)
    return payload


def encrypt_box(payload: dict, password: str, *, iterations: int = 310_000) -> dict:
    """Το αντίστροφο του :func:`decrypt_box` (για δοκιμές και demo· ο Manager δεν γράφει
    ποτέ το .data του χρήστη)."""
    if not password:
        return {"app": "SchoolSharedData", "formatVersion": 1, "encryption": "none",
                "payload": payload}
    salt, iv = os.urandom(16), os.urandom(12)
    key = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt,
                     iterations=iterations).derive(password.encode("utf-8"))
    ciphertext = AESGCM(key).encrypt(iv, json.dumps(payload, ensure_ascii=False)
                                     .encode("utf-8"), None)
    text = lambda b: base64.b64encode(b).decode("ascii")  # noqa: E731
    return {"app": "SchoolSharedData", "formatVersion": 1, "encryption": "AES-256-GCM",
            "kdf": "PBKDF2-SHA-256", "iterations": iterations, "salt": text(salt),
            "iv": text(iv), "ciphertext": text(ciphertext)}


class SchAppsFile:
    """Ένα ανοιγμένο .data (στη μνήμη όσο είναι ανοιχτός ο διάλογος)."""

    def __init__(self, path: str | Path, payload: dict):
        self.path = str(path)
        self.payload = payload
        found = set()
        for name in ("studentsByYear", "classesByYear", "staffByYear", "teachingHoursByYear"):
            value = payload.get(name)
            if isinstance(value, dict):
                found |= {y for y in value if re.fullmatch(r"\d{4}-\d{4}", str(y))}
        self.years = sorted(found, reverse=True)
        if not self.years:
            raise ImportProblem(TEXT_NO_YEARS)
        school = payload.get("school") if isinstance(payload.get("school"), dict) else {}
        current = str(school.get("year", ""))
        self.default_year = current if current in self.years else self.years[0]

    def _by_year(self, name: str, year: str):
        value = self.payload.get(name)
        return value.get(year) if isinstance(value, dict) else None

    def _classes(self, year: str) -> list[dict]:
        value = self._by_year("classesByYear", year)
        classes = value.get("classes") if isinstance(value, dict) else None
        return [c for c in classes or [] if isinstance(c, dict)]

    def source(self, year: str) -> Source:
        source = Source(SOURCE_SCHAPPS, self.path, year)
        classes = self._classes(year)
        section_of = {str(c.get("id")): class_section(str(c.get("name", ""))) for c in classes}
        # Μαθητές.
        value = self._by_year("studentsByYear", year)
        records = value.get("students") if isinstance(value, dict) else None
        skipped: dict[str, int] = {}
        for item in records or []:
            if not isinstance(item, dict):
                continue
            surname, first = _clean(item.get("lastName")), _clean(item.get("firstName"))
            section = section_of.get(str(item.get("classId")), "")
            if not surname or not first:
                continue
            if not section:
                name = next((str(c.get("name")) for c in classes
                             if str(c.get("id")) == str(item.get("classId"))), "χωρίς τμήμα")
                skipped[name] = skipped.get(name, 0) + 1
                continue
            source.students.append(InStudent(surname, first, section,
                                             _clean(item.get("registryNumber"))))
        for name, count in skipped.items():
            source.warnings.append(f"Μαθητές στο «{name}» ({count}): δεν εισάγονται, γιατί "
                                   "δεν είναι τμήμα με τάξη και αριθμό.")
        if len(source.students) > MAX_STUDENTS:
            raise ImportProblem(f"Πάνω από {MAX_STUDENTS} μαθητές: δεν είναι σωστό αρχείο.")
        source.warnings += duplicate_am_warnings(source.students)
        # Εκπαιδευτικοί: όλοι του έτους (απόφαση χρήστη 18/12/2026), με το τμήμα
        # του οποίου είναι υπεύθυνοι.
        homeroom = {str(c.get("homeroomStaffId")): section_of[str(c.get("id"))]
                    for c in classes if c.get("homeroomStaffId")
                    and section_of.get(str(c.get("id")))}
        staff = self._by_year("staffByYear", year)
        for person in staff if isinstance(staff, list) else []:
            if not isinstance(person, dict):
                continue
            full = _clean(person.get("name")) or re.sub(
                r"^\[[^\]]*\]\s*", "", _clean(person.get("shortName")))
            surname, first = split_name(full)
            if not surname or not first:
                if full:
                    source.warnings.append(f"Ο εκπαιδευτικός «{full}» δεν έχει επώνυμο και "
                                           "όνομα στο sch-apps και δεν εισάγεται.")
                continue
            staff_id = str(person.get("id", ""))
            source.teachers.append(InTeacher(surname, first, homeroom.get(staff_id, ""),
                                             str(person.get("serviceType") or ""), staff_id,
                                             _clean(person.get("branch")),
                                             _clean(person.get("role"))))
        return source


def open_schapps(path: str | Path, password: str) -> SchAppsFile:
    data = _read(path)
    try:
        box = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ImportProblem(TEXT_NOT_DATA) from exc
    return SchAppsFile(path, decrypt_box(box, password))


# --- προεπισκόπηση και εφαρμογή: μαθητές ------------------------------------------
@dataclass
class StudentPlan:
    new: list[InStudent] = field(default_factory=list)
    #: (υπάρχων μαθητής, νέο τμήμα)
    moved: list[tuple[Student, str]] = field(default_factory=list)
    #: Δεν υπάρχουν πια στο αρχείο: προτείνονται για διαγραφή.
    missing: list[Student] = field(default_factory=list)
    unchanged: int = 0

    @property
    def empty(self) -> bool:
        return not (self.new or self.moved or self.missing)


def plan_students(existing: list[Student], incoming: list[InStudent]) -> StudentPlan:
    plan = StudentPlan()
    by_key: dict[tuple, list[Student]] = {}
    for student in existing:
        by_key.setdefault(student.key, []).append(student)
    matched: set[str] = set()
    for item in incoming:
        candidates = [s for s in by_key.get(item.key, []) if s.id not in matched]
        if not candidates:
            plan.new.append(item)
            continue
        same = next((s for s in candidates if s.section == item.section), candidates[0])
        matched.add(same.id)
        if same.section != item.section:
            plan.moved.append((same, item.section))
        else:
            plan.unchanged += 1
    plan.missing = [s for s in existing if s.id not in matched]
    return plan


def _store_transaction(fn):
    from functools import wraps
    @wraps(fn)
    def wrapped(store, *args, **kwargs):
        with store.transaction:
            return fn(store, *args, **kwargs)
    return wrapped


@_store_transaction
def apply_students(store: MessagesStore, source: Source, new: list[InStudent],
                   moved: list[tuple[Student, str]], removed: list[Student],
                   *, now: datetime | None = None) -> int:
    """Γράφει μόνο τις τσεκαρισμένες αλλαγές (μία αποθήκευση)· επιστρέφει πόσες έγιναν."""
    content = store.load()
    records = content.get(STUDENTS)
    if not isinstance(records, list):
        records = []
        content[STUDENTS] = records
    by_id = {r.get("id"): r for r in records if isinstance(r, dict)}
    for student, section in moved:
        if student.id in by_id:
            by_id[student.id]["section"] = section
    gone = {s.id for s in removed}
    records[:] = [r for r in records if isinstance(r, dict) and r.get("id") not in gone]
    for item in new:
        records.append(student_record(item.surname, item.first_name, item.section, item.am))
    content[META] = {"year": source.year, "source": source.kind,
                     "imported_at": (now or datetime.now()).isoformat(timespec="seconds")}
    if source.kind == SOURCE_SCHAPPS and source.path:
        content[SCHAPPS] = {"path": source.path}
    store.save(content)
    return len(new) + len(moved) + len(removed)


# --- προεπισκόπηση και εφαρμογή: εκπαιδευτικοί ------------------------------------
def teacher_key(surname: str, first_name: str) -> tuple[str, ...]:
    """Ίδιο πρόσωπο = ίδιες λέξεις ονοματεπωνύμου, χωρίς τόνους και κεφαλαία, σε όποια
    σειρά (το sch-apps έχει ένα πεδίο «Πλήρες Όνομα»)."""
    return tuple(sorted(name_key(f"{surname} {first_name}").split()))


@dataclass
class TeacherPlan:
    new: list[InTeacher] = field(default_factory=list)
    #: (υπάρχων λογαριασμός, εισαγόμενος με άλλο τμήμα)
    changed: list[tuple[Teacher, InTeacher]] = field(default_factory=list)
    #: Δεν υπάρχουν στο αρχείο: μένουν όπως είναι (χωρίς checkbox).
    missing: list[Teacher] = field(default_factory=list)
    unchanged: int = 0
    #: Λογαριασμός → εισαγόμενος, για όσους ταίριαξαν (κρυφά στοιχεία sch-apps).
    matched: dict[str, InTeacher] = field(default_factory=dict)
    #: (υπάρχων λογαριασμός, ρόλοι που προστίθενται): η εισαγωγή μόνο προσθέτει ρόλους.
    roles: list[tuple[Teacher, list[str]]] = field(default_factory=list)
    #: Ρόλοι των νέων λογαριασμών (κατά ``id(item)``).
    new_roles: dict[int, list[str]] = field(default_factory=dict)

    @property
    def empty(self) -> bool:
        return not (self.new or self.changed or self.roles)


def plan_teachers(existing: list[Teacher], records: list[dict],
                  incoming: list[InTeacher], role_ids=None) -> TeacherPlan:
    """``role_ids``: οι ρόλοι που υπάρχουν στον κατάλογο (None = οι προεπιλεγμένοι)·
    προτάσεις για ρόλους που σβήστηκαν αγνοούνται."""
    if role_ids is None:
        role_ids = [key for key, _name in DEFAULT_ROLES]
    role_ids = list(role_ids)
    plan = TeacherPlan()
    source_ids = {r.get("id"): r.get("schapps_id") for r in records if isinstance(r, dict)}
    by_source = {sid: t for t in existing if (sid := source_ids.get(t.id))}
    by_name: dict[tuple, list[Teacher]] = {}
    for teacher in existing:
        by_name.setdefault(teacher_key(teacher.surname, teacher.first_name), []).append(teacher)
    for item in incoming:
        teacher = by_source.get(item.source_id) if item.source_id else None
        if teacher is None or teacher.id in plan.matched:
            teacher = next((t for t in by_name.get(teacher_key(item.surname, item.first_name),
                                                   []) if t.id not in plan.matched), None)
        wanted = [r for r in role_ids if r in item.suggested_roles]
        if teacher is None:
            plan.new.append(item)
            plan.new_roles[id(item)] = wanted
            continue
        plan.matched[teacher.id] = item
        added = [r for r in wanted if r not in teacher.roles] if teacher.active else []
        moved = item.section is not None and teacher.active and item.section != teacher.section
        if moved:
            plan.changed.append((teacher, item))
        if added:
            plan.roles.append((teacher, added))
        if not moved and not added:
            plan.unchanged += 1
    plan.missing = [t for t in existing if t.id not in plan.matched]
    return plan


@dataclass(frozen=True)
class NewAccount:
    full_name: str
    username: str
    code: str


def plan_usernames(taken: set[str], new: list[InTeacher]) -> list[str]:
    """Τα ονόματα χρήστη των νέων, με τη σειρά τους (ίδια στην προεπισκόπηση και στην
    εφαρμογή, όποιοι κι αν ξετσεκαριστούν)."""
    taken = {name.lower() for name in taken}
    names = []
    for item in new:
        name = suggest_username(item.first_name, item.surname, taken)
        taken.add(name)
        names.append(name)
    return names


@_store_transaction
def apply_teachers(store: MessagesStore, plan: TeacherPlan, new: list[InTeacher],
                   changed: list[tuple[Teacher, InTeacher]],
                   roles: list[tuple[Teacher, list[str]]] = (), *,
                   usernames: list[str] | None = None,
                   iterations: int | None = None) -> list[NewAccount]:
    """Νέοι λογαριασμοί με τυχαίο 8ψήφιο αρχικό κωδικό (αλλαγή στην πρώτη σύνδεση) και
    αλλαγές τμήματος· ένας εκπαιδευτικός ανά τμήμα. Μία αποθήκευση. Επιστρέφει τους
    αρχικούς κωδικούς (εμφανίζονται μία φορά)."""
    content = store.load()
    records = content.get(TEACHERS)
    if not isinstance(records, list):
        records = []
        content[TEACHERS] = records
    by_id = {r.get("id"): r for r in records if isinstance(r, dict)}

    def take(section: str, owner: str) -> None:
        if section:
            for record in records:
                if record.get("id") != owner and record.get("section") == section:
                    record["section"] = ""

    # Κρυφά στοιχεία του sch-apps για όσους ταίριαξαν (για επόμενες εισαγωγές και ρόλους).
    for teacher_id, item in plan.matched.items():
        record = by_id.get(teacher_id)
        if record is not None and item.source_id:
            record["schapps_id"] = item.source_id
            record["service_type"] = item.service_type
            record["branch"] = item.branch
            record["staff_role"] = item.staff_role
    for teacher, added in roles:
        record = by_id.get(teacher.id)
        if record is not None:
            record["roles"] = clean_roles(content, list(record.get("roles") or []) + added)
    for teacher, item in changed:
        record = by_id.get(teacher.id)
        if record is not None and item.section is not None:
            record["section"] = item.section
            take(item.section, teacher.id)
    accounts: list[NewAccount] = []
    taken = {str(r.get("username", "")).lower() for r in records if isinstance(r, dict)}
    planned = dict(zip(map(id, plan.new), usernames or []))
    for item in new:
        username = planned.get(id(item), "")
        if not username or username in taken:
            username = suggest_username(item.first_name, item.surname, taken)
        taken.add(username)
        code = random_code()
        record = {"id": uuid.uuid4().hex, "surname": item.surname,
                  "first_name": item.first_name, "username": username,
                  "section": item.section or "", "active": True, "must_change": True,
                  "password": hash_password(code, iterations=iterations),
                  "created": datetime.now().isoformat(timespec="seconds"),
                  "last_login": None,
                  "roles": clean_roles(content, plan.new_roles.get(id(item), []))}
        if item.source_id:
            record["schapps_id"] = item.source_id
            record["service_type"] = item.service_type
            record["branch"] = item.branch
            record["staff_role"] = item.staff_role
        take(record["section"], record["id"])
        records.append(record)
        accounts.append(NewAccount(f"{item.surname} {item.first_name}", username, code))
    store.save(content)
    return accounts


def schapps_path(store: MessagesStore) -> str:
    value = store.load().get(SCHAPPS)
    return str(value.get("path", "")) if isinstance(value, dict) else ""


@_store_transaction
def remember_schapps(store: MessagesStore, path: str) -> None:
    content = store.load()
    content[SCHAPPS] = {"path": str(path)}
    store.save(content)


def accounts_text(accounts: list[NewAccount]) -> str:
    """Για «Αντιγραφή»: μία γραμμή ανά λογαριασμό, με tab (επικολλάται σε Excel/Word)."""
    lines = ["Εκπαιδευτικός\tΌνομα χρήστη\tΚωδικός"]
    lines += [f"{a.full_name}\t{a.username}\t{a.code}" for a in accounts]
    return "\n".join(lines) + "\n"


__all__ = ["InStudent", "InTeacher", "Source", "SchAppsFile", "StudentPlan", "TeacherPlan",
           "NewAccount", "ImportProblem", "WrongFilePassword", "open_schapps",
           "read_students_csv", "read_teachers_csv", "parse_students_csv",
           "parse_teachers_csv", "plan_students", "plan_teachers", "apply_students",
           "apply_teachers", "plan_usernames", "decrypt_box", "encrypt_box", "class_section", "split_name",
           "accounts_text", "schapps_path", "remember_schapps"]
