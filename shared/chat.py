"""Πλαίσια Συζητήσεων (§7.2)."""

import json
from shared.account import _req, _token
from shared.control import CHANGE_LENGTH

MAX_PAYLOAD = 65536
REQUESTS = {"open": (), "more": ("before",), "send": ("text",), "seen": ("upto",)}
ERRORS = {"busy", "gone", "unavailable", "full", "rules"}
FULL = "Ο χώρος των συζητήσεων γέμισε. Η Διεύθυνση πρέπει να σβήσει παλιά μηνύματα."


def parse(payload, limit):
    if not 0 < len(payload) <= limit:
        raise ValueError("Μέγεθος")
    try:
        data = json.loads(payload.decode())
    except (RecursionError, UnicodeError, ValueError):
        raise ValueError("JSON") from None
    if not isinstance(data, dict) or not isinstance(data.get("op"), str):
        raise ValueError("Πράξη")
    return data


def decode_request(payload):
    d = parse(payload, 4096)
    if d["op"] not in REQUESTS or not _req(d.get("req")) or not _token(d.get("token")):
        raise ValueError("Αίτηση")
    fields = ("conv", *REQUESTS[d["op"]])
    for key in fields:
        value = d.get(key)
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= (500 if key == "text" else 80):
            raise ValueError("Πεδίο")
        value.encode()
    return {k: d[k] for k in ("op", "token", "req", *fields)}


def encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()


def encode_request(op, req, token, **fields):
    payload = encode(dict(op=op, req=req, token=token, **fields))
    decode_request(payload)
    return b"SICC" + CHANGE_LENGTH.pack(len(payload)) + payload


def _message(m):
    if not isinstance(m, dict) or not all(
        isinstance(m.get(k), str) for k in ("at", "id", "conv", "text")
    ):
        return False
    if "event" in m:
        return m["event"] in ("join", "leave")
    return (
        isinstance(m.get("from"), str) and isinstance(m.get("name"), str) and 1 <= len(m["text"]) <= 500
    )


def decode_message(payload):
    d = parse(payload, MAX_PAYLOAD)
    op = d["op"]
    valid = False
    if op == "list":
        valid = isinstance(d.get("convs"), list) and all(
            isinstance(c, dict)
            and isinstance(c.get("id"), str)
            and c.get("kind") in ("direct", "group")
            and isinstance(c.get("title"), str)
            and type(c.get("unread")) is int
            and c["unread"] >= 0
            and type(c.get("members")) is int
            and (
                c.get("last") is None
                or isinstance(c["last"], dict)
                and all(isinstance(c["last"].get(k), str) for k in ("text", "at"))
            )
            for c in d["convs"]
        )
    elif op == "result":
        valid = (
            _req(d.get("req"))
            and type(d.get("ok")) is bool
            and (d["ok"] or str(d.get("error")) in ERRORS)
        )
    elif isinstance(d.get("conv"), str):
        if op == "page":
            valid = (
                isinstance(d.get("messages"), list)
                and len(d["messages"]) <= 50
                and type(d.get("more")) is bool
                and isinstance(d.get("read"), dict)
                and all(_message(m) and m["conv"] == d["conv"] for m in d["messages"])
            )
        elif op == "new":
            valid = _message(d.get("message")) and d["message"]["conv"] == d["conv"]
        elif op == "read":
            valid = all(isinstance(d.get(k), str) for k in ("by", "upto"))
        elif op == "cleared":
            valid = True
    if not valid:
        raise ValueError("Συζητήσεις")
    return d
