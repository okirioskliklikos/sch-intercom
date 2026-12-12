"""Μεταγλώττιση πραγματικών .iss με μικρό dummy payload· δεν εκτελεί setup/UAC."""
from pathlib import Path
import subprocess
import tempfile
import sys
import os

CLIENT_UI_ID='D810CF47-3881-4D47-AC46-0A42B0EB34B2'
MANAGER_UI_ID='2EE68D3C-929F-46E4-94B7-1DB94D668B78'
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))


def capture_client(setup, folder, work):
    import winreg
    from tools.installer_screenshots import capture
    key_name=rf'Software\Microsoft\Windows\CurrentVersion\Uninstall\{{{CLIENT_UI_ID}}}_is1'
    ui_args=[f'/DIR={work / "ui-client"}']
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,key_name): pass
        print('SKIP: υπάρχει καταχώριση προηγούμενης δοκιμής UI Client')
        return
    except FileNotFoundError: pass
    empty=work/'client-empty';empty.mkdir()
    saved=work/'client-saved';saved.mkdir();(saved/'client.json').write_text('{}')
    capture(setup,folder/'new',role='client',args=[*ui_args,f'/DATADIR={empty}'],
            expected_titles=['Βήμα 1: Επιλογή ενέργειας','Βήμα 2: Εντοπισμός Manager'])
    capture(setup,folder/'saved',role='client',args=[*ui_args,f'/DATADIR={saved}'],
            expected_titles=['Βήμα 1: Επιλογή ενέργειας','Βήμα 2: Επιπλέον ενέργειες'])
    capture(setup,folder/'enrollment',role='client',args=[*ui_args,f'/DATADIR={empty}','/UIPREVIEW=1','/CODE=AAAA-BBBB-CCCC'],
            expected_titles=['Βήμα 1: Επιλογή ενέργειας','Βήμα 2: Εντοπισμός Manager','Βήμα 3: Κωδικός εγκατάστασης','Βήμα 4: Στοιχεία υπολογιστή'])
    capture(setup,folder/'notice-wrap',role='client',args=[*ui_args,f'/DATADIR={saved}','/UIPREVIEW=notice-wrap'],
            wrap_notice=True,expected_titles=['Βήμα 1: Επιλογή ενέργειας','Βήμα 2: Επιπλέον ενέργειες'])
    fake=work/'existing-client';fake.mkdir();(fake/'unins000.exe').write_bytes(b'compile-only')
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER,key_name) as key:
            winreg.SetValueEx(key,'Inno Setup: App Path',0,winreg.REG_SZ,str(fake))
            winreg.SetValueEx(key,'DisplayVersion',0,winreg.REG_SZ,'1.0.0')
        capture(setup,folder/'update',role='client',args=[*ui_args,f'/DATADIR={saved}'],
                expected_titles=['Βήμα 1: Επιλογή ενέργειας','Βήμα 2: Επιπλέον ενέργειες'])
        capture(setup,folder/'missing-data',role='client',args=[*ui_args,f'/DATADIR={empty}'],
                expected_titles=['Βήμα 1: Επιλογή ενέργειας','Βήμα 2: Εντοπισμός Manager'])
        capture(setup,folder/'remove',role='client',args=[*ui_args,f'/DATADIR={saved}'],remove=True,
                expected_titles=['Βήμα 1: Επιλογή ενέργειας','Βήμα 2: Απεγκατάσταση'])
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,key_name,0,winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key,'DisplayVersion',0,winreg.REG_SZ,'2.0.0')
        capture(setup,folder/'newer-remove',role='client',args=[*ui_args,f'/DATADIR={saved}'],remove=True,
                expected_titles=['Βήμα 1: Επιλογή ενέργειας','Βήμα 2: Απεγκατάσταση'])
    finally: winreg.DeleteKey(winreg.HKEY_CURRENT_USER,key_name)


def check_pascal_network_encoding(compiler, tree, work):
    import base64
    from tools.network_commands import ACTIONS, PREFIX
    out=work/'encoding';out.mkdir()
    subprocess.run([str(compiler),'/DAppVersion=1.0.0','/DTestBuild',f'/DSourceDir={tree}',f'/O{out}',
                    str(ROOT/'installer/sch-intercom-manager.iss')],check=True)
    result_file=out/'encoded.txt'
    app_path="C:\\synthetic\\πρόγραμμα 'test'"
    subprocess.run([str(out/'sch-intercom-manager-1.0.0.exe'),'/VERYSILENT','/SUPPRESSMSGBOXES',
                    f'/NETWORKENCODINGTEST={result_file}',f'/ENCODINGROOT={app_path}'],timeout=30)
    assert Path(str(result_file)+'.versions').read_text(encoding='ascii')=='1,1,-1,0'
    args=result_file.read_text(encoding='ascii')
    assert args.startswith(PREFIX),args[:120]
    decoded=base64.b64decode(args[len(PREFIX):],validate=True).decode('utf-16le')
    source=(ROOT/'shared/windows-network.ps1').read_text(encoding='utf-8-sig')
    expected='& {\n'+source+'\n} '+ACTIONS['NetManagerInstallSkipPrivate']+' -TestRules -ProgramRoot '+"'"+app_path.replace("'","''")+"'"
    if decoded!=expected:
        first=next((i for i,(a,b) in enumerate(zip(decoded,expected)) if a!=b),min(len(decoded),len(expected)))
        raise AssertionError(('Pascal UTF16 mismatch',first,repr(decoded[max(0,first-50):first+100]),repr(expected[max(0,first-50):first+100]),len(decoded),len(expected)))
    print('PASS: ακριβής Pascal UTF-16LE/Base64 εντολή με ελληνικά και απόστροφο',flush=True)


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    from tools.build_release import find_iscc, write_icon
    compiler=find_iscc(sys.argv[1] if len(sys.argv)>1 else None)
    if compiler is None:raise SystemExit('Δεν βρέθηκε ISCC')
    if not (ROOT/'installer/Greek.isl').exists():raise SystemExit('Λείπει το Greek.isl')
    from tools.network_commands import generate
    generate(ROOT)
    with tempfile.TemporaryDirectory() as work:
        tree=Path(work)/'payload';tree.mkdir()
        for name in ('python/python.exe','python/pythonw.exe','app/dummy.py','VERSION'):
            path=tree/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'compile-only')
        write_icon(tree/'app.ico')
        from shared.ui.installer_assets import write_assets
        write_assets(tree)
        failures = []
        for role in ('client','manager'):
            result = subprocess.run([str(compiler),'/DAppVersion=1.0.0','/DTestBuild',f'/DClientAppId={CLIENT_UI_ID}',f'/DManagerAppId={MANAGER_UI_ID}',f'/DSourceDir={tree}',f'/O{work}',
                            str(ROOT/f'installer/sch-intercom-{role}.iss')])
            if result.returncode:
                failures.append(role)
                continue
            print(f'PASS: μεταγλώττιση {role}',flush=True)
            if role == 'client' and os.environ.get('SCH_CAPTURE_INSTALLER'):
                capture_client(Path(work)/'sch-intercom-client-1.0.0-setup.exe',Path(os.environ['SCH_CAPTURE_INSTALLER'])/'client',Path(work))
            if role == 'manager' and os.environ.get('SCH_CAPTURE_INSTALLER'):
                from tools.installer_screenshots import capture
                setup = Path(work)/'sch-intercom-manager-1.0.0.exe'
                shots = Path(os.environ['SCH_CAPTURE_INSTALLER'])
                ui_args=[f'/DIR={Path(work) / "ui-manager"}']
                capture(setup, shots,args=ui_args)
                capture(setup,shots/'notice-wrap',args=[*ui_args,'/UIPREVIEW=notice-wrap'],wrap_notice=True)
                capture(setup,shots/'progress',args=[*ui_args,'/UIPREVIEW=progress'],progress=True,
                        expected_titles=['Εγκατάσταση'])
                for state in ('finish','finish-error'):
                    capture(setup,shots/state,args=[*ui_args,f'/UIPREVIEW={state}'],finish=True,
                            expected_titles=['Η εγκατάσταση του School Intercom Manager ολοκληρώθηκε'])
                import winreg
                key_name = rf'Software\Microsoft\Windows\CurrentVersion\Uninstall\{{{MANAGER_UI_ID}}}_is1'
                try:
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_name): pass
                    has_existing = True
                except FileNotFoundError: has_existing = False
                if not has_existing:
                    fake = Path(work)/'existing'; fake.mkdir()
                    (fake/'unins000.exe').write_bytes(b'compile-only')
                    try:
                        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_name) as key:
                            winreg.SetValueEx(key, 'Inno Setup: App Path', 0, winreg.REG_SZ, str(fake))
                            winreg.SetValueEx(key, 'DisplayVersion', 0, winreg.REG_SZ, '0.9.9')
                        capture(setup, shots/'existing',args=ui_args)
                        capture(setup,shots/'remove',args=ui_args,remove=True,
                                expected_titles=['Βήμα 1: Εγκατάσταση','Βήμα 2: Απεγκατάσταση'])
                        capture(setup,shots/'purge',args=ui_args,remove=True,purge=True,
                                expected_titles=['Βήμα 1: Εγκατάσταση','Βήμα 2: Απεγκατάσταση'])
                        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,key_name,0,winreg.KEY_SET_VALUE) as key:
                            winreg.SetValueEx(key,'DisplayVersion',0,winreg.REG_SZ,'1.0.0')
                        capture(setup,shots/'reinstall',args=ui_args)
                        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,key_name,0,winreg.KEY_SET_VALUE) as key:
                            winreg.SetValueEx(key,'DisplayVersion',0,winreg.REG_SZ,'2.0.0')
                        capture(setup,shots/'newer-remove',args=ui_args,remove=True,
                                expected_titles=['Βήμα 1: Εγκατάσταση','Βήμα 2: Απεγκατάσταση'])
                    finally:
                        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_name)
        if failures: raise SystemExit('FAIL μεταγλώττισης: ' + ', '.join(failures))
        check_pascal_network_encoding(compiler,tree,Path(work))
    print('ΣΥΝΟΛΟ 2/2 PASS (μόνο μεταγλώττιση)')

if __name__=='__main__':main()
