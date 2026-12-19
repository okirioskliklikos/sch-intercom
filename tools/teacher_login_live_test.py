"""Loopback mTLS δοκιμή του πραγματικού πρωτοκόλλου εισόδου και του Manager."""
from datetime import datetime
import argparse
from pathlib import Path
import socket
import tempfile
import threading
import time
import uuid
import sys
if __package__ in (None,""):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from director.accounts import Accounts
from director.broadcast import AudioBroadcaster
from director.main import RegistryTrust, accept_clients
from director.messages_store import MessagesStore
from director.teachers import Teachers
from director.tls_identity import create_director_identity
from shared.client_registry import SignedClientRegistry
from shared.device_identity import create_device_identity
from shared.transport_security import client_context,connect_tls
from shared.identity import send_hello,receive_welcome
from shared.audio import receive_message,MESSAGE_ACCOUNT
from shared.account import decode_message
from shared.control import encode_account_request,HEARTBEAT
from client.account import AccountState

def run(root):
    root=Path(root)
    cert,key=root/"director.crt",root/"director.key"
    create_director_identity(cert,key)
    registry=SignedClientRegistry(root/"registry.json",cert,key)
    trust=RegistryTrust(registry,cert,key)
    cid=str(uuid.uuid4())
    device_cert,device_key,password=create_device_identity(root/"client",cid)
    trust.approve(cid,"Α1",device_cert.read_bytes())
    context=client_context(cert,certfile=device_cert,keyfile=device_key,password=password)
    store=MessagesStore(root);store.create("demo-test")
    teachers=Teachers(store);teacher=teachers.add("Δοκιμή","Ελένη","demo","Α1","12345678")
    clock=[datetime(2026,12,18,8,20)];enabled=[True]
    broadcast=AudioBroadcaster()
    accounts=Accounts(store,broadcast,clock=lambda:clock[0],enabled=lambda:enabled[0],
                      approved=lambda cid:registry.approved_entry(cid) is not None)
    server=socket.socket();server.bind(("127.0.0.1",0));server.listen()
    stop=threading.Event()
    listener=threading.Thread(target=accept_clients,args=(server,broadcast,stop),
                              kwargs={"tls_context":trust.context(),"context_provider":trust.context,"registry":registry},daemon=True)
    listener.start()
    results=[];connection=None;seq=0;token=None;state=AccountState()
    def step(title,fn):
        try:ok=bool(fn())
        except Exception as exc:
            ok=False
            print(f"  {type(exc).__name__}: {exc}")
        results.append(ok);print(f"{'PASS' if ok else 'FAIL'} {len(results):02d}: {title}",flush=True)
    def receive(op):
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            message=receive_message(connection)
            if getattr(message,"kind",None)==MESSAGE_ACCOUNT:
                data=decode_message(message.payload)
                state.message(data)
                if data["op"]==op:return data
        raise TimeoutError(op)
    def connect():
        nonlocal connection
        plain=socket.create_connection(server.getsockname(),timeout=3)
        connection=connect_tls(plain,context)
        connection.settimeout(4)
        send_hello(connection,cid,"Α1")
        receive_welcome(connection)
        return receive("state")["available"]
    def request(op,**fields):
        nonlocal seq,token
        seq+=1
        if op!="login":fields.setdefault("token",token)
        connection.sendall(HEARTBEAT+encode_account_request(op,f"{seq:08x}",**fields))
        r=receive("result")
        if "token" in r:token=r["token"]
        return r
    def login(p):return request("login",user="demo",**{"pass":p})
    try:
        step("mTLS και ενεργά Μηνύματα",connect)
        step("Λάθος κωδικός",lambda:login("wrong")["error"]=="wrong")
        step("Πρώτη είσοδος",lambda:login("12345678")["must_change"])
        step("Αποθήκευση νέου κωδικού",lambda:request("first",**{"pass":"Test-123"})["ok"])
        step("● τώρα στον Manager",lambda:bool(accounts.online(teacher.id)))
        step("Αλλαγή κωδικού",lambda:request("change",old="Test-123",**{"pass":"Test-456"})["ok"])
        def ask():
            clock[0]=datetime(2026,12,18,8,58);accounts.tick()
            return receive("ask")["period"]=="1η"
        step("Ερώτηση τέλους ώρας",ask)
        step("Παραμονή",lambda:request("stay")["me"]["exit"]["at"]=="09:40")
        def end():
            clock[0]=datetime(2026,12,18,9,40);accounts.tick()
            return receive("out")["reason"]=="period"
        step("Έξοδος στο τέλος της ώρας",end)
        def idle():
            clock[0]=datetime(2026,12,19,14,0)
            return login("Test-456")["ok"] and request("idle")["ok"]
        step("Εκτός ωραρίου / idle",idle)
        def lock():
            return [login("bad")["error"] for _ in range(5)][-1]=="locked"
        step("5 λάθη → κλείδωμα",lock)
        def reset():
            teachers.set_code(teacher.id,"87654321");accounts.unlock("demo")
            return login("87654321")["must_change"] and request("first",**{"pass":"Test-789"})["ok"]
        step("Νέος κωδικός και ξεκλείδωμα",reset)
        def kick():
            accounts.kick(teacher.id)
            return receive("out")["reason"]=="kicked"
        step("Έξοδος τώρα",kick)
        def resume():
            nonlocal connection
            if not login("Test-789")["ok"]:return False
            connection.close()
            until=time.monotonic()+3
            while broadcast.client_count and time.monotonic()<until:time.sleep(.02)
            accounts.work.submit(lambda:None).result(timeout=3)
            return connect() and request("resume")["ok"]
        step("Επανασύνδεση <60 s",resume)
        def off():
            enabled[0]=False;accounts.tick()
            return not receive("state")["enabled"] and not accounts.sessions
        step("Απενεργοποίηση Μηνυμάτων",off)
        step("Κρυπτογραφημένο ιστορικό",lambda:len(store.load()["logins"])>5 and b"Test-789" not in store.path.read_bytes())
    finally:
        if connection:connection.close()
        stop.set();server.close();listener.join(timeout=2);broadcast.close();accounts.close()
    print(f"ΣΥΝΟΛΟ {sum(results)}/{len(results)}",flush=True)
    return 0 if all(results) else 1

if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="teacher-login-test-") as root:
        raise SystemExit(run(root))
