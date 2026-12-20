"""Συνεδρίες εκπαιδευτικών, αποκλειστικά στη μνήμη του Manager (§7.3ε)."""
from datetime import datetime, timedelta
from collections import defaultdict, deque
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from contextlib import contextmanager
from director.teachers import Teacher, Teachers, teacher_password_problem
from director.teacher_roles import TeacherRoles
from director.teaching_hours import TeachingHours
from director.messages_store import MessagesError
from shared.audio import encode_account

class Accounts:
    def __init__(self, store, broadcaster, *, enabled=lambda: True, clock=datetime.now,
                 monotonic=time.monotonic, approved=lambda cid: True):
        self.store, self.broadcast, self.enabled = store, broadcaster, enabled
        self.clock, self.monotonic, self.approved = clock, monotonic, approved
        self.teachers = Teachers(store)
        self.hours = TeachingHours(store)
        self.sessions = {}
        self.failures = defaultdict(int)
        self.locks = {}
        self.pc_failures = defaultdict(deque)
        self.pc_locks = {}
        self.pending = set()
        self.pending_lock = threading.Lock()
        self.closed = False
        self.chat_slots = threading.BoundedSemaphore(64)
        self.lock = threading.RLock()
        self.work = ThreadPoolExecutor(max_workers=1, thread_name_prefix="teacher-account")
        self.last_state = None
        self._next_tick = 0
        self._view = ((), {})
        from director.chats import Chats
        self.chats = Chats(self)
        store.submit_forget = self.work.submit
        broadcaster.on_account = self.submit
        broadcaster.join_hooks.append(self.join)
        broadcaster.account_disconnect = self.disconnect

    def state(self):
        enabled = bool(self.enabled())
        return dict(enabled=enabled, available=enabled and self.store.unlocked)

    def join(self, cid, room):
        return [encode_account("state", **self.state())]

    def _send(self, cid, op, **fields):
        self.broadcast.send_to([cid], encode_account(op, **fields))

    def submit(self, cid, room, pc, data, reply):
        # Ούτε PBKDF2 ούτε εγγραφή στο νήμα heartbeat. Μία εκκρεμής ανά PC.
        if data.get("chat_frame"):
            from shared.audio import encode_chat
            if self.closed:
                return
            if not self.chat_slots.acquire(blocking=False):
                reply(encode_chat("result",req=data["req"],ok=False,error="busy"))
                return
            def handle():
                try:
                    fields = {k:v for k,v in data.items() if k not in ("req","chat_frame")}
                    error = self.chats.run(cid=cid, **fields)
                except Exception:
                    error = "unavailable"
                finally:
                    self.chat_slots.release()
                reply(encode_chat("result", req=data["req"], ok=error is None, error=error))
            self.work.submit(handle)
            return
        with self.pending_lock:
            if self.closed:
                return
            if cid in self.pending:
                reply(encode_account("result", req=data["req"], ok=False, error="busy"))
                return
            self.pending.add(cid)
        def run():
            try:
                result = self.request(cid, room, pc, data)
                reply(encode_account("result", req=data["req"], **result))
                if result["ok"] and data["op"] in ("login", "first", "resume"):
                    self.chats.sent.pop(cid, None)
                    self.chats.changed()
            except Exception:
                reply(encode_account("result", req=data["req"], ok=False, error="unavailable"))
            finally:
                with self.pending_lock:
                    self.pending.discard(cid)
        self.work.submit(run)

    def _log(self, session, event, teacher_id=None, *, batch=None):
        content = self.store.load() if batch is None else batch
        log = content.setdefault("logins", [])
        row = dict(teacher_id=teacher_id or session.get("teacher_id"), at=self.clock().isoformat(timespec="seconds"),
                   room=session["room"], pc=session["pc"], event=event)
        if event == "failed" and session.get("username"):
            row["username"] = session["username"]
        log.append(row)
        del log[:-5000]
        if batch is None:
            self.store.save(content)

    def _period(self, session, *, after=None):
        periods = self.hours.remaining(self.clock() if after is None else after)
        session["period"], session["ends"] = periods[0] if periods else (None, None)
        session["asked"] = False

    def _me(self, session):
        teacher = self.teachers.get(session["teacher_id"])
        roles = {r.id: r.name for r in TeacherRoles(self.store).all()}
        return self._profile(session, teacher, roles)

    @staticmethod
    def _profile(session, teacher, roles):
        ends = session["ends"]
        return dict(name=teacher.full_name, username=teacher.username,
                    section=teacher.section, roles=[roles[r] for r in teacher.roles if r in roles],
                    since=session["since"], exit={"at": ends.strftime("%H:%M") if ends else None,
                    "label": f"στο τέλος της {session['period']}ης ώρας" if ends else
                    "μετά από 4 λεπτά χωρίς χρήση (εκτός ωραρίου)"})

    def _result(self, session, *, token=True):
        session["me"] = self._me(session)
        result = dict(ok=True, must_change=session["first"], me=session["me"])
        if token:
            result["token"] = session["token"]
        return result

    def _record(self, session):
        self.teachers.record_login(session["teacher_id"], session["room"], session["pc"], self.clock())
        self._log(session, "in")

    def _end(self, cid, reason, *, notify=True, batch=None):
        s = self.sessions.pop(cid, None)
        if not s:
            return
        self.chats.rates.pop(s["token"], None)
        self.chats.sent.pop(cid, None)
        if not s["first"] and self.store.unlocked:
            self._log(s, reason if reason in ("idle", "period", "out") else "kicked", batch=batch)
        if notify and reason != "out":
            self._send(cid, "out", reason=reason)

    def disconnect(self, cid):
        # Δεν περιμένουμε για κωδικό στο νήμα δικτύου.
        if not self.closed:
            self.work.submit(self._disconnect, cid)

    def _disconnect(self, cid):
        with self._changing():
            if cid in self.sessions:
                self.sessions[cid]["lost"] = self.monotonic()

    def kick(self, teacher_id, reason="kicked"):
        with self._changing():
            for cid, s in list(self.sessions.items()):
                if s["teacher_id"] == teacher_id:
                    self._end(cid, reason)

    def unlock(self, username, *, notify=False):
        with self._changing():
            self.locks.pop(username, None)
            self.failures.pop(username, None)
            if notify:
                for cid, _ in self.broadcast.clients_snapshot():
                    self._send(cid, "state", **self.state())

    @contextmanager
    def _changing(self):
        # Το Qt διαβάζει μόνο ολοκληρωμένες, αμετάβλητες εκδόσεις.
        with self.lock:
            try:
                yield
            finally:
                self._view = (tuple((s["teacher_id"], s["room"], s["pc"])
                                    for s in self.sessions.values()
                                    if not s["first"] and s["lost"] is None), self.locks.copy())

    def online(self, teacher_id):
        # Μόνο μη ευαίσθητα για τον ήδη ξεκλειδωμένο πίνακα του Manager.
        return [(room, pc) for tid, room, pc in self._view[0] if tid == teacher_id]

    def lock_info(self, username):
        value = self._view[1].get(username)
        if value and value[0] > self.monotonic():
            return value[1:]
        return None

    def request(self, cid, room, pc, d):
        with self._changing(), self.store.transaction:
            if not self.state()["available"] or not self.approved(cid):
                return dict(ok=False, error="unavailable")
            op, now = d["op"], self.monotonic()
            if op == "login":
                user = d["user"].strip().lower()
                locked = self.locks.get(user)
                until = max(locked[0] if locked else 0, self.pc_locks.get(cid, 0))
                if until > now:
                    return dict(ok=False, error="locked", until=(self.clock()+timedelta(seconds=until-now)).isoformat())
                if locked:
                    self.unlock(user)
                teacher = self.teachers.authenticate(user, d["pass"], include_disabled=True)
                if teacher is None:
                    # Περιορισμός άγνωστων ονομάτων ανά υπολογιστή, χωρίς μόνιμα στοιχεία.
                    known = next((t for t in self.teachers.all() if t.username == user), None)
                    self.failures[user] += 1
                    self._log(dict(teacher_id=known.id if known else None, room=room, pc=pc,
                                   username=user if known else None), "failed")
                    if self.failures[user] >= 5:
                        self.locks[user] = (now+900, room, pc, self.clock())
                    times = self.pc_failures[cid]
                    while times and times[0] <= now-900:
                        times.popleft()
                    times.append(now)
                    if len(times) >= 20:
                        self.pc_locks[cid] = now+900
                        times.clear()
                    if user in self.locks or self.pc_locks.get(cid, 0) > now:
                        return dict(ok=False,error="locked",until=(self.clock()+timedelta(minutes=15)).isoformat())
                    return dict(ok=False,error="wrong")
                if not teacher.active:
                    return dict(ok=False,error="disabled")
                self.unlock(user)
                self._end(cid, "out", notify=False)
                s = dict(teacher_id=teacher.id, chat=d.get("chat", False), token=secrets.token_hex(32), first=teacher.must_change,
                         room=room, pc=pc, since=self.clock().strftime("%H:%M"), lost=None,
                         credential=self.teachers.credential_revision(teacher.id))
                self._period(s)
                self.sessions[cid] = s
                if not s["first"]:
                    self._record(s)
                return self._result(s)
            s = self.sessions.get(cid)
            if not s or not secrets.compare_digest(s["token"], d.get("token", "")):
                return dict(ok=False,error="wrong")
            if s["lost"] is not None and (now-s["lost"] >= 60 or op != "resume"):
                self._end(cid, "out", notify=False)
                return dict(ok=False,error="wrong")
            try:
                teacher = self.teachers.get(s["teacher_id"])
            except MessagesError:
                self._end(cid, "deleted")
                return dict(ok=False,error="wrong")
            if s["credential"] != self.teachers.credential_revision(teacher.id):
                self._end(cid, "password")
                return dict(ok=False,error="wrong")
            if not teacher.active:
                self._end(cid, "disabled")
                return dict(ok=False,error="disabled")
            if op == "resume":
                s.update(lost=None, chat=d.get("chat", False), room=room, pc=pc, asked=False)
                return self._result(s)
            if op == "logout":
                self._end(cid, "out", notify=False)
                return dict(ok=True)
            if s["first"] and op != "first":
                return dict(ok=False,error="rules")
            if op in ("first", "change"):
                if (op == "first") != s["first"]:
                    return dict(ok=False,error="rules")
                password = d["pass"]
                if teacher_password_problem(password):
                    return dict(ok=False,error="rules")
                if op == "change" and self.teachers.authenticate(teacher.username, d["old"]) is None:
                    return dict(ok=False,error="wrong")
                if self.teachers.authenticate(teacher.username, password) is not None:
                    return dict(ok=False,error="rules")
                self.teachers.set_own_password(teacher.id, password)
                s["credential"] = self.teachers.credential_revision(teacher.id)
                for other, value in list(self.sessions.items()):
                    if other != cid and value["teacher_id"] == teacher.id:
                        self._end(other, "password")
                if s["first"]:
                    s["first"] = False
                    s["since"] = self.clock().strftime("%H:%M")
                    self._period(s)
                    self._record(s)
                return self._result(s)
            if op == "stay" and s["asked"] and self.clock() < s["ends"]:
                self._period(s, after=s["ends"])
                return self._result(s)
            if op == "idle" and s["ends"] is None:
                self._end(cid,"idle")
                return dict(ok=True)
            return dict(ok=False,error="rules")

    def tick(self):
        with self._changing(), self.store.transaction:
            state = self.state()
            if state != self.last_state:
                self.last_state = state
                for cid, _ in self.broadcast.clients_snapshot():
                    self._send(cid, "state", **state)
            if not self.sessions:
                self.chats.flush_if_due()
                self.chats.refresh()
                return
            content = self.store.load() if self.store.unlocked else None
            self.chats.flush_if_due(content)
            if state["available"] and (self.chats.dirty or self.chats.day != self.clock().date()):
                self.chats.publish(content)
            elif not state["available"]:
                self.chats.refresh()
            records = (content or {}).get("teachers", [])
            teachers = {r["id"]: Teacher.from_record(r) for r in records
                        if isinstance(r, dict) and "id" in r and "username" in r}
            credentials = {r["id"]: r["password"]["salt"] for r in records
                           if isinstance(r, dict) and r.get("id") in teachers}
            roles = {str(r["id"]): str(r["name"]) for r in TeacherRoles.records(content or {})}
            dirty = False

            def end(cid, reason, **kwargs):
                nonlocal dirty
                dirty |= content is not None and not self.sessions[cid]["first"]
                self._end(cid, reason, batch=content, **kwargs)

            for cid, s in list(self.sessions.items()):
                if not state["available"]:
                    end(cid, "off")
                    continue
                if not self.approved(cid):
                    end(cid,"revoked")
                    continue
                if s["lost"] is not None and self.monotonic()-s["lost"] >= 60:
                    end(cid,"out",notify=False)
                    continue
                teacher = teachers.get(s["teacher_id"])
                if teacher is None:
                    end(cid,"deleted")
                    continue
                if not teacher.active:
                    end(cid,"disabled")
                    continue
                if s["credential"] != credentials[teacher.id]:
                    end(cid,"password")
                    continue
                if s["first"]:
                    continue
                me = self._profile(s, teacher, roles)
                if me != s.get("me"):
                    s["me"] = me
                    self._send(cid,"me",me=me)
                if s["ends"]:
                    secs = (s["ends"]-self.clock()).total_seconds()
                    if secs <= 0:
                        end(cid,"period")
                    elif secs <= 120 and not s["asked"] and s["lost"] is None:
                        s["asked"] = True
                        more = self.hours.remaining(s["ends"], content)
                        self._send(cid,"ask",secs=max(1,int(secs)),period=f"{s['period']}η",
                                   ends=s["ends"].strftime("%H:%M"),next=f"{more[0][0]}η" if more else "")

            if dirty:
                self.store.save(content)

    def schedule_tick(self):
        # Ο timer του Qt προγραμματίζει μόνο· δεν περιμένει εκτέλεση PBKDF2.
        now = self.monotonic()
        if now < self._next_tick:
            return
        if not self.closed and (getattr(self,"_tick_future",None) is None or self._tick_future.done()):
            self._next_tick = now + 1
            self._tick_future = self.work.submit(self.tick)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.broadcast.on_account = None
        self.broadcast.account_disconnect = None
        if self.join in self.broadcast.join_hooks:
            self.broadcast.join_hooks.remove(self.join)
        # Η τελευταία εγγραφή γίνεται στην ίδια ουρά, μετά τις εκκρεμείς αναγνώσεις.
        final = self.work.submit(self.chats.flush)
        self.work.shutdown(wait=True)
        final.result()
        self.store.submit_forget = None
        with self._changing():
            for cid in list(self.sessions):
                self._end(cid,"out",notify=False)
