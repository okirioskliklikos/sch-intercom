from datetime import datetime,timedelta
from pathlib import Path
import tempfile
import unittest
from director.accounts import Accounts
from director.messages_store import MessagesStore
from director.teachers import Teachers
from director.broadcast import AudioBroadcaster

class AccountTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=MessagesStore(Path(self.temp.name));self.store.create("demo-test")
        self.teachers=Teachers(self.store)
        self.teacher=self.teachers.add("Δοκιμή","Ελένη","demo","Α1",code="12345678")
        self.now=datetime(2026,12,18,8,20);self.mono=100.
        self.broadcast=AudioBroadcaster()
        self.accounts=Accounts(self.store,self.broadcast,clock=lambda:self.now,monotonic=lambda:self.mono)
        self.addCleanup(self.accounts.close)
        self.token=None

    def request(self,op,cid="pc",**fields):
        if op!="login":fields.setdefault("token",self.token)
        return self.accounts.request(cid,"Α1","Board1",dict(op=op,req="12345678",**fields))

    def login(self,password="12345678",cid="pc",user="demo"):
        result=self.request("login",cid,user=user,**{"pass":password})
        if result["ok"]:self.token=result["token"]
        return result

    def enter(self):
        self.assertTrue(self.login()["must_change"])
        result=self.request("first",**{"pass":"Test-123"})
        self.assertTrue(result["ok"]);self.assertFalse(result["must_change"])

    def test_first_stay_period(self):
        self.assertTrue(self.login()["must_change"])
        self.assertEqual(self.request("first",**{"pass":"abcdef"[:5]})["error"],"rules")
        self.assertTrue(self.request("first",**{"pass":"Test-123"})["ok"])
        self.now=datetime(2026,12,18,8,58);self.accounts.tick()
        self.assertTrue(self.accounts.sessions["pc"]["asked"])
        self.assertEqual(self.request("stay")["me"]["exit"]["at"],"09:40")
        self.now=datetime(2026,12,18,9,40);self.accounts.tick()
        self.assertNotIn("pc",self.accounts.sessions)
        self.assertEqual(self.store.load()["logins"][-1]["event"],"period")

    def test_lockout(self):
        for _ in range(4):self.assertEqual(self.login("bad")["error"],"wrong")
        self.assertEqual(self.login("bad")["error"],"locked")
        self.assertEqual(self.login()["error"],"locked")
        self.accounts.unlock("demo")
        self.assertTrue(self.login()["ok"])

    def test_unknown_disabled_pc_limit(self):
        self.teachers.set_active(self.teacher.id,False)
        self.assertEqual(self.login("bad")["error"],"wrong")
        self.assertEqual(self.login()["error"],"disabled")
        for i in range(18):self.assertEqual(self.login("bad",user=f"other{i}")["error"],"wrong")
        self.assertEqual(self.login("bad",user="other18")["error"],"locked")

    def test_resume_and_revocation(self):
        self.enter();self.accounts._disconnect("pc");self.mono+=30
        self.assertEqual(self.request("resume",cid="other")["error"],"wrong")
        self.assertTrue(self.request("resume")["ok"])
        self.accounts._disconnect("pc");self.mono+=61;self.accounts.tick()
        self.assertEqual(self.request("resume")["error"],"wrong")
        self.login("Test-123")
        self.teachers.set_code(self.teacher.id,"87654321");self.accounts.tick()
        self.assertNotIn("pc",self.accounts.sessions)

    def test_change_idle_and_kick(self):
        self.now=datetime(2026,12,19,14,0);self.enter()
        self.assertTrue(self.request("change",old="Test-123",**{"pass":"Test-456"})["ok"])
        self.assertTrue(self.request("idle")["ok"])
        self.assertTrue(self.login("Test-456")["ok"])
        self.accounts.kick(self.teacher.id)
        self.assertFalse(self.accounts.sessions)

    def test_one_load_for_all_sessions(self):
        from unittest.mock import patch
        self.enter()
        for i in range(29):
            self.accounts.sessions[str(i)] = self.accounts.sessions["pc"].copy()
        for minute in (30, 58, 60):
            self.now = datetime(2026, 12, 18, 8) + timedelta(minutes=minute)
            with patch.object(self.store, "load", wraps=self.store.load) as load:
                self.accounts.tick()
                self.assertEqual(load.call_count, 1)
        self.assertEqual(sum(r["event"] == "period" for r in self.store.load()["logins"]), 30)

    def test_tick_interval(self):
        from unittest.mock import patch
        with patch.object(self.accounts, "tick") as tick:
            for delta in (0, .1, .5, .4):
                self.mono += delta
                self.accounts.schedule_tick()
                self.accounts._tick_future.result(timeout=2)
            self.assertEqual(tick.call_count, 2)

    def test_same_initial_password(self):
        self.login()
        self.assertEqual(self.request("first", **{"pass": "12345678"})["error"], "rules")

    def test_disabled_session(self):
        self.enter()
        self.teachers.set_active(self.teacher.id, False)
        self.accounts.tick()
        self.assertFalse(self.accounts.online(self.teacher.id))

    def test_deleted_session(self):
        self.enter()
        self.teachers.delete(self.teacher.id)
        self.accounts.tick()
        self.assertFalse(self.accounts.sessions)

    def test_locked_service(self):
        self.enter()
        self.store.forget()
        self.accounts.tick()
        self.assertFalse(self.accounts.sessions)
        self.assertEqual(self.login()["error"], "unavailable")

    def test_log_limit(self):
        content = self.store.load()
        content["logins"] = [{"event": str(i)} for i in range(5000)]
        self.store.save(content)
        self.login("bad")
        rows = self.store.load()["logins"]
        self.assertEqual(len(rows), 5000)
        self.assertEqual(rows[0]["event"], "1")
        self.assertEqual(rows[-1]["event"], "failed")

    def test_expired_before_tick(self):
        self.enter()
        self.accounts._disconnect("pc")
        self.mono += 61
        self.assertFalse(self.request("resume")["ok"])
