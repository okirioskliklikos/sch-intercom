"""Loopback mTLS δοκιμή Συζητήσεων με δύο πραγματικούς Clients."""

from datetime import datetime
from pathlib import Path
import socket
import tempfile
import threading
import time
import uuid
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from director.accounts import Accounts
from director.broadcast import AudioBroadcaster
from director.main import RegistryTrust, accept_clients
from director.messages_store import MessagesStore
from director.teachers import Teachers
from director.tls_identity import create_director_identity
from shared.client_registry import SignedClientRegistry
from shared.device_identity import create_device_identity
import json
import subprocess


def run(root):
    root = Path(root)
    cert, key = root / "director.crt", root / "director.key"
    create_director_identity(cert, key)
    registry = SignedClientRegistry(root / "registry.json", cert, key)
    trust = RegistryTrust(registry, cert, key)
    store = MessagesStore(root)
    store.create("demo-test")
    teachers = Teachers(store)
    teacher = teachers.add("Δοκιμή", "Ελένη", "demo", "Α1", "12345678")
    clock = [datetime(2026, 12, 18, 8, 20)]
    enabled = [True]
    broadcast = AudioBroadcaster()
    accounts = Accounts(
        store,
        broadcast,
        clock=lambda: clock[0],
        enabled=lambda: enabled[0],
        approved=lambda cid: registry.approved_entry(cid) is not None,
    )
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen()
    stop = threading.Event()
    listener = threading.Thread(
        target=accept_clients,
        args=(server, broadcast, stop),
        kwargs={"tls_context": trust.context(), "context_provider": trust.context, "registry": registry},
        daemon=True,
    )
    listener.start()
    second = teachers.add("Δοκιμή", "Νίκη", "demo2", "", "12345678")
    clients = []
    for i, t in enumerate((teacher, second)):
        teachers.set_own_password(t.id, "Test-789")
        folder = root / t.username
        folder.mkdir()
        cid = str(uuid.uuid4())
        device, _, _ = create_device_identity(folder / "client", cid)
        trust.approve(cid, "Α1", device.read_bytes())
        (folder / "client.json").write_text(json.dumps(dict(client_id=cid, room="Α1")))
        clients.append((cid, folder))
    results = []
    procs = []

    def action(i, name):
        folder = clients[i][1]
        (folder / "command").write_text(name)
        (folder / "command").replace(folder / "action")

    def wait(i, **expected):
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline and procs[i].poll() is None:
            try:
                probe = json.loads((clients[i][1] / "probe").read_text())
                if all(probe.get(k) == v for k, v in expected.items()):
                    return True
            except (OSError, ValueError):
                pass
            time.sleep(0.05)
        raise TimeoutError(expected)

    def step(name, fn):
        try:
            ok = bool(fn())
        except Exception as exc:
            print(type(exc).__name__, str(exc))
            ok = False
        results.append(ok)
        print("PASS" if ok else "FAIL", name, flush=True)
        if not ok:
            raise RuntimeError(name)

    chat = accounts.chats

    def manager(op, **args):
        return chat.submit(op, **args).result(timeout=5) is None

    try:
        for i, (cid, folder) in enumerate(clients):
            procs.append(
                subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "tools.teacher_login_client",
                        str(folder),
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(server.getsockname()[1]),
                        "--identity-file",
                        str(folder / "client.json"),
                        "--tls-ca",
                        str(cert),
                        "--client-credentials-dir",
                        str(folder / "client"),
                        "--status-dump",
                        str(folder / "status.json"),
                        "--test-no-graphics-check",
                        "--test-no-popup",
                        "--announcement-volume",
                        "0",
                    ]
                )
            )
            wait(i, tab=True, connected=True)
            action(i, "chat-login")
            step("Είσοδος " + str(i + 1), lambda: wait(i, ready=True))
        step(
            "Ατομική και ειδοποίηση",
            lambda: (
                manager("send", conv="direct", teacher_id=teacher.id, text="ChatSample123")
                and wait(0, notified=True)
            ),
        )
        direct = chat.view[0][0]["id"]
        action(0, "reply")
        step("Απάντηση", lambda: wait(0, replied=True))
        step(
            "Ανάγνωση",
            lambda: (
                manager("seen", conv=direct, upto=chat.view[1][direct][-1]["id"]) and wait(0, seen=True)
            ),
        )
        step(
            "Ομάδα",
            lambda: (
                manager("group", roles=["@section"], people=[], title="Τμήματα")
                and wait(0, groups=1)
                and wait(1, groups=0)
            ),
        )
        group = next(r["id"] for r in chat.view[0] if r["kind"] == "group")
        step(
            "Μη μέλος",
            lambda: (
                chat.submit(
                    "send",
                    conv=group,
                    cid=clients[1][0],
                    token=accounts.sessions[clients[1][0]]["token"],
                    text="x",
                ).result()
                == "gone"
            ),
        )
        teachers.update(second.id, second.surname, second.first_name, second.username, "Α1")
        step("Αλλαγή υπεύθυνου", lambda: wait(0, groups=0) and wait(1, groups=1))
        step("Γραμμές μελών", lambda: {m["event"] for m in chat.view[1][group]} == {"join", "leave"})
        action(1, "group")
        step("Αποστολή ομάδας", lambda: wait(1, replied=True))
        step("Διαγραφή περιεχομένου", lambda: manager("clear", conv=group) and wait(1, replied=False))
        action(0, "projector")
        step("Προβολέας", lambda: wait(0, protected=True))
        action(0, "grab")
        step(
            "Στιγμιότυπο Client",
            lambda: wait(0, grabbed=True) and (root / "demo-chat.png").stat().st_size > 1000,
        )
        action(0, "single")
        step("Επαναφορά", lambda: wait(0, protected=False))
        token = accounts.sessions[clients[0][0]]["token"]
        accounts.chats.sent.pop(clients[0][0], None)
        broadcast.disconnect_client(clients[0][0])

        def resumed():
            for _ in range(120):
                if clients[0][0] in chat.sent and accounts.sessions[clients[0][0]]["token"] == token:
                    return wait(0, ready=True)
                time.sleep(0.1)
            return False

        step("Επανασύνδεση", resumed)
        action(0, "logout")
        step("Έξοδος", lambda: wait(0, empty=True))
        step(
            "Δίσκος",
            lambda: all(
                b"ChatSample123" not in p.read_bytes()
                for _, f in clients
                for p in f.rglob("*")
                if p.is_file()
            ),
        )
        enabled[0] = False
        accounts.tick()
        step("Απενεργοποίηση", lambda: wait(1, empty=True, tab=False))
    finally:
        for i, proc in enumerate(procs):
            action(i, "quit")
            try:
                proc.wait(4)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        stop.set()
        server.close()
        accounts.close()
        print(f"ΣΥΝΟΛΟ {sum(results)}/18")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        run(folder)
