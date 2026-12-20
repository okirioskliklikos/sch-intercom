"""Συζητήσεις. Όλες οι πράξεις εκτελούνται στην ουρά των Accounts."""

from bisect import bisect_right
from collections import defaultdict, deque
from datetime import datetime, timedelta
from secrets import compare_digest, token_hex

from director.teachers import Teacher
from director.teacher_roles import TeacherRoles
from shared.audio import encode_chat
from shared.chat import encode

MANAGER = "manager"


def roster(data):
    return {r["id"]: Teacher.from_record(r) for r in data.get("teachers", [])}


def members(c, people):
    if c["kind"] == "direct":
        return {c["teacher_id"]} & people.keys()
    roles = set(c["roles"])
    return {
        t.id
        for t in people.values()
        if t.active
        and (
            t.id in c["people"]
            or "@all" in roles
            or ("@section" in roles and t.section)
            or roles.intersection(t.roles)
        )
    }


def section(data):
    return data.setdefault("chats", dict(conversations=[], messages=[], read={}))


def conversation(kind, now, **fields):
    return dict(
        id=token_hex(12), kind=kind, created=now.isoformat(), auto_delete=True, cleared_at=None, **fields
    )


def reconcile(chats, old, current, now):
    for c in chats["conversations"]:
        if c["kind"] != "group":
            continue
        before, after = members(c, old), members(c, current)
        c["people"] = [p for p in c["people"] if p in current]
        for tid in sorted(before ^ after):
            t = current.get(tid) or old[tid]
            joined = tid in after
            reason = (
                "deleted"
                if tid not in current
                else "disabled"
                if not t.active
                else "named"
                if tid in c["people"]
                else "role"
            )
            detail = "αλλαγή ρόλου"
            if (
                "@section" in c["roles"]
                and tid in old
                and tid in current
                and bool(old[tid].section) != bool(t.section)
            ):
                detail = (
                    "νέο μέλος από το τμήμα " + t.section
                    if joined
                    else "έληξε η ευθύνη του τμήματος " + old[tid].section
                )
            if reason == "disabled":
                detail = "απενεργοποίηση λογαριασμού"
            elif reason == "deleted":
                detail = "διαγραφή λογαριασμού"
            elif tid not in old or not old[tid].active:
                detail = "ενεργοποίηση λογαριασμού"
            if len(chats["messages"]) < 10000:
                chats["messages"].append(
                    dict(
                        id=token_hex(12),
                        conv=c["id"],
                        at=now.isoformat(),
                        event="join" if joined else "leave",
                        teacher_id=tid,
                        why=reason,
                        text=("Μπήκε " if joined else "Βγήκε ") + t.full_name + " · " + detail,
                    )
                )


def prune(chats, now, *, year=False):
    expired = {c["id"] for c in chats["conversations"] if c["auto_delete"]}
    old = chats["messages"]
    chats["messages"] = [
        m
        for m in old
        if not year
        and (m["conv"] not in expired or datetime.fromisoformat(m["at"]) >= now - timedelta(days=61))
    ]
    if year:
        chats["read"].clear()
        chats.pop("seen_at", None)
    elif len(old) != len(chats["messages"]):
        kept = {m["id"] for m in chats["messages"]}
        for key, readers in chats["read"].items():
            for reader, ident in list(readers.items()):
                if ident not in kept:
                    del readers[reader]
                    chats.get("seen_at", {}).get(key, {}).pop(reader, None)
    return len(old) != len(chats["messages"])


class Chats:
    def __init__(self, accounts):
        self.a = accounts
        self.rates = defaultdict(deque)
        self.view = ([], {}, {}, {})
        self.read, self.times, self.full = {}, {}, False
        self.day = None
        self.sent = {}
        self.dirty = True
        self.committed = None
        self.pending = {}
        self.deadline = None
        self.cache = None
        self.lists = {}
        store = accounts.store
        store.after_load = self.after_load
        store.before_save = self.before_save
        store.after_save = self.after_save
        store.before_forget = self.forget

    @staticmethod
    def signature(data):
        return (
            {tid: (t.full_name, t.section, t.active, t.roles) for tid, t in roster(data).items()},
            tuple((r["id"], r["name"]) for r in data.get("teacher_roles", [])),
            tuple((r["id"], r["password"]["salt"]) for r in data.get("teachers", [])),
        )

    def after_load(self, data):
        # Αφετηρία η τελευταία επιτυχής εγγραφή, ανεξάρτητα από ενδιάμεσες load().
        if self.committed is None:
            self.committed = self.signature(data), roster(data)
        if self.pending:
            chats = section(data)
            for (key, reader), (upto, stamp) in self.pending.items():
                chats["read"].setdefault(key, {})[reader] = upto
                chats.setdefault("seen_at", {}).setdefault(key, {})[reader] = stamp

    def before_save(self, data):
        if self.committed and data.get("chats") and self.signature(data) != self.committed[0]:
            reconcile(data["chats"], self.committed[1], roster(data), self.a.clock())

    def after_save(self, data):
        old = self.committed
        self.committed = self.signature(data), roster(data)
        self.pending.clear()
        self.deadline = None
        if not old or old[0][:2] != self.committed[0][:2]:
            self.changed()
        elif old[0][2] != self.committed[0][2]:
            self.cache = None

    def forget(self):
        if self.pending:
            # Η αποδέσμευση του κλειδιού γίνεται αφού ολοκληρωθεί η εγγραφή.
            self.flush()
        self.committed = self.cache = None
        self.lists.clear()

    def flush_if_due(self, content=None):
        if self.deadline is not None and self.a.monotonic() >= self.deadline:
            if content is None:
                self.flush()
            else:
                self.a.store.save(content)

    def flush(self):
        with self.a.store.transaction:
            if self.pending and self.a.store.unlocked:
                self.a.store.save(self.a.store.load())

    def unread(self, key, reader, upto):
        positions, all_text, own = self.index[key]
        i = positions.get(upto, -1)
        authored = own.get(reader, ())
        return len(all_text) - bisect_right(all_text, i) - len(authored) + bisect_right(authored, i)

    def seen(self, data, reader, key, upto):
        c = self.conversations.get(key)
        if not c or (reader != MANAGER and reader not in self.ids[key]):
            return "gone"
        positions = self.index[key][0]
        if upto not in positions:
            return "gone"
        current = self.read.get(key, {})
        if positions[upto] <= positions.get(current.get(reader), -1):
            return None
        stamp = self.a.clock().strftime("%H:%M")
        self.read[key] = {**current, reader: upto}
        self.times[key] = {**self.times.get(key, {}), reader: stamp}
        self.pending[key, reader] = upto, stamp
        if self.deadline is None:
            self.deadline = self.a.monotonic() + 5
        unread = self.unread(key, reader, upto)
        rows, *rest = self.view
        self.view = (
            [dict(r, unread=unread) if reader == MANAGER and r["id"] == key else r for r in rows],
            *rest,
        )
        frame = encode_chat("read", conv=key, by=reader, upto=upto, at=stamp)
        for dest in self.a.sessions:
            session = self.active(dest, data)
            if session and session["teacher_id"] in self.ids[key]:
                self.a.broadcast.send_to([dest], frame)
                if session["teacher_id"] == reader and dest in self.lists:
                    items = self.lists[dest]
                    for item in items:
                        if item["id"] == key:
                            item["unread"] = unread
                    self.a.broadcast.send_to([dest], encode_chat("list", convs=items, me=reader))
        return None

    def changed(self):
        self.dirty = True
        if not self.a.closed:
            self.a.work.submit(self.refresh)

    def refresh(self):
        with self.a.lock, self.a.store.transaction:
            if not self.a.state()["available"]:
                self.view = ([], {}, {}, {})
                self.read, self.times, self.full = {}, {}, False
                self.sent.clear()
                self.cache = None
                self.lists.clear()
                self.day = None
                return
            if self.dirty or self.day != self.a.clock().date():
                self.publish(self.a.store.load())

    def active(self, cid, data):
        s = self.a.sessions.get(cid)
        if not s or s["first"] or s["lost"] is not None or not s.get("chat") or not self.a.approved(cid):
            return None
        for r in data.get("teachers", []):
            if (
                r["id"] == s["teacher_id"]
                and r.get("active", True)
                and r["password"]["salt"] == s["credential"]
            ):
                return s
        return None

    def publish(self, data):
        now = self.a.clock()
        chats = section(data)
        if self.day != now.date():
            self.day = now.date()
            if prune(chats, now):
                self.a.store.save(data)
        self.dirty = False
        people = roster(data)
        roles = {"@all": "Όλοι", "@section": "Υπεύθυνοι τμήματος"}
        roles.update({r["id"]: r["name"] for r in TeacherRoles.records(data)})
        threads = defaultdict(list)
        for m in chats["messages"]:
            threads[m["conv"]].append(m)

        self.cache = {
            "teachers": [
                {
                    "id": r["id"],
                    "active": r.get("active", True),
                    "password": {"salt": r["password"]["salt"]},
                }
                for r in data.get("teachers", [])
            ]
        }
        self.lists.clear()
        self.conversations = {c["id"]: c for c in chats["conversations"]}
        self.ids = {k: members(c, people) for k, c in self.conversations.items()}
        self.index = {}
        for key in self.conversations:
            positions, all_text, own = {}, [], defaultdict(list)
            for i, m in enumerate(threads[key]):
                positions[m["id"]] = i
                if "from" in m:
                    all_text.append(i)
                    own[m["from"]].append(i)
            self.index[key] = positions, all_text, own

        summaries = {
            key: " + ".join(
                ["@" + roles[r] for r in c.get("roles", []) if r in roles]
                + [people[p].full_name for p in c.get("people", []) if p in self.ids[key]]
            )
            for key, c in self.conversations.items()
        }

        def rows(reader):
            items = []
            for c in chats["conversations"]:
                ids = self.ids[c["id"]]
                if reader != MANAGER and reader not in ids:
                    continue
                direct = c["kind"] == "direct"
                t = people.get(c.get("teacher_id"))
                title = (t.full_name if t else c["title"]) if direct else c["title"]
                if direct and reader != MANAGER:
                    title = "Διεύθυνση"
                key = c["id"]
                msgs = threads[key]
                read = chats["read"].get(key, {})
                unread = self.unread(key, reader, read.get(reader))
                summary = summaries[key]
                entry = dict(
                    id=key,
                    kind=c["kind"],
                    title=title,
                    unread=unread,
                    members=len(ids),
                    summary=summary,
                    last=msgs[-1] if msgs else None,
                    auto_delete=c["auto_delete"],
                    cleared_at=c["cleared_at"],
                )
                if reader == MANAGER:
                    entry.update(
                        source=c,
                        section=t.section if t else "",
                        enabled=not direct or bool(t and t.active),
                    )
                items.append(entry)
            if reader != MANAGER and not any(i["kind"] == "direct" for i in items):
                items.append(
                    dict(
                        id="direct",
                        kind="direct",
                        title="Διεύθυνση",
                        unread=0,
                        members=1,
                        summary="",
                        last=None,
                        auto_delete=True,
                        cleared_at=None,
                    )
                )
            return sorted(items, key=lambda i: (i["last"] or {}).get("at", ""), reverse=True)

        self.view = (rows(MANAGER), dict(threads), people, roles)
        self.read = chats["read"]
        self.times = chats.get("seen_at", {})
        self.full = len(chats["messages"]) >= 10000
        for cid in list(self.sent):
            if cid not in self.a.sessions:
                del self.sent[cid]
        for cid in self.a.sessions:
            s = self.active(cid, data)
            if not s:
                self.sent.pop(cid, None)
                continue
            tid = s["teacher_id"]
            items = rows(tid)
            previous = self.sent.get(cid, {})
            updated = {}

            def push(op, **fields):
                self.a.broadcast.send_to([cid], encode_chat(op, **fields))

            for item in items:
                key = item["id"]
                msgs = threads[key]
                last = item["last"]
                marker = (last["id"] if last else None, item["cleared_at"], len(msgs))
                updated[key] = marker
                if item["kind"] == "direct" and "direct" in previous and last:
                    push("new", conv=key, message=last)
                if key in previous and previous[key] != marker:
                    if previous[key][1] != marker[1] or len(msgs) < previous[key][2]:
                        push("cleared", conv=key)
                    elif last:
                        start = previous[key][2]
                        if 0 < len(msgs) - start <= 10:
                            for added in msgs[start:]:
                                push("new", conv=key, message=added)
                        else:
                            push("cleared", conv=key)
                if last:
                    item["last"] = {k: last[k] for k in ("at", "from", "name", "text") if k in last}
                    item["last"]["text"] = last["text"][:80]
                item["summary"] = item["summary"][:160]
            for key in previous.keys() - updated.keys():
                push("cleared", conv=key)
            # Συμπαγής προεπισκόπηση ακόμη και με 50 ομάδες και τετραψήφια UTF-8.
            if len(encode(items)) > 64000:
                for item in items:
                    item["summary"] = item["summary"][:40]
                    if item["last"]:
                        item["last"]["text"] = item["last"]["text"][:24]
                        item["last"]["name"] = item["last"].get("name", "")[:24]
            push("list", convs=items, me=tid)
            self.sent[cid] = updated
            self.lists[cid] = items

    def submit(self, op, **fields):
        return self.a.work.submit(self.run, op, **fields)

    def run(self, op, *, cid=None, token="", conv="", **args):
        with self.a.lock, self.a.store.transaction:
            if not self.a.state()["available"]:
                return "unavailable"
            if op == "seen":
                if self.dirty or self.cache is None:
                    self.publish(self.a.store.load())
                data = self.cache
            else:
                data = self.a.store.load()
            reader = MANAGER
            if cid is not None:
                s = self.active(cid, data)
                if not s or not compare_digest(s["token"], token):
                    return "gone"
                reader = s["teacher_id"]
                if op not in ("open", "more", "seen", "send"):
                    return "rules"
            if op == "seen":
                return self.seen(data, reader, conv, args["upto"])
            people = roster(data)
            chats = section(data)
            cs, msgs, reads = chats["conversations"], chats["messages"], chats["read"]
            now = self.a.clock()
            c = next((v for v in cs if v["id"] == conv), None)
            if op == "group":
                if sum(v["kind"] == "group" for v in cs) >= 50:
                    return "full"
                c = conversation("group", now, roles=[], people=[], title="")
                cs.append(c)
            if conv == "direct":
                tid = reader if cid is not None else args.get("teacher_id")
                if tid not in people or not people[tid].active:
                    return "gone"
                c = next((v for v in cs if v.get("teacher_id") == tid), None)
                if not c and op == "send":
                    c = conversation("direct", now, teacher_id=tid, title=people[tid].full_name)
                    cs.append(c)
                elif not c and op == "open":
                    return None
            if op == "year":
                prune(chats, now, year=True)
                self.a.store.save(data)
                self.publish(data)
                return None
            if not c or (cid is not None and reader not in members(c, people)):
                return "gone"
            key = c["id"]
            thread = [m for m in msgs if m["conv"] == key]
            if op in ("open", "more"):
                if op == "more":
                    index = next((i for i, m in enumerate(thread) if m["id"] == args["before"]), None)
                    if index is None:
                        return "gone"
                    thread = thread[:index]
                page = thread[-50:]
                names = {p: people[p].full_name for p in members(c, people)}
                names[MANAGER] = "Διεύθυνση"
                receipt = {p: v for p, v in reads.get(key, {}).items() if p in names}
                times = {p: v for p, v in chats.get("seen_at", {}).get(key, {}).items() if p in names}
                while page and len(encode([page, names, receipt, times])) > 64000:
                    page.pop(0)
                self.a.broadcast.send_to(
                    [cid],
                    encode_chat(
                        "page",
                        conv=key,
                        messages=page,
                        more=len(thread) > len(page),
                        read=receipt,
                        names=names,
                        times=times,
                        older=op == "more",
                    ),
                )
                return None
            if op == "send":
                text = args["text"].strip()
                if not 1 <= len(text) <= 500:
                    return "rules"
                if c["kind"] == "direct" and not any(people[p].active for p in members(c, people)):
                    return "gone"
                if len(msgs) >= 10000:
                    return "full"
                if cid is not None:
                    times = self.rates[token]
                    stamp = self.a.monotonic()
                    while times and times[0] <= stamp - 10:
                        times.popleft()
                    if len(times) >= 10:
                        return "busy"
                    times.append(stamp)
                name = "Διεύθυνση" if reader == MANAGER else people[reader].full_name
                msgs.append(
                    dict(
                        id=token_hex(12),
                        conv=key,
                        at=now.isoformat(),
                        name=name,
                        text=text,
                        **{"from": reader},
                    )
                )
            elif op in ("group", "edit", "rename") and c["kind"] == "group":
                title = args.get("title", c["title"]).strip()
                old = members(c, people)
                c.update(
                    title=title,
                    roles=args.get("roles", c["roles"]),
                    people=args.get("people", c["people"]),
                )
                new = members(c, people)
                if not 1 <= len(title) <= 60 or (not new and op != "rename"):
                    return "rules"
                if op == "edit":
                    if len(msgs) + len(old ^ new) > 10000:
                        return "full"
                    for tid in sorted(old ^ new):
                        if len(msgs) >= 10000:
                            return "full"
                        joined = tid in new
                        msgs.append(
                            dict(
                                id=token_hex(12),
                                conv=key,
                                at=now.isoformat(),
                                teacher_id=tid,
                                event="join" if joined else "leave",
                                why="manager",
                                text=("Μπήκε " if joined else "Βγήκε ")
                                + people[tid].full_name
                                + (" · προστέθηκε" if joined else " · αφαιρέθηκε")
                                + " από τη Διεύθυνση",
                            )
                        )
            elif op == "auto":
                c["auto_delete"] = not c["auto_delete"]
            elif op == "clear" or (op == "delete" and c["kind"] == "group"):
                chats["messages"] = [m for m in msgs if m["conv"] != key]
                reads.pop(key, None)
                chats.get("seen_at", {}).pop(key, None)
                c["cleared_at"] = now.isoformat()
                if op == "delete":
                    cs.remove(c)
            else:
                return "rules"
            self.a.store.save(data)
            self.publish(data)
            return None
