"""Κείμενο ζωντανής ανακοίνωσης (Α4), χωρίς Qt.

Ο Director στέλνει το κείμενο στους επιλεγμένους Clients **πριν** από τον ήχο έναρξης, ως
``MESSAGE_TEXT`` σε κομμάτια. Κάθε κομμάτι χωρά στα :data:`~shared.audio.MAX_SETTINGS_BYTES`,
ώστε παλιότερος Client να το διαβάζει ως άγνωστο μικρό μήνυμα ελέγχου και να το αγνοεί (χωρίς
αλλαγή του πρωτοκόλλου σύνδεσης, όπως στα Α1/Α2).

Κομμάτι: JSON UTF-8 ``{"id": "<12 hex>", "mode": "with"|"end", "i": k, "n": N, "t": "…"}``.

- ``with``: το κείμενο φαίνεται στο παράθυρο από την αρχή.
- ``end``: το κείμενο φαίνεται μόλις τελειώσει η ανακοίνωση.

Όριο :data:`MAX_TEXT_CHARS` χαρακτήρες (δικλίδα ασφαλείας, απόφαση χρήστη 2/12/2026· χωρίς
μετρητή στο GUI).
"""
from __future__ import annotations

import json
import secrets

MODE_NONE = "none"
MODE_WITH = "with"
MODE_END = "end"
MODES = (MODE_WITH, MODE_END)
#: Ετικέτες της επιλογής «Προβολή:» στον Director (mockup Α4).
MODE_LABELS = {MODE_NONE: "Χωρίς κείμενο", MODE_WITH: "Μαζί με την ανακοίνωση",
               MODE_END: "Στο τέλος"}
MAX_TEXT_CHARS = 5000
#: Όριο πλήθους κομματιών (5000 χαρακτήρες × 4 bytes / ~400 ανά κομμάτι = 50).
MAX_PARTS = 64
#: Bytes κειμένου ανά κομμάτι· το υπόλοιπο JSON χωρά μέσα στα 512.
CHUNK_BYTES = 400


def normalize(text: str) -> str:
    """Γραμμές με \\n, χωρίς κενά στο τέλος γραμμών και χωρίς κενά/κενές γραμμές στην αρχή
    και στο τέλος του κειμένου."""
    text = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    return "\n".join(lines).strip()


def check_text(text: str) -> str:
    """Το κείμενο όπως θα σταλεί· ValueError αν ξεπερνά το όριο."""
    text = normalize(text)
    if len(text) > MAX_TEXT_CHARS:
        raise ValueError(f"Το κείμενο ξεπερνά τους {MAX_TEXT_CHARS} χαρακτήρες.")
    return text


def new_id() -> str:
    return secrets.token_hex(6)


def _pieces(text: str) -> list[str]:
    """Κομμάτια έως CHUNK_BYTES bytes UTF-8, χωρίς να κόβεται χαρακτήρας."""
    pieces, current, size = [], [], 0
    for char in text:
        width = len(char.encode("utf-8"))
        if size + width > CHUNK_BYTES and current:
            pieces.append("".join(current))
            current, size = [], 0
        current.append(char)
        size += width
    if current or not pieces:
        pieces.append("".join(current))
    return pieces


def encode_parts(text: str, mode: str, ident: str | None = None) -> list[bytes]:
    """Τα payloads (χωρίς header) ενός κειμένου· τα frames τα φτιάχνει ``encode_text_frames``."""
    from shared.audio import MAX_SETTINGS_BYTES
    if mode not in MODES:
        raise ValueError(f"Άγνωστη προβολή κειμένου: {mode}")
    text = check_text(text)
    if not text:
        raise ValueError("Κενό κείμενο")
    ident = ident or new_id()
    pieces = _pieces(text)
    if len(pieces) > MAX_PARTS:
        raise ValueError("Το κείμενο είναι πολύ μεγάλο")
    payloads = []
    for index, piece in enumerate(pieces):
        payload = json.dumps({"id": ident, "mode": mode, "i": index, "n": len(pieces),
                              "t": piece}, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8")
        if len(payload) > MAX_SETTINGS_BYTES:      # δεν συμβαίνει με CHUNK_BYTES 400
            raise ValueError("Text payload too large")
        payloads.append(payload)
    return payloads


def decode_part(payload: bytes) -> dict:
    from shared.audio import MAX_SETTINGS_BYTES
    if len(payload) > MAX_SETTINGS_BYTES:
        raise ValueError("Text payload too large")
    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Invalid text message") from exc
    if not isinstance(data, dict) or set(data) != {"id", "mode", "i", "n", "t"}:
        raise ValueError("Invalid text message")
    ident, mode, index, count, piece = (data["id"], data["mode"], data["i"], data["n"],
                                        data["t"])
    if not isinstance(ident, str) or not 1 <= len(ident) <= 32 or mode not in MODES \
            or not isinstance(index, int) or not isinstance(count, int) \
            or isinstance(index, bool) or isinstance(count, bool) \
            or not 1 <= count <= MAX_PARTS or not 0 <= index < count \
            or not isinstance(piece, str):
        raise ValueError("Invalid text message")
    return data


class TextAssembler:
    """Συναρμολογεί τα κομμάτια· ``feed`` επιστρέφει {id, mode, text} όταν ολοκληρωθεί.

    Νέο ``id`` πετά ό,τι είχε μείνει μισό από το προηγούμενο.
    """

    def __init__(self):
        self._id: str | None = None
        self._mode = MODE_WITH
        self._parts: dict[int, str] = {}
        self._count = 0

    def feed(self, payload: bytes) -> dict | None:
        data = decode_part(payload)
        if data["id"] != self._id or data["n"] != self._count or data["mode"] != self._mode:
            self._id, self._mode, self._count, self._parts = (data["id"], data["mode"],
                                                              data["n"], {})
        self._parts[data["i"]] = data["t"]
        if len(self._parts) < self._count:
            return None
        text = "".join(self._parts[index] for index in range(self._count))
        result = {"id": self._id, "mode": self._mode, "text": text[:MAX_TEXT_CHARS]}
        self._id, self._parts, self._count = None, {}, 0
        return result


__all__ = ["MAX_TEXT_CHARS", "MODES", "MODE_END", "MODE_LABELS", "MODE_NONE", "MODE_WITH",
           "TextAssembler", "check_text", "decode_part", "encode_parts", "new_id", "normalize"]
