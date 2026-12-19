"""Κατάσταση λογαριασμού Client. Κωδικοί και token μόνο στη μνήμη."""
import secrets
import threading
import time
from shared.control import encode_account_request

class AccountState:
    def __init__(self, *, clock=time.monotonic):
        from client.chat import Chat
        self.chat = Chat(self)
        self.clock = clock
        self.lock = threading.RLock()
        self.send = None
        self.enabled = False
        self.available = False
        self.connected = False
        self.token = None
        self.me = None
        self.first = False
        self.pending = None
        self.error = None
        self.locked_until = None
        self.ask = None
        self.notice = None
        self.last_activity = clock()
        self.lost = None
        self.revision = 0

    def snapshot(self):
        with self.lock:
            return dict(enabled=self.enabled, available=self.available, connected=self.connected,
                        me=self.me, first=self.first, pending=self.pending is not None,
                        error=self.error, locked=self.locked_until is not None and
                        self.clock() < self.locked_until, ask=self.ask, notice=self.notice,
                        revision=self.revision)

    def request(self, op, **fields):
        with self.lock:
            if not self.connected or not self.available or self.pending or not self.send:
                return False
            if op != "login":
                if self.token is None:
                    return False
                fields["token"] = self.token
            req = secrets.token_hex(12)
            try:
                if op in ("login", "resume"):
                    fields["chat"] = True
                frame = encode_account_request(op, req, **fields)
            except ValueError:
                return False
            if not self.send(frame):
                return False
            self.pending = (req, op)
            if op == "logout":
                self._clear()
            self.error = None
            self.revision += 1
            return True

    def _clear(self):
        self.chat.clear()
        self.token = self.me = self.ask = None
        self.first = False

    def begin_connection(self, send):
        with self.lock:
            self.send = send
            self.enabled = self.available = self.connected = False
            self.revision += 1

    def disconnect(self):
        with self.lock:
            self.chat.clear()
            self.send = None
            self.connected = self.available = False
            self.pending = None
            self.lost = self.clock()
            self.revision += 1

    def message(self, d):
        with self.lock:
            if "chat_frame" in d:
                if self.me and not self.first and self.token:
                    self.chat.receive(d["chat_frame"])
                return
            op = d["op"]
            if op == "state":
                self.connected = True
                self.enabled, self.available = d["enabled"], d["available"]
                if self.error == "locked":
                    self.locked_until = self.error = None
                if not self.available:
                    self._clear()
                elif self.token and self.lost is not None:
                    if self.clock()-self.lost < 60:
                        self.request("resume")
                    else:
                        self._clear()
                self.lost = None
            elif op == "result":
                if not self.pending or self.pending[0] != d["req"]:
                    return
                _, action = self.pending
                self.pending = None
                if d["ok"]:
                    self.error = None
                    if "token" in d:
                        self.token = d["token"]
                    if "me" in d:
                        self.me = d["me"]
                    self.first = d.get("must_change", False)
                    if action == "stay":
                        self.ask = None
                        self.notice = ("stay", self.clock()+5)
                    elif action == "login":
                        self.notice = None
                    self.last_activity = self.clock()
                else:
                    self.error = d["error"]
                    if d["error"] == "locked":
                        self.locked_until = self.clock()+900
                    if action == "resume":
                        self._clear()
            elif op == "out":
                previous = self.me
                self._clear()
                self.pending = None
                self.notice = (d["reason"], previous)
            elif op == "me":
                if self.token:
                    self.me = d["me"]
            elif op == "ask" and self.token:
                self.ask = {**d, "deadline": self.clock()+d["secs"]}
            self.revision += 1

    def activity(self):
        self.last_activity = self.clock()

    def tick(self):
        with self.lock:
            if self.lost is not None and self.clock()-self.lost >= 60:
                self._clear()
            if self.notice and self.notice[0] == "stay" and self.clock() >= self.notice[1]:
                self.notice = None
                self.revision += 1
            if self.me and not self.first and self.me["exit"]["at"] is None and self.clock()-self.last_activity >= 240:
                self.request("idle")
            if self.locked_until and self.clock() >= self.locked_until:
                self.locked_until = None
                self.error = None
                self.revision += 1
