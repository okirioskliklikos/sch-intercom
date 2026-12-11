"""Windows CI: ακριβείς inline εντολές TestRules, χωρίς αλλαγή προφίλ δικτύου."""
from pathlib import Path
import base64
import json
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from tools.network_commands import encoded_commands


def main():
    source=(ROOT/'shared/windows-network.ps1').read_text(encoding='utf-8-sig')
    commands=encoded_commands(source,test=True)
    script=base64.b64decode(commands['NetManagerInstallSkipPrivate']).decode('utf-16le')
    script+=" -ProgramRoot 'C:\\synthetic\\πρόγραμμα ''test'''"
    create=base64.b64encode(script.encode('utf-16le')).decode()
    def run(value):
        r=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-EncodedCommand',value],capture_output=True,timeout=60)
        print('PowerShell exit='+str(r.returncode),flush=True)
        if r.stdout:print(r.stdout.decode('utf-8',errors='replace'),flush=True)
        if r.stderr:print(r.stderr.decode('utf-8',errors='replace'),flush=True)
        return r
    try:
        result=run(create)
        query="@(Get-NetFirewallRule -Name 'School Intercom Test Director *' -ErrorAction SilentlyContinue) | Select-Object Name,Profile,Action | ConvertTo-Json -Compress"
        r=subprocess.run(['powershell.exe','-NoProfile','-Command',query],capture_output=True,text=True,timeout=30)
        print('Rules: '+r.stdout+' '+r.stderr,flush=True)
        rules=json.loads(r.stdout or '[]')
        if result.returncode not in (0,3) or len(rules)!=4:raise RuntimeError('Δεν δημιουργήθηκαν 4 TestRules')
        print('PASS: inline TestRules χωρίς αλλαγή δικτύου',flush=True)
    finally:
        if run(commands['NetManagerRemove']).returncode:raise RuntimeError('Αποτυχία αφαίρεσης TestRules')
    return 0

if __name__=='__main__':raise SystemExit(main())
