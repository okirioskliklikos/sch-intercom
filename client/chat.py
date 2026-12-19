"""Προσωρινή κατάσταση Συζητήσεων του συνδεδεμένου χρήστη."""

import secrets
from shared.chat import encode_request


class Chat:
    def __init__(self, account):
        self.account = account
        self.revision = 0
        self.clear()

    def clear(self):
        self.rows = []
        self.times = {}
        self.reload = set()
        self.ready = False
        self.me = self.notice = self.error = None
        self.last_notice = float("-inf")
        self.pages, self.more, self.read, self.names, self.pending = {}, {}, {}, {}, {}
        self.drafts = {}
        self.revision += 1

    def request(self, op, conv, **fields):
        a = self.account
        with a.lock:
            if not (self.ready and a.send and a.token and a.available and a.connected):
                return False
            req = secrets.token_hex(12)
            try:
                frame = encode_request(op, req, a.token, conv=conv, **fields)
            except ValueError:
                return False
            if not a.send(frame):
                return False
            self.pending[req] = op, conv
            return True

    def receive(self, d):
        op, key = d["op"], d.get("conv")
        if op == "list":
            self.ready = True
            self.me = d.get("me")
            self.rows = d["convs"]
            for row in self.rows:
                row.setdefault("summary", "")
                row.setdefault("auto_delete", True)
                row.setdefault("cleared_at", None)
                row.setdefault("last", None)
            live = {c["id"] for c in self.rows}
            for cache in (self.pages, self.more, self.read, self.names, self.drafts):
                for k in cache.keys() - live:
                    del cache[k]
        elif op == "page":
            self.times[key] = d.get("times", {})
            self.pages[key] = d["messages"] + (self.pages.get(key, []) if d.get("older") else [])
            self.read[key], self.names[key], self.more[key] = d["read"], d.get("names", {}), d["more"]
        elif op == "new":
            m = d["message"]
            if key in self.pages:
                self.pages[key] = self.pages[key] + [m]
            now = self.account.clock()
            if m.get("from") not in (None, self.me) and now - self.last_notice >= 30:
                self.notice, self.last_notice = key, now
        elif op == "cleared":
            self.reload.add(key)
            self.drafts.pop(key, None)
            for cache in (self.pages, self.read, self.names, self.more, self.times):
                cache.pop(key, None)
        elif op == "read":
            self.times.setdefault(key, {})[d["by"]] = d.get("at", "")
            self.read.setdefault(key, {})[d["by"]] = d["upto"]
        elif op == "result":
            action, key = self.pending.pop(d["req"], (None, None))
            if action == "send":
                self.error = d.get("error")
                if d["ok"]:
                    self.drafts.pop(key, None)
        self.revision += 1
