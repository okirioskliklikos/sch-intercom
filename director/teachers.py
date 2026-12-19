"""Λογαριασμοί εκπαιδευτικών της σελίδας «Μηνύματα» (docs/anafores.md §3, §7).

Λογική χωρίς Qt. Οι λογαριασμοί είναι η ενότητα ``teachers`` του κρυπτογραφημένου
``messages.sicm`` (:mod:`director.messages_store`). Αποφάσεις χρήστη 18/12/2026:

- **Αρχικός κωδικός:** τυχαίος 8ψήφιος, μόνο αριθμοί. Ο εκπαιδευτικός τον αλλάζει
  υποχρεωτικά στην πρώτη σύνδεση (``must_change``).
- **Κωδικός εκπαιδευτικού:** τουλάχιστον 6 χαρακτήρες, τουλάχιστον ένας γράμμα
  (:func:`teacher_password_problem`, για τη σύνδεση στον Client).
- **Όνομα χρήστη:** πρώτο γράμμα του ονόματος και το επώνυμο σε λατινικά, χωρίς τελεία,
  π.χ. «eathanasiou»· αν υπάρχει ήδη, αριθμός στο τέλος («eathanasiou2»).
- **Ένας εκπαιδευτικός ανά τμήμα:** όταν ένα τμήμα δίνεται σε άλλον, ο προηγούμενος
  μένει χωρίς τμήμα. Η απενεργοποίηση αφαιρεί το τμήμα· η επανενεργοποίηση δεν το
  επιστρέφει.

Οι κωδικοί φυλάγονται μόνο ως hash (PBKDF2-HMAC-SHA256, τυχαίο salt).
"""
from __future__ import annotations
from director.messages_store import transactional

from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
import hmac
import re
import secrets
import unicodedata
import uuid

from director.messages_store import MessagesError, MessagesStore
from director.teacher_roles import clean_roles

SECTION = "teachers"
CODE_DIGITS = 8
MIN_TEACHER_PASSWORD = 6
HASH_ITERATIONS = 310_000
USERNAME_MAX = 32
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,31}$")

TEXT_NO_SURNAME = "Γράψτε το επώνυμο."
TEXT_NO_FIRST = "Γράψτε το όνομα."
TEXT_USERNAME = ("Το όνομα χρήστη θέλει 2–32 λατινικά πεζά γράμματα ή αριθμούς "
                 "(επιτρέπονται και . _ -).")
TEXT_USERNAME_TAKEN = "Το όνομα χρήστη «{}» υπάρχει ήδη."
TEXT_CODE = (f"Ο αρχικός κωδικός θέλει {CODE_DIGITS} αριθμούς ή τουλάχιστον "
             "6 χαρακτήρες με ένα γράμμα.")
TEXT_PW_SHORT = f"Ο κωδικός θέλει τουλάχιστον {MIN_TEACHER_PASSWORD} χαρακτήρες."
TEXT_PW_LETTER = "Ο κωδικός θέλει τουλάχιστον ένα γράμμα."
TEXT_SECTION = "Το τμήμα θέλει έως 8 γράμματα ή αριθμούς (π.χ. Α1, ΣΤ2)."

WEEKDAYS = ("Δευτέρα", "Τρίτη", "Τετάρτη", "Πέμπτη", "Παρασκευή", "Σάββατο", "Κυριακή")


# --- κείμενα και κανόνες -----------------------------------------------------------
def random_code() -> str:
    """Τυχαίος αρχικός κωδικός: 8 ψηφία (απόφαση χρήστη 18/12/2026)."""
    return f"{secrets.randbelow(10 ** CODE_DIGITS):0{CODE_DIGITS}d}"


def code_problem(code: str) -> str | None:
    """Αρχικός κωδικός: ο αυτόματος είναι 8 ψηφία· αυτός που γράφει ο διευθυντής
    μπορεί να είναι 8 ψηφία ή ≥6 χαρακτήρες με ≥1 γράμμα (απόφαση χρήστη 18/12/2026)."""
    if len(code) == CODE_DIGITS and code.isascii() and code.isdigit():
        return None
    return None if teacher_password_problem(code) is None else TEXT_CODE


def teacher_password_problem(password: str) -> str | None:
    """Κωδικός που ορίζει ο εκπαιδευτικός: ≥6 χαρακτήρες με ≥1 γράμμα."""
    if len(password) < MIN_TEACHER_PASSWORD:
        return TEXT_PW_SHORT
    if not any(ch.isalpha() for ch in password):
        return TEXT_PW_LETTER
    return None


def _strip_accents(text: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", text)
                   if unicodedata.category(ch) != "Mn")


_DIGRAPHS = {"ου": "ou", "ει": "ei", "οι": "oi", "αι": "ai", "γγ": "ng", "γκ": "gk",
             "γξ": "nx", "γχ": "nch", "ντ": "nt", "τσ": "ts", "τζ": "tz"}
_LETTERS = {"α": "a", "β": "v", "γ": "g", "δ": "d", "ε": "e", "ζ": "z", "η": "i", "θ": "th",
            "ι": "i", "κ": "k", "λ": "l", "μ": "m", "ν": "n", "ξ": "x", "ο": "o", "π": "p",
            "ρ": "r", "σ": "s", "ς": "s", "τ": "t", "υ": "y", "φ": "f", "χ": "ch", "ψ": "ps",
            "ω": "o"}
#: Μετά από αυτά το αυ/ευ γίνεται af/ef (ΕΛΟΤ 743), αλλιώς av/ev.
_VOICELESS = set("θκξπστφχψς")


def transliterate(text: str) -> str:
    """Ελληνικά → λατινικά πεζά (περίπου ΕΛΟΤ 743) για ονόματα χρήστη· κρατά μόνο a-z0-9."""
    plain = _strip_accents(text).lower()
    out = []
    i = 0
    while i < len(plain):
        pair = plain[i:i + 2]
        if pair in ("αυ", "ευ", "ηυ"):
            nxt = plain[i + 2:i + 3]
            vowel = _LETTERS[pair[0]]
            out.append(vowel + ("f" if (not nxt or nxt in _VOICELESS) else "v"))
            i += 2
            continue
        if pair == "μπ":
            start = i == 0 or not plain[i - 1].isalpha()
            out.append("b" if start else "mp")
            i += 2
            continue
        if pair in _DIGRAPHS:
            out.append(_DIGRAPHS[pair])
            i += 2
            continue
        ch = plain[i]
        out.append(_LETTERS.get(ch, ch))
        i += 1
    return re.sub(r"[^a-z0-9]", "", "".join(out))


def suggest_username(first_name: str, surname: str, taken: set[str] | None = None) -> str:
    """Πρώτο γράμμα ονόματος + επώνυμο, π.χ. Ελένη Αθανασίου → «eathanasiou»
    (απόφαση χρήστη 18/12/2026)· με αριθμό στο τέλος αν υπάρχει ήδη."""
    base = (transliterate(first_name)[:1] + transliterate(surname))[:USERNAME_MAX - 2]
    if len(base) < 2:
        base = (base + "user")[:USERNAME_MAX - 2]
    taken = {name.lower() for name in (taken or set())}
    if base not in taken:
        return base
    number = 2
    while f"{base}{number}" in taken:
        number += 1
    return f"{base}{number}"


#: Λατινικά που μοιάζουν με ελληνικά κεφαλαία: «A1» γίνεται «Α1».
_LOOKALIKE = str.maketrans("ABEZHIKMNOPTYX", "ΑΒΕΖΗΙΚΜΝΟΡΤΥΧ")


def normalize_section(text: str) -> str:
    """Κεφαλαία, χωρίς κενά και τόνους, λατινικά που μοιάζουν → ελληνικά («α1» → «Α1»)."""
    return _strip_accents("".join(text.split())).upper().translate(_LOOKALIKE)


def section_problem(section: str) -> str | None:
    if section and (len(section) > 8 or not section.isalnum()):
        return TEXT_SECTION
    return None


def sort_key(text: str) -> str:
    return _strip_accents(text).casefold()


# --- κωδικοί ----------------------------------------------------------------------
def hash_password(password: str, *, iterations: int | None = None) -> dict:
    iterations = iterations or HASH_ITERATIONS
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return {"kdf": "pbkdf2-sha256", "iterations": iterations, "salt": salt.hex(),
            "hash": digest.hex()}


def verify_password(password: str, record) -> bool:
    try:
        salt = bytes.fromhex(record["salt"])
        expected = bytes.fromhex(record["hash"])
        iterations = int(record["iterations"])
    except (KeyError, TypeError, ValueError):
        return False
    if record.get("kdf") != "pbkdf2-sha256" or not 1_000 <= iterations <= 10_000_000:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(digest, expected)


# --- τελευταία σύνδεση --------------------------------------------------------------
def last_login_text(login, now: datetime | None = None) -> str:
    """«σήμερα 08:12 · Α1 · Board1», «χθες 12:41 · …», «Τρίτη 15/12 · …» ή «—»."""
    if not isinstance(login, dict):
        return "—"
    try:
        when = datetime.fromisoformat(login["at"])
    except (KeyError, TypeError, ValueError):
        return "—"
    now = now or datetime.now()
    if when.date() == now.date():
        day = f"σήμερα {when:%H:%M}"
    elif when.date() == (now - timedelta(days=1)).date():
        day = f"χθες {when:%H:%M}"
    else:
        day = f"{WEEKDAYS[when.weekday()]} {when:%d/%m}"
    parts = [day] + [str(login[key]) for key in ("room", "pc") if login.get(key)]
    return " · ".join(parts)


# --- μοντέλο ----------------------------------------------------------------------
@dataclass(frozen=True)
class Teacher:
    id: str
    surname: str
    first_name: str
    username: str
    section: str
    active: bool
    must_change: bool
    last_login: dict | None
    #: ``id`` ρόλων (:mod:`director.teacher_roles`), με τη σειρά του καταλόγου.
    roles: tuple[str, ...] = ()

    @property
    def full_name(self) -> str:
        return f"{self.surname} {self.first_name}".strip()

    @classmethod
    def from_record(cls, record: dict) -> "Teacher":
        return cls(id=record["id"], surname=record.get("surname", ""),
                   first_name=record.get("first_name", ""), username=record["username"],
                   section=record.get("section", ""), active=bool(record.get("active", True)),
                   must_change=bool(record.get("must_change", True)),
                   last_login=record.get("last_login"),
                   roles=tuple(str(r) for r in record.get("roles") or []))


class Teachers:
    """Οι λογαριασμοί στο ``messages.sicm``. Κάθε αλλαγή αποθηκεύεται αμέσως."""

    def __init__(self, store: MessagesStore):
        self.store = store

    # --- ανάγνωση -----------------------------------------------------------------
    def _load(self) -> tuple[dict, list[dict]]:
        content = self.store.load()
        records = content.get(SECTION)
        if not isinstance(records, list):
            records = []
            content[SECTION] = records
        records[:] = [r for r in records if isinstance(r, dict) and "id" in r and "username" in r]
        return content, records

    def all(self) -> list[Teacher]:
        """Ενεργοί πρώτα, μετά οι απενεργοποιημένοι· αλφαβητικά κατά επώνυμο, όνομα."""
        _content, records = self._load()
        teachers = [Teacher.from_record(r) for r in records]
        return sorted(teachers, key=lambda t: (not t.active, sort_key(t.surname),
                                               sort_key(t.first_name), t.username))

    def get(self, teacher_id: str) -> Teacher:
        for teacher in self.all():
            if teacher.id == teacher_id:
                return teacher
        raise MessagesError("Ο εκπαιδευτικός δεν υπάρχει")

    def credential_revision(self, teacher_id: str) -> str:
        """Εσωτερικός δείκτης αλλαγής κωδικού, ποτέ στο πρωτόκολλο."""
        _, records = self._load()
        return self._find(records, teacher_id)["password"]["salt"]

    def usernames(self, except_id: str | None = None) -> set[str]:
        return {t.username.lower() for t in self.all() if t.id != except_id}

    def section_holder(self, section: str, except_id: str | None = None) -> Teacher | None:
        section = normalize_section(section)
        if not section:
            return None
        for teacher in self.all():
            if teacher.id != except_id and teacher.section == section:
                return teacher
        return None

    def sections(self) -> list[str]:
        """Προτάσεις στο πεδίο «Τμήμα»: τα τμήματα των μαθητών και όσα έχουν ήδη
        εκπαιδευτικό, με τη σειρά των τάξεων (Α1 … ΣΤ2)."""
        from director.students import Students, sort_sections
        found = {t.section for t in self.all() if t.section}
        return sort_sections(found | set(Students(self.store).sections()))

    def sections_without_teacher(self) -> list[str]:
        """Τμήματα με μαθητές χωρίς ενεργό εκπαιδευτικό («Τμήμα χωρίς εκπαιδευτικό»)."""
        from director.students import Students, sort_sections
        held = {t.section for t in self.all() if t.section and t.active}
        return sort_sections(set(Students(self.store).sections()) - held)

    # --- έλεγχος στοιχείων --------------------------------------------------------
    def problem(self, surname: str, first_name: str, username: str, section: str,
                *, except_id: str | None = None) -> str | None:
        if not surname.strip():
            return TEXT_NO_SURNAME
        if not first_name.strip():
            return TEXT_NO_FIRST
        if not USERNAME_RE.match(username):
            return TEXT_USERNAME
        if username.lower() in self.usernames(except_id):
            return TEXT_USERNAME_TAKEN.format(username)
        return section_problem(normalize_section(section))

    # --- αλλαγές ------------------------------------------------------------------
    def _find(self, records: list[dict], teacher_id: str) -> dict:
        for record in records:
            if record["id"] == teacher_id:
                return record
        raise MessagesError("Ο εκπαιδευτικός δεν υπάρχει")

    @staticmethod
    def _take_section(records: list[dict], section: str, owner_id: str) -> None:
        """Ένας εκπαιδευτικός ανά τμήμα: ο προηγούμενος μένει χωρίς τμήμα."""
        if not section:
            return
        for record in records:
            if record["id"] != owner_id and record.get("section") == section:
                record["section"] = ""

    @transactional
    def add(self, surname: str, first_name: str, username: str, section: str,
            code: str, roles=()) -> Teacher:
        username = username.strip().lower()
        problem = self.problem(surname, first_name, username, section) or code_problem(code)
        if problem:
            raise MessagesError(problem)
        content, records = self._load()
        section = normalize_section(section)
        record = {"id": uuid.uuid4().hex, "surname": surname.strip(),
                  "first_name": first_name.strip(), "username": username,
                  "section": section, "active": True, "must_change": True,
                  "password": hash_password(code),
                  "created": datetime.now().isoformat(timespec="seconds"),
                  "last_login": None, "roles": clean_roles(content, roles)}
        self._take_section(records, section, record["id"])
        records.append(record)
        self.store.save(content)
        return Teacher.from_record(record)

    @transactional
    def update(self, teacher_id: str, surname: str, first_name: str, username: str,
               section: str, roles=None) -> Teacher:
        """``roles=None``: οι ρόλοι μένουν όπως είναι."""
        username = username.strip().lower()
        problem = self.problem(surname, first_name, username, section, except_id=teacher_id)
        if problem:
            raise MessagesError(problem)
        content, records = self._load()
        record = self._find(records, teacher_id)
        section = normalize_section(section) if record.get("active", True) else ""
        record.update(surname=surname.strip(), first_name=first_name.strip(),
                      username=username, section=section)
        if roles is not None:
            record["roles"] = clean_roles(content, roles)
        self._take_section(records, section, teacher_id)
        self.store.save(content)
        return Teacher.from_record(record)

    @transactional
    def set_code(self, teacher_id: str, code: str) -> None:
        """Νέος αρχικός κωδικός (ξεχασμένος κωδικός): αλλαγή στην επόμενη σύνδεση."""
        problem = code_problem(code)
        if problem:
            raise MessagesError(problem)
        content, records = self._load()
        record = self._find(records, teacher_id)
        record["password"] = hash_password(code)
        record["must_change"] = True
        self.store.save(content)

    @transactional
    def set_active(self, teacher_id: str, active: bool) -> None:
        """Απενεργοποίηση: δεν συνδέεται και χάνει το τμήμα του (δεν επιστρέφει μετά)."""
        content, records = self._load()
        record = self._find(records, teacher_id)
        record["active"] = bool(active)
        if not active:
            record["section"] = ""
        self.store.save(content)

    @transactional
    def delete(self, teacher_id: str) -> None:
        content, records = self._load()
        record = self._find(records, teacher_id)
        records.remove(record)
        self.store.save(content)

    # --- για τη σύνδεση στον Client (επόμενο PR) ------------------------------------
    def authenticate(self, username: str, password: str, *, include_disabled=False) -> Teacher | None:
        """Σωστός κωδικός· προαιρετικά επιστρέφει και απενεργοποιημένο λογαριασμό."""
        _content, records = self._load()
        wanted = username.strip().lower()
        for record in records:
            if record["username"].lower() == wanted:
                if verify_password(password, record.get("password")):
                    if record.get("active", True) or include_disabled:
                        return Teacher.from_record(record)
                return None
        hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), b"\0" * 16, HASH_ITERATIONS)
        return None

    @transactional
    def set_own_password(self, teacher_id: str, password: str) -> None:
        """Ο εκπαιδευτικός ορίζει δικό του κωδικό (≥6, ≥1 γράμμα)."""
        problem = teacher_password_problem(password)
        if problem:
            raise MessagesError(problem)
        content, records = self._load()
        record = self._find(records, teacher_id)
        record["password"] = hash_password(password)
        record["must_change"] = False
        self.store.save(content)

    @transactional
    def record_login(self, teacher_id: str, room: str = "", pc: str = "",
                     when: datetime | None = None) -> None:
        content, records = self._load()
        record = self._find(records, teacher_id)
        record["last_login"] = {"at": (when or datetime.now()).isoformat(timespec="seconds"),
                                "room": room, "pc": pc}
        self.store.save(content)


__all__ = ["Teacher", "Teachers", "random_code", "code_problem", "teacher_password_problem",
           "suggest_username", "transliterate", "normalize_section", "last_login_text",
           "hash_password", "verify_password"]
