"""Πραγματική επανεγκατάσταση/αφαίρεση Client με απομονωμένο AppId και δεδομένα."""
from pathlib import Path
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--tree',type=Path,required=True,help=r'dist\release\<έκδοση>')
    a=p.parse_args(argv)
    if os.name!='nt':
        print('FAIL: απαιτούνται Windows\nΣΥΝΟΛΟ 0/1 PASS');return 1
    from tools import build_release
    from tools.network_commands import generate
    from tools.build_client_live_test import make_certificate
    compiler=build_release.find_iscc()
    if compiler is None:print('FAIL: δεν βρέθηκε ISCC\nΣΥΝΟΛΟ 0/1 PASS');return 1
    base=Path(tempfile.mkdtemp(prefix='sch-client-installer-test-'))
    home,data=base/'πρόγραμμα Client',base/'data'
    data.mkdir();cert=base/'manager.pem';make_certificate(cert,'Synthetic installer test')
    results=[]
    def step(name,action):
        try:ok=action() is not False
        except Exception as exc:ok=False;print(str(exc),flush=True)
        results.append(ok);print(('PASS' if ok else 'FAIL')+f' {len(results)}: {name}',flush=True)
        return ok
    def compile_setup():
        generate(ROOT)
        subprocess.run([str(compiler),'/DAppVersion=1.0.0',f'/DSourceDir={a.tree.resolve()}',
            '/DClientAppId=822864B3-E873-499E-90F5-44F551D8966F','/DTestBuild',f'/O{base}',
            str(ROOT/'installer/sch-intercom-client.iss')],check=True)
    setup=base/'sch-intercom-client-1.0.0-setup.exe'
    def install():
        subprocess.run([str(setup),'/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/NOENROLL',
            '/NOSTART','/NOPRIVATENET',f'/DIR={home}',f'/DATADIR={data}',
            '/RUNNAME=SchoolIntercomClientInstallerTest',f'/MANAGERCERT={cert}'],check=True,timeout=300)
        return (home/'unins000.exe').exists()
    def uninstall(purge=False):
        subprocess.run([str(home/'unins000.exe'),'/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',
            f'/DATADIR={data}',*(['/PURGE'] if purge else [])],check=True,timeout=300)
        deadline=time.monotonic()+90
        while (home/'unins000.exe').exists() and time.monotonic()<deadline:time.sleep(.25)
        return not (home/'unins000.exe').exists()
    try:
        if not step('Μεταγλώττιση Client με δοκιμαστικό AppId',compile_setup):return 1
        if not step('Εγκατάσταση Client σε απομονωμένο φάκελο',install):return 1
        (data/'client.json').write_text(json.dumps({'client_id':'synthetic-ui-test','room':'Δοκιμή','computer_name':'PC-test'}))
        (data/'client-settings.json').write_text('{"director_host":"127.0.0.1"}')
        before={p.name:p.read_bytes() for p in (data/'client.json',data/'client-settings.json',data/'manager-ca.pem')}
        def same():return all((data/name).read_bytes()==value for name,value in before.items())
        step('Επανεγκατάσταση κρατά ταυτότητα, Manager και στοιχεία',lambda:install() and same())
        step('Απεγκατάσταση χωρίς διαγραφή κρατά δεδομένα',lambda:uninstall() and same())
        step('Εγκατάσταση με αποθηκευμένες ρυθμίσεις τις διατηρεί',lambda:install() and same())
        (data/'tls').mkdir();(data/'tls/manager.key').write_text('synthetic manager sentinel')
        (data/'clients-registry.json').write_text('{}');(data/'backup.sicb').write_text('synthetic backup')
        step('Πλήρης αφαίρεση Client',lambda:uninstall(True))
        step('Purge σβήνει Client και διατηρεί Manager/backup',lambda:
            not (data/'client.json').exists() and not (data/'client-settings.json').exists()
            and not (data/'manager-ca.pem').exists() and (data/'tls/manager.key').exists()
            and (data/'backup.sicb').exists())
    finally:
        if (home/'unins000.exe').exists():
            try:uninstall()
            except Exception as exc:print(f'FAIL cleanup: {exc}')
        print(f'ΣΥΝΟΛΟ {sum(results)}/{len(results)} '+('PASS' if all(results) else 'FAIL'),flush=True)
    return 0 if all(results) else 1

if __name__=='__main__':raise SystemExit(main())
