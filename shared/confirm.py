"""Επιβεβαίωση ακρόασης (docs/anafores.md §7.1): μηνύματα Manager ↔ Client.

- Manager → Client: ``MESSAGE_CONFIRM`` (13) με JSON
  ``{"op": "ask", "id", "q", "secs"}`` (η ερώτηση και πόσα δευτερόλεπτα ισχύει) ή
  ``{"op": "done", "id"}`` (απάντησε άλλος υπολογιστής της ίδιας αίθουσας: το παράθυρο κλείνει).
  Χωρίς αλλαγή πρωτοκόλλου σύνδεσης: παλιότερος Client το αγνοεί (άγνωστο μικρό μήνυμα).
- Client → Manager: ``SICF`` + μήκος (2 bytes) + JSON ``{"id"}`` («Ναι»), ανάμεσα στα
  heartbeat, όπως το αίτημα αλλαγής (``SICR``). Στέλνεται μόνο ως απάντηση σε ερώτηση, άρα
  μόνο σε Manager που ξέρει το μήνυμα.
"""
from __future__ import annotations

import json
import re

#: Το κείμενο της ερώτησης (απόφαση χρήστη 10/12/2026).
QUESTION = "Παρακαλώ, ακούσατε την τελευταία ανακοίνωση;"
#: Τίτλος του παραθύρου στον Client και όρος στο Ιστορικό του Client και του Manager.
TITLE = "Επιβεβαίωση ακρόασης"
#: Πόσο ισχύει ένα αίτημα (απόφαση χρήστη 9/12/2026: 2 λεπτά).
SECONDS = 120
OPS = ("ask", "done")
MAX_PAYLOAD = 512
MAX_QUESTION = 200
_ID = re.compile(r"[0-9a-f]{8,32}")


def _check_id(value) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError("Μη έγκυρο αναγνωριστικό επιβεβαίωσης")
    return value


def encode_message(op: str, ident: str, *, question: str = QUESTION,
                   seconds: int = SECONDS) -> bytes:
    """Payload του ``MESSAGE_CONFIRM`` (χωρίς header)."""
    if op not in OPS:
        raise ValueError("Άγνωστη ενέργεια επιβεβαίωσης")
    data = {"op": op, "id": _check_id(ident)}
    if op == "ask":
        if not isinstance(question, str) or not question.strip() or len(question) > MAX_QUESTION:
            raise ValueError("Μη έγκυρη ερώτηση")
        if not isinstance(seconds, int) or isinstance(seconds, bool) or not 5 <= seconds <= 3600:
            raise ValueError("Μη έγκυρη διάρκεια")
        data.update(q=question, secs=seconds)
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("Μεγάλο μήνυμα επιβεβαίωσης")
    return payload


def decode_message(payload: bytes) -> dict:
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("Μεγάλο μήνυμα επιβεβαίωσης")
    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Μη έγκυρο μήνυμα επιβεβαίωσης") from exc
    if not isinstance(data, dict) or data.get("op") not in OPS:
        raise ValueError("Μη έγκυρο μήνυμα επιβεβαίωσης")
    result = {"op": data["op"], "id": _check_id(data.get("id"))}
    if data["op"] == "ask":
        question, seconds = data.get("q"), data.get("secs")
        if not isinstance(question, str) or not question.strip() or len(question) > MAX_QUESTION:
            raise ValueError("Μη έγκυρη ερώτηση")
        if not isinstance(seconds, int) or isinstance(seconds, bool) or not 5 <= seconds <= 3600:
            raise ValueError("Μη έγκυρη διάρκεια")
        result.update(question=question, seconds=seconds)
    return result


def encode_answer(ident: str) -> bytes:
    """Payload της απάντησης «Ναι» (Client → Manager)."""
    return json.dumps({"id": _check_id(ident)}, separators=(",", ":")).encode("ascii")


def decode_answer(payload: bytes) -> str:
    if not 1 <= len(payload) <= MAX_PAYLOAD:
        raise ValueError("Μη έγκυρη απάντηση επιβεβαίωσης")
    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Μη έγκυρη απάντηση επιβεβαίωσης") from exc
    if not isinstance(data, dict):
        raise ValueError("Μη έγκυρη απάντηση επιβεβαίωσης")
    return _check_id(data.get("id"))


def countdown(seconds: float) -> str:
    """«1:24» (στρογγυλοποίηση προς τα πάνω· ποτέ αρνητικό)."""
    whole = max(0, int(-(-seconds // 1)))
    return f"{whole // 60}:{whole % 60:02d}"


__all__ = ["MAX_PAYLOAD", "QUESTION", "SECONDS", "TITLE", "countdown", "decode_answer",
           "decode_message", "encode_answer", "encode_message"]
