"""5C2: πραγματική δοκιμή «Αλλαγή…» αίθουσας/ονόματος, 16 βήματα PASS/FAIL, μόνο loopback.

Ένας προσωρινός Manager (δοκιμαστικός τόνος) και ένας Client με tray (offscreen). Τα
αιτήματα γίνονται με ``client.main --request-change``, που περνά από τον ίδιο δρόμο με το
κουμπί «Αλλαγή…» του παραθύρου. Η εγγραφή γίνεται με τον κωδικό εγκατάστασης και μετά από
ανάκληση ο κωδικός γράφεται στην κάρτα «Επανεγγραφή» (κρυφό ``--test-code-file``, Δ).
Ό,τι δείχνει ο Client διαβάζεται από το κρυφό ``--status-dump``.

    python tools/change_request_live_test.py [--visible] [--keep]
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from client import status as st  # noqa: E402
from client.changes import INBOX_FILE  # noqa: E402
from shared import change_request as cr  # noqa: E402
from shared.room_names import room_title, short_room  # noqa: E402
from tools.client_tray_live_test import ToneMachine  # noqa: E402
from tools.manager_role_live_test import TestDevice  # noqa: E402
from tools.install_code_support import (APPROVED, TEST_CODE, install,  # noqa: E402
                                        wait_approved)
from tools.mtls_live_test import JOINED, ROOT, Process, child_env  # noqa: E402
from shared.ui.offscreen import windows_fonts_dir  # noqa: E402

TOTAL = 16
NAME = "Board1"
ROOM2, NAME2 = "C2627-Γ2", "Board9"      # εγγραφή με κωδικό εγκατάστασης
ROOM3 = "C2627-Γ3"                       # αίτημα που απορρίπτεται
ROOM4 = "C2627-Γ4"                       # αίτημα εκτός σύνδεσης, έγκριση με κλειστό Client


class LiveTest:
    def __init__(self, root: Path, visible: bool):
        self.root = root
        self.visible = visible
        self.m = ToneMachine(root, "manager", 51755, 51756, 51759, 51757, 51767)
        self.device = TestDevice(root, NAME).use(self.m)
        self.dump_file = root / "status-dump.json"
        self.client: Process | None = None
        self.results: list[tuple[str, bool, str]] = []

    # -------------------------------------------------------------- βοηθητικά
    def step(self, title, function) -> None:
        try:
            answer = function()
            ok, detail = answer if isinstance(answer, tuple) else (bool(answer), "")
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        self.results.append((title, ok, detail))
        print(f"\n{'PASS' if ok else 'FAIL'} {len(self.results):02d}/{TOTAL}: {title}"
              + (f" — {detail}" if detail else ""), flush=True)

    def env(self) -> dict:
        env = child_env()
        env.pop(st.NO_TRAY_ENV, None)
        if not self.visible:
            env["QT_QPA_PLATFORM"] = "offscreen"
            fonts = windows_fonts_dir()
            if fonts:
                env.setdefault("QT_QPA_FONTDIR", fonts)
        return env

    def start_client(self) -> Process:
        self.stop_client()
        self.dump_file.unlink(missing_ok=True)
        self.client = Process(["-m", "client.main", *self.device.args(self.m.cert),
                               "--status-dump", str(self.dump_file),
                               "--test-code-file", str(self.device.dir / "typed-code.txt")],
                              label=f"Client {NAME}", env=self.env())
        self.client.wait_for("Client ID:", timeout=30)
        return self.client

    def stop_client(self) -> None:
        if self.client is not None:
            self.client.stop()
            self.client = None

    def request_change(self, room: str, name: str) -> tuple[int, str]:
        done = subprocess.run([sys.executable, "-m", "client.main",
                               *self.device.args(self.m.cert), "--request-change",
                               "--room", room, "--computer-name", name],
                              cwd=ROOT, env=child_env(), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60)
        return done.returncode, (done.stdout + done.stderr).strip()

    def dump(self) -> dict | None:
        try:
            return json.loads(self.dump_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def wait_dump(self, check, timeout: float = 30.0) -> dict | None:
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline:
            data = self.dump()
            if data is not None:
                last = data
                try:
                    if check(data):
                        return data
                except (KeyError, TypeError, IndexError):
                    pass
            time.sleep(0.2)
        print(f"    τελευταίο dump: {json.dumps(last, ensure_ascii=False)[:700]}", flush=True)
        return None

    def rows(self, data: dict) -> dict:
        return {row["label"]: row["value"] for row in data["window"]["info_rows"]}

    def client_id(self) -> str:
        return json.loads((self.device.dir / "client.json").read_text(
            encoding="utf-8"))["client_id"]

    def local_change(self) -> dict | None:
        return cr.load_local(self.device.dir / cr.CLIENT_FILE, self.client_id())

    # -------------------------------------------------------------- βήματα
    def s01(self):
        ok = self.m.create_identity()
        self.m.start()
        return ok, "Manager σε 127.0.0.1:51755 με δοκιμαστικό τόνο (πρωτόκολλο v8)"

    def s02(self):
        mark = self.m.director.mark()
        rc, _process = install(Process, self.device.args(self.m.cert), self.device.dir,
                               room=ROOM2, name=NAME2)
        approved = wait_approved(self.m.director, ROOM2, NAME2, since=mark) is not None
        return rc == 0 and approved, f"--install-code: κωδικός εξόδου {rc}, έγκριση {approved}"

    def s03(self):
        self.start_client()
        data = self.wait_dump(lambda d: d["state"] == st.CONNECTED, timeout=40)
        ok = data is not None and data["window"]["title"] == room_title(ROOM2, NAME2)
        return ok, f"συνδεδεμένος ως «{data and data['window']['title']}»"

    def s04(self):
        listed = self.m.command("approvals", f"| {ROOM2} | {NAME2} | κωδικός εγκατάστασης")
        cleared = self.m.command("approvals ok", "Εντάξει σε 1 καταγραφές.")
        empty = self.m.command("approvals", "Δεν υπάρχουν αυτόματες εγκρίσεις.")
        return listed and cleared and empty, (f"καταγραφή {listed}, «Εντάξει» {cleared}, "
                                              f"άδεια λίστα {empty}")

    def s05(self):
        data = self.dump()
        ok = (data["window"]["window_title"] == "School Intercom — " + room_title(ROOM2, NAME2)
              and data["window"]["brand_sub"] == "Client")
        return ok, f"τίτλος παραθύρου «{data['window']['window_title']}»"

    def s06(self):
        data = self.dump()
        rows = data["window"]["info_rows"]
        labels = [row["label"] for row in rows]
        actions = {row["label"]: row["action"] for row in rows}
        # Α3: μετά την «Κλίμακα» μπαίνει και η γραμμή «Animation».
        ok = (labels[:4] == ["Κατάσταση", "Αίθουσα", "Υπολογιστής", "Κλίμακα"]
              and "Manager" in labels
              and actions["Υπολογιστής"] == st.ACTION_CHANGE
              and actions["Κλίμακα"] == st.ACTION_SCALE
              and "Αποτύπωμα Manager" in labels
              and not any("Director" in label for label in labels))
        return ok, f"γραμμές {labels[:6]}"

    def s07(self):
        mark = self.m.director.mark()
        code, _output = self.request_change(ROOM3, NAME2)
        logged = self.m.director.wait_for("[Αλλαγές] Αίτημα", f"→ {ROOM3} · {NAME2}",
                                          since=mark, timeout=20) is not None
        data = self.wait_dump(lambda d: "αναμονή έγκρισης από τον Manager"
                              in (d["window"]["info"] or ""))
        local = self.local_change()
        ok = (code == 0 and logged and data is not None and local is not None
              and local["state"] == cr.PENDING)
        return ok, (f"χωρίς κωδικό· μπλε μπάρα «{data and data['window']['info']}», "
                    f"{cr.CLIENT_FILE}: {local and local['state']}")

    def s08(self):
        ok = self.m.command("changes", f"→ {ROOM3} · {NAME2}")
        return ok, "η εντολή changes δείχνει το αίτημα με παλιές και νέες τιμές"

    def s09(self):
        cid = self.client_id()
        denied = self.m.command(f"deny-change {cid[:8]}", "Απορρίφθηκε η αλλαγή")
        data = self.wait_dump(lambda d: "απορρίφθηκε" in (d["window"]["alarm"] or ""))
        ok = (denied and data is not None and self.rows(data)["Αίθουσα"] == short_room(ROOM2)
              and (self.local_change() or {}).get("state") == cr.DENIED)
        return ok, f"κόκκινη μπάρα «{data and data['window']['alarm']}», αίθουσα ίδια"

    def s10(self):
        self.stop_client()
        mark = self.m.director.mark()
        code, output = self.request_change(ROOM4, NAME2)
        inbox = (self.device.dir / INBOX_FILE).exists()
        time.sleep(1.5)
        quiet = self.m.director.wait_for("[Αλλαγές] Αίτημα", since=mark, timeout=0.5) is None
        ok = code == 0 and inbox and quiet and "επόμενη εκκίνηση" in output
        return ok, f"Client κλειστός: αίτημα στο {INBOX_FILE} ({inbox}), τίποτα στον Manager"

    def s11(self):
        mark = self.m.director.mark()
        self.start_client()
        logged = self.m.director.wait_for("[Αλλαγές] Αίτημα", f"→ {ROOM4} · {NAME2}",
                                          since=mark, timeout=40) is not None
        data = self.wait_dump(lambda d: "αναμονή έγκρισης από τον Manager"
                              in (d["window"]["info"] or ""), timeout=40)
        ok = logged and data is not None and not (self.device.dir / INBOX_FILE).exists()
        return ok, "στην εκκίνηση ο Client έστειλε το αίτημα· μπλε μπάρα αναμονής"

    def s12(self):
        self.stop_client()
        time.sleep(1)
        cid = self.client_id()
        approved = self.m.command(f"approve-change {cid[:8]}", "Εγκρίθηκε η αλλαγή")
        ok = approved and self.m.command("changes", "Δεν υπάρχουν αιτήματα αλλαγής")
        return ok, "έγκριση με τον Client κλειστό, χωρίς κωδικό"

    def s13(self):
        self.start_client()
        data = self.wait_dump(lambda d: d["state"] == st.CONNECTED
                              and d["window"]["title"] == room_title(ROOM4, NAME2), timeout=40)
        ok = (data is not None and data["window"]["info"] is None
              and data["window"]["alarm"] is None and self.local_change() is None)
        return ok, (f"μετά την επανασύνδεση: {data and data['window']['title']}, "
                    f"χωρίς μπάρες, {cr.CLIENT_FILE} σβήστηκε")

    def s14(self):
        mark = self.m.director.mark()
        code, _output = self.request_change(ROOM4, NAME2)       # ίδιες τιμές
        time.sleep(4)
        quiet = self.m.director.wait_for("[Αλλαγές] Αίτημα", since=mark, timeout=0.5) is None
        self.m.director.wait_for(self.client_id(), JOINED, timeout=1)
        ok = code == 0 and quiet and self.local_change() is None
        return ok, "ίδιες τιμές με το μητρώο: κανένα αίτημα στον Manager"

    def s15(self):
        old_id = self.client_id()
        self.m.director.send(f"revoke {old_id}")
        data = self.wait_dump(lambda d: d["state"] == st.REVOKED, timeout=40)
        mark = self.m.director.mark()
        code, _output = self.request_change(ROOM3, NAME2)
        time.sleep(3)
        quiet = not self.m.director.seen("[Αλλαγές] Αίτημα", since=mark) and \
            not self.m.director.seen(APPROVED, since=mark)
        enroll = (self.dump()["window"]["enroll"] or {})
        ok = (data is not None and code == 0 and quiet and self.client_id() == old_id
              and enroll.get("title") == st.REENROLL_TITLE)
        return ok, (f"ανακλημένος: «Αλλαγή…» δεν στέλνει τίποτα ({quiet}), κάρτα "
                    f"«{enroll.get('title')}»")

    def s16(self):
        old_id = self.client_id()
        mark = self.m.director.mark()
        (self.device.dir / "typed-code.txt").write_text(TEST_CODE, encoding="utf-8")
        data = self.wait_dump(lambda d: d["state"] == st.CONNECTED, timeout=40)
        approved = wait_approved(self.m.director, ROOM4, NAME2, since=mark, timeout=5)
        archived = list(self.device.dir.glob("previous-identity-*"))
        ok = (approved is not None and data is not None and self.client_id() != old_id
              and data["window"]["title"] == room_title(ROOM4, NAME2)
              and self.rows(data)["ID υπολογιστή"] == self.client_id() and archived)
        return ok, (f"νέα ταυτότητα {self.client_id()[:8]}, ίδια αίθουσα/όνομα, χωρίς "
                    f"επανεκκίνηση του Client, παλιά αρχεία σε {len(archived)} φάκελο")

    def run(self) -> int:
        steps = [
            ("Manager με δοκιμαστικό τόνο", self.s01),
            ("Εγγραφή με τον κωδικό εγκατάστασης: αυτόματη έγκριση", self.s02),
            ("Client συνδέεται με τα στοιχεία της εγγραφής", self.s03),
            ("Manager: approvals δείχνει την αυτόματη έγκριση, approvals ok την κλείνει",
             self.s04),
            ("Τίτλος παραθύρου με αίθουσα/όνομα", self.s05),
            ("Πληροφορίες: Υπολογιστής/Κλίμακα με «Αλλαγή…», Manager αντί για Director",
             self.s06),
            ("Εγκεκριμένος: αίτημα αλλαγής χωρίς κωδικό, μπλε μπάρα", self.s07),
            ("Manager: η εντολή changes δείχνει το αίτημα", self.s08),
            ("Απόρριψη: κόκκινη μπάρα, στοιχεία ίδια", self.s09),
            ("Client κλειστός: αίτημα μένει τοπικά", self.s10),
            ("Εκκίνηση: το αίτημα στέλνεται στον Manager", self.s11),
            ("Έγκριση με τον Client κλειστό", self.s12),
            ("Επανασύνδεση: νέα αίθουσα, χωρίς μπάρες", self.s13),
            ("Ίδιες τιμές: κανένα αίτημα", self.s14),
            ("Μετά από ανάκληση: «Αλλαγή…» δεν στέλνει τίποτα, κάρτα «Επανεγγραφή»", self.s15),
            ("Επανεγγραφή με τον κωδικό: νέα ταυτότητα, σύνδεση χωρίς επανεκκίνηση", self.s16),
        ]
        try:
            for title, function in steps:
                self.step(title, function)
        finally:
            self.stop_client()
            self.m.stop()
        passed = sum(1 for _, ok, _ in self.results if ok)
        print(f"\nΣΥΝΟΛΟ: {passed}/{TOTAL} PASS", flush=True)
        return 0 if passed == TOTAL else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--visible", action="store_true",
                        help="πραγματικό tray/παράθυρο αντί για offscreen")
    parser.add_argument("--keep", action="store_true", help="κράτα τον προσωρινό φάκελο")
    args = parser.parse_args()
    root = Path(tempfile.mkdtemp(prefix="sch-intercom-change-"))
    print(f"Προσωρινός φάκελος: {root}", flush=True)
    try:
        return LiveTest(root, args.visible).run()
    finally:
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(main())
