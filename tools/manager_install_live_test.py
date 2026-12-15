"""Πραγματικό Windows setup σε απομονωμένους φακέλους και δοκιμαστικό AppId/κανόνες."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from tools import build_release

TEST_ID='E53774C7-B2A0-46C9-BB30-252C2E9F0254'
RUN_NAME='SchoolIntercomManagerInstallTest'


def main(argv=None):
    p=argparse.ArgumentParser(description='Αυτόματο test πραγματικού εγκαταστάτη Manager')
    p.add_argument('--tree',type=Path,required=True,help='Δέντρο manager-release από build-release')
    a=p.parse_args(argv)
    if os.name!='nt':
        print('FAIL: απαιτούνται Windows για το πραγματικό setup\nΣΥΝΟΛΟ 0/1 PASS');return 1
    import winreg
    iscc=build_release.find_iscc()
    if iscc is None:print('FAIL: δεν βρέθηκε ISCC\nΣΥΝΟΛΟ 0/1 PASS');return 1
    base=Path(tempfile.mkdtemp(prefix='sch-manager-install-'))
    home,data=base/"πρόγραμμα 'test'",base/'data'
    results=[];setups={};manager=None
    def step(name,action):
        try:passed=action() is not False
        except Exception as exc:passed=False;print(type(exc).__name__+': '+str(exc),flush=True)
        results.append(passed);print(('PASS' if passed else 'FAIL')+f' {len(results)}: {name}',flush=True)
        return passed
    def cli(*args):
        return subprocess.run([str(home/'python/python.exe'),'-m','director.installed','--data-dir',str(data),*args],
            cwd=home/'app',capture_output=True,timeout=30)
    def compile_setups():
        from tools.network_commands import generate
        generate(ROOT)
        module=a.tree/'app/shared/version.py';version_file=a.tree/'VERSION'
        original_module,original_version=module.read_bytes(),version_file.read_bytes()
        try:
            for version in ('1.0.0','1.0.1'):
                build_release.stamp_version(module,version);version_file.write_text(version+'\n',encoding='ascii')
                subprocess.run([str(iscc),f'/DAppVersion={version}',f'/DSourceDir={a.tree.resolve()}',
                    f'/DManagerAppId={TEST_ID}','/DTestBuild',f'/O{base}',str(ROOT/'installer/sch-intercom-manager.iss')],check=True)
                setups[version]=base/f'sch-intercom-manager-{version}.exe'
        finally:
            module.write_bytes(original_module);version_file.write_bytes(original_version)
    def install(version):
        log=base/f'setup-{version}-{time.time_ns()}.log'
        result=subprocess.run([str(setups[version]),'/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',
            f'/DIR={home}',f'/DATADIR={data}',f'/RUNNAME={RUN_NAME}',f'/LOG={log}','/NODESKTOP','/NOPRIVATENET'],timeout=300)
        if result.returncode:
            print(log.read_text(encoding='utf-8-sig',errors='replace')[-8000:] if log.exists() else 'Δεν γράφτηκε log setup',flush=True)
            raise RuntimeError(f'Το setup επέστρεψε {result.returncode}')
        return (home/'unins000.exe').exists()
    def reject_downgrade():
        paths=[home/'VERSION',home/'app/shared/version.py',data/'director-gui.json',data/'install-code.json',data/'clients-registry.json']
        paths.extend((data/'tls').glob('*'))
        def state():return {str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths if p.is_file()}
        before_state=state();snapshots=sorted(p.name for p in (home/'pre-update').iterdir())
        result=subprocess.run([str(setups['1.0.0']),'/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',
            f'/DIR={home}',f'/DATADIR={data}',f'/RUNNAME={RUN_NAME}','/NODESKTOP','/NOPRIVATENET'],timeout=120)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,rf'Software\Microsoft\Windows\CurrentVersion\Uninstall\{{{TEST_ID}}}_is1') as key:
            version=winreg.QueryValueEx(key,'DisplayVersion')[0]
        return (result.returncode==7 and state()==before_state and version=='1.0.1'
                and sorted(p.name for p in (home/'pre-update').iterdir())==snapshots)
    def identity():
        cert=data/'tls/director-tls.crt'
        return cert.read_bytes(),(data/'install-code.json').read_bytes()
    def run_value():
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\CurrentVersion\Run') as key:
            return winreg.QueryValueEx(key,RUN_NAME)[0]
    def firewall_present(expected=True):
        script = """$rules = @(Get-NetFirewallRule -Name 'School Intercom Test Director *' -ErrorAction SilentlyContinue)
@{count=$rules.Count; safe=@($rules | Where-Object { ([int]$_.Profile -ne 3) -or ([int]$_.Action -ne 2) }).Count} | ConvertTo-Json -Compress"""
        r=subprocess.run(['powershell.exe','-NoProfile','-Command',script],capture_output=True,text=True,timeout=30)
        print('Firewall query: exit=' + str(r.returncode) + ' stdout=' + r.stdout.strip() + ' stderr=' + r.stderr.strip(),flush=True)
        if r.returncode: return False
        value=json.loads(r.stdout)
        return value['count']==(4 if expected else 0) and value['safe']==0
    def start_tray():
        nonlocal manager
        manager=subprocess.Popen([str(home/'python/pythonw.exe'),'-m','director.launcher','--data-dir',str(data),'--tray',
            '--test-tone','silent','--port','51555','--discovery-port','51556','--enrollment-port','51559','--update-port','51560'],cwd=home/'app')
        for _ in range(60):
            if cli('status').returncode==0:return True
            if manager.poll() is not None:return False
            time.sleep(.25)
        return False
    try:
        if not step('Μεταγλώττιση 2 πραγματικών setup με χωριστό AppId',compile_setups):return 1
        if not step('Καθαρή εγκατάσταση χωρίς προηγούμενη Python',lambda:install('1.0.0')):return 1
        step('Οι τέσσερις δοκιμαστικοί κανόνες Firewall δημιουργήθηκαν',firewall_present)
        before=identity()
        step('Ταυτότητα και κωδικός δημιουργήθηκαν στο τέλος setup',lambda:all(before))
        step('Autostart HKCU με --tray και σωστό φάκελο',lambda:'--tray' in run_value() and str(home) in run_value())
        step('Ρύθμιση κλεισίματος στο systray',lambda:json.loads((data/'director-gui.json').read_text())['close_to_tray'] is True)
        step('Επανεγκατάσταση ίδιας έκδοσης',lambda:install('1.0.0'))
        step('Ίδιο πιστοποιητικό και κωδικός μετά επανεγκατάσταση',lambda:identity()==before)
        step('Νεότερη έκδοση',lambda:install('1.0.1'))
        step('Διατήρηση ταυτότητας και τοπικό αντίγραφο ενημέρωσης',lambda:identity()==before and any((home/'pre-update').iterdir()))
        step('Αυτόματη εκκίνηση με --tray',start_tray)
        step('Απόρριψη παλαιότερου Manager χωρίς αλλαγές',reject_downgrade)
        step('Η φραγή δεν σταματά τον ανοικτό Manager',lambda:manager.poll() is None and cli('status').returncode==0)
        step('Κανονικός τερματισμός χωρίς kill',lambda:cli('stop').returncode==0)
        if manager is not None:step('Η διεργασία Manager έκλεισε',lambda:manager.wait(timeout=30)==0)
        def uninstall():
            subprocess.run([str(home/'unins000.exe'),'/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART'],check=True,timeout=300)
            deadline=time.monotonic()+90
            while (home/'unins000.exe').exists() and time.monotonic()<deadline:
                time.sleep(.25)
            return not (home/'unins000.exe').exists() and identity()==before and not (home/'pre-update').exists() and not (home/'logs').exists()
        step('Απεγκατάσταση με διατήρηση δεδομένων',uninstall)
        step('Οι δοκιμαστικοί κανόνες Firewall αφαιρέθηκαν',lambda:firewall_present(False))
        def client_purge():
            from client.ctl import purge
            from client.install_paths import Layout
            (data/'client.json').write_text('{}');purge(Layout(home,data));return identity()==before
        step('Client purge διατηρεί Manager',client_purge)
        def manager_purge():
            install('1.0.1')
            (data/'client.json').write_text('{}');(data/'backup.sicb').write_text('test')
            (home/'pre-update'/'test').mkdir(parents=True, exist_ok=True)
            (home/'pre-update'/'test'/'identity').write_text('snapshot')
            (home/'logs').mkdir(exist_ok=True)
            (home/'logs'/'test.log').write_text('log')
            subprocess.run([str(home/'unins000.exe'),'/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/PURGE'],check=True,timeout=300)
            deadline=time.monotonic()+90
            while (home/'unins000.exe').exists() and time.monotonic()<deadline:
                time.sleep(.25)
            return not (data/'tls').exists() and (data/'client.json').exists() and (data/'backup.sicb').exists() and not (home/'pre-update').exists() and not (home/'logs').exists()
        step('Διαγραφή δεδομένων Manager διατηρεί Client και backup',manager_purge)
    finally:
        if (home/'python/python.exe').exists():
            try:cli('stop')
            except Exception:pass
        if (home/'unins000.exe').exists():
            try:subprocess.run([str(home/'unins000.exe'),'/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART'],timeout=120)
            except Exception:pass
        if results and not all(results):
            for log in sorted(base.glob('setup-*.log')):
                text=log.read_text(encoding='utf-8-sig',errors='replace')
                print('\n'.join(line for line in text.splitlines() if 'Manager network:' in line),flush=True)
        # Καμία βίαιη διακοπή Manager. Διατηρούμε προσωρινά αρχεία σε αστοχία.
        if results and all(results):shutil.rmtree(base,ignore_errors=True)
        else:print('Αρχεία αποτυχίας: '+str(base))
        print(f'ΣΥΝΟΛΟ {sum(results)}/{len(results)} PASS',flush=True)
    return 0 if all(results) else 1

if __name__=='__main__':raise SystemExit(main())
