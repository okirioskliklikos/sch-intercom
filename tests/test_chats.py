from datetime import timedelta
import unittest
from tests import test_accounts
from director.chats import members


class ChatTests(unittest.TestCase):
    def setUp(self):
        test_accounts.AccountTests.setUp(self)
        self.service = self.accounts.chats
        self.tid = self.teacher.id
        self.teachers.set_own_password(self.tid, "Test-123")
        result = self.accounts.request(
            "pc", "Α1", "Board", dict(op="login", chat=True, user="demo", **{"pass": "Test-123"})
        )
        self.client = dict(cid="pc", token=result["token"])

    def call(self, op, **kwargs):
        return self.service.submit(op, **kwargs).result(10)

    def group(self, roles, people=()):
        self.assertIsNone(self.call("group", roles=roles, people=list(people), title="Ομάδα"))
        return next(r for r in self.service.view[0] if r["kind"] == "group")["id"]

    def add(self):
        return self.teachers.add("Δοκιμή", "Άννα", "anna", "", "12345678")

    def test_direct_and_seen(self):
        self.assertIsNone(self.call("send", conv="direct", text=" α ", teacher_id=self.tid))
        row = self.service.view[0][0]
        self.assertEqual(row["last"]["text"], "α")
        self.assertIsNone(self.call("seen", conv=row["id"], upto=row["last"]["id"], **self.client))
        self.assertIsNone(self.call("send", conv="direct", text="β", **self.client))
        self.assertEqual(len(self.service.view[0]), 1)
        self.assertEqual(self.service.view[0][0]["unread"], 1)
        self.teachers.delete(self.tid)
        self.assertEqual(self.call("send", conv=row["id"], text="γ"), "gone")
        self.assertEqual(self.store.load()["chats"]["messages"][-1]["name"], self.teacher.full_name)

    def test_section(self):
        key = self.group(["@section"])
        self.call("send", conv=key, text="πριν")
        other = self.add()
        self.teachers.update(other.id, other.surname, other.first_name, other.username, "Α1")
        self.assertEqual(self.call("open", conv=key, **self.client), "gone")
        data = self.store.load()["chats"]
        self.assertEqual({m["event"] for m in data["messages"][1:]}, {"leave", "join"})
        self.assertEqual(data["messages"][0]["text"], "πριν")
        self.assertEqual(members(data["conversations"][0], self.service.view[2]), {other.id})

    def test_named(self):
        key = self.group(["@section"], [self.tid])
        self.teachers.update(self.tid, "Δοκιμή", "Ελένη", "demo", "")
        self.assertIsNone(self.call("send", conv=key, text="α", **self.client))
        self.assertEqual(len(self.service.view[1][key]), 1)
        self.assertIsNone(self.call("seen", conv=key, upto=self.service.view[1][key][0]["id"]))
        self.assertIn("manager", self.service.read[key])

    def test_all(self):
        key = self.group(["@all"])
        other = self.add()
        self.teachers.set_active(other.id, False)
        self.assertEqual([m["event"] for m in self.store.load()["chats"]["messages"]], ["join", "leave"])
        self.call("send", conv=key, text="x")
        self.call("clear", conv=key)
        self.assertEqual(self.service.view[1][key], [])
        self.call("delete", conv=key)
        self.assertFalse(self.service.view[0])

    def test_prune_and_sort(self):
        self.call("send", conv="direct", text="α", **self.client)
        self.now += timedelta(minutes=1)
        key = self.group(["@all"])
        self.call("send", conv=key, text="β")
        self.assertEqual(self.service.view[0][0]["id"], key)
        self.call("auto", conv=key)
        self.now += timedelta(days=62)
        self.service.refresh()
        self.assertEqual([m["text"] for m in self.store.load()["chats"]["messages"]], ["β"])
        self.call("year")
        self.assertFalse(self.store.load()["chats"]["messages"])
        self.assertEqual(len(self.service.view[0]), 2)

    def test_limits(self):
        self.assertEqual(self.call("send", conv="direct", text="x" * 501, **self.client), "rules")
        for _ in range(10):
            self.assertIsNone(self.call("send", conv="direct", text="α" * 500, **self.client))
        self.assertEqual(self.call("send", conv="direct", text="x", **self.client), "busy")
        self.mono += 10
        self.assertIsNone(self.call("send", conv="direct", text="x", **self.client))
        key = self.group(["@all"])
        with self.store.transaction:
            data = self.store.load()
            chats = data["chats"]
            chats["conversations"].extend(dict(chats["conversations"][-1], id=str(i)) for i in range(49))
            chats["messages"] = [dict(chats["messages"][-1], id=str(i)) for i in range(10000)]
            self.store.save(data)
        self.assertEqual(self.call("send", conv=key, text="x"), "full")
        self.assertEqual(self.call("group", title="x", roles=["@all"]), "full")

    def test_token(self):
        self.assertEqual(
            self.call("send", conv="direct", text="α", cid="pc2", token=self.client["token"]), "gone"
        )

    def test_role_history_and_paging(self):
        from director.teacher_roles import TeacherRoles
        from shared.audio import HEADER_BYTES
        from shared.chat import decode_message

        other = self.add()
        role = TeacherRoles(self.store).add("Εκδρομές")
        key = self.group([role.id], [other.id])
        self.assertEqual(self.call("open", conv=key, **self.client), "gone")
        for i in range(51):
            self.assertIsNone(self.call("send", conv=key, text=str(i)))
        self.teachers.update(self.tid, "Δοκιμή", "Ελένη", "demo", "Α1", roles=[role.id])
        frames = []
        self.broadcast.send_to = lambda ids, frame: frames.append(decode_message(frame[HEADER_BYTES:]))
        self.assertIsNone(self.call("open", conv=key, **self.client))
        page = frames[-1]
        self.assertTrue(page["more"])
        self.assertEqual(len(page["messages"]), 50)
        self.assertEqual(page["messages"][-1]["event"], "join")
        self.assertIsNone(self.call("more", conv=key, before=page["messages"][0]["id"], **self.client))
        self.assertEqual([m["text"] for m in frames[-1]["messages"]], ["0", "1"])
        TeacherRoles(self.store).delete(role.id)
        self.assertEqual(self.call("open", conv=key, **self.client), "gone")

    def test_batch_reads_and_tick(self):
        from unittest.mock import patch

        key = self.group(["@all"])
        self.call("send", conv=key, text="α")
        last = self.service.view[1][key][-1]["id"]
        with (
            patch.object(self.store, "save", wraps=self.store.save) as save,
            patch.object(self.store, "load", wraps=self.store.load) as load,
        ):
            for _ in range(30):
                self.assertIsNone(self.call("seen", conv=key, upto=last, **self.client))
            self.assertEqual((load.call_count, save.call_count), (0, 0))
            self.assertEqual(self.service.read[key][self.tid], last)
            self.mono += 4
            self.accounts.tick()
            self.assertEqual(save.call_count, 0)
            self.mono += 1
            load.reset_mock()
            self.accounts.tick()
            self.assertEqual((load.call_count, save.call_count), (1, 1))
            self.assertFalse(self.service.pending)
        self.assertEqual(self.store.load()["chats"]["read"][key][self.tid], last)

    def test_next_save_and_shutdown(self):
        from director.messages_store import MessagesStore

        key = self.group(["@all"])
        for i in range(2):
            self.call("send", conv=key, text=str(i))
            last = self.service.view[1][key][-1]["id"]
            self.call("seen", conv=key, upto=last, **self.client)
            if i:
                self.accounts.close()
            else:
                self.teachers.update(self.tid, "Δοκιμή", "Ελένη", "demo", "Β1")
            fresh = MessagesStore(self.store.folder)
            fresh.unlock("demo-test")
            self.assertEqual(fresh.load()["chats"]["read"][key][self.tid], last)

    def test_consecutive_role_changes(self):
        from director.teacher_roles import TeacherRoles

        other = self.add()
        role = TeacherRoles(self.store).add("Εκδρομές")
        key = self.group(["@section", role.id])
        for roles in ([role.id], []):
            self.teachers.update(
                other.id, other.surname, other.first_name, other.username, "", roles=roles
            )
        rows = [m for m in self.store.load()["chats"]["messages"] if m["conv"] == key]
        self.assertEqual([m["event"] for m in rows], ["join", "leave"])
        self.assertTrue(all("τμήμα" not in m["text"] for m in rows))
