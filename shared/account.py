"""Πρωτόκολλο λογαριασμού (§7.3ε), χωρίς Qt ή καταγραφή διαπιστευτηρίων."""
import json
import re

MAX_PAYLOAD = 8192
REQUESTS = {"login": ("user", "pass"), "first": ("token", "pass"),
            "change": ("token", "old", "pass"), "stay": ("token",),
            "idle": ("token",), "logout": ("token",), "resume": ("token",)}
ERRORS = {"wrong", "locked", "disabled", "unavailable", "rules", "busy"}
REASONS = {"period", "idle", "kicked", "password", "disabled", "deleted", "revoked", "off"}

def _str(value, limit=256):
    return isinstance(value, str) and len(value) <= limit

def _token(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None

def _req(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{8,64}", value) is not None

def _me(value):
    return (isinstance(value, dict) and all(_str(value.get(k)) for k in
            ("name", "username", "section", "since")) and
            isinstance(value.get("roles"), list) and len(value["roles"]) <= 100 and
            all(_str(r, 80) for r in value["roles"]) and
            isinstance(value.get("exit"), dict) and
            (value["exit"].get("at") is None or _str(value["exit"]["at"], 5)) and
            _str(value["exit"].get("label")))

def _parse(payload):
    if not 1 <= len(payload) <= MAX_PAYLOAD:
        raise ValueError("Μη έγκυρο μέγεθος λογαριασμού")
    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError):
        raise ValueError("Μη έγκυρο μήνυμα λογαριασμού") from None
    if not isinstance(data, dict):
        raise ValueError("Μη έγκυρο μήνυμα λογαριασμού")
    return data

def decode_request(payload):
    d = _parse(payload)
    op = d.get("op")
    if not isinstance(op, str) or op not in REQUESTS or not _req(d.get("req")):
        raise ValueError("Μη έγκυρη αίτηση λογαριασμού")
    for k in REQUESTS[op]:
        if not (_token(d.get(k)) if k == "token" else _str(d.get(k))):
            raise ValueError("Μη έγκυρη αίτηση λογαριασμού")
    result = {k: d[k] for k in ("op", "req", *REQUESTS[op])}
    if op in ("login", "resume") and d.get("chat") is True:
        result["chat"] = True
    return result

def decode_message(payload):
    d = _parse(payload)
    op = d.get("op")
    valid = False
    if op == "state":
        valid = all(type(d.get(k)) is bool for k in ("enabled", "available"))
    elif op == "result":
        valid = (_req(d.get("req")) and type(d.get("ok")) is bool and
                 (d["ok"] or isinstance(d.get("error"), str) and d["error"] in ERRORS) and
                 ("token" not in d or _token(d["token"])) and
                 ("must_change" not in d or type(d["must_change"]) is bool) and
                 ("me" not in d or _me(d["me"])) and
                 ("until" not in d or _str(d["until"])))
    elif op == "me":
        valid = _me(d.get("me"))
    elif op == "ask":
        valid = (type(d.get("secs")) is int and 0 < d["secs"] <= 120 and
                 all(_str(d.get(k), 20) for k in ("period", "ends", "next")))
    elif op == "out":
        valid = isinstance(d.get("reason"), str) and d["reason"] in REASONS
    if not valid:
        raise ValueError("Μη έγκυρο μήνυμα λογαριασμού")
    return d

def _encode(data, check):
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    check(payload)
    return payload

def encode_request(op, req, **fields):
    return _encode(dict(op=op, req=req, **fields), decode_request)

def encode_message(op, **fields):
    return _encode(dict(op=op, **fields), decode_message)
