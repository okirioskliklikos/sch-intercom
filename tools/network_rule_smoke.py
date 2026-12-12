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
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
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
    def plain(script):
        return subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],capture_output=True,text=True,timeout=30)
    try:
        result=run(create)
        query="@(Get-NetFirewallRule -Name 'School Intercom Test Director *' -ErrorAction SilentlyContinue) | Select-Object Name,Profile,Action | ConvertTo-Json -Compress"
        r=subprocess.run(['powershell.exe','-NoProfile','-Command',query],capture_output=True,text=True,timeout=30)
        print('Rules: '+r.stdout+' '+r.stderr,flush=True)
        rules=json.loads(r.stdout or '[]')
        if result.returncode!=0 or len(rules)!=4 or any(rule['Profile']!=3 or rule['Action']!=2 for rule in rules):
            raise RuntimeError('Δεν δημιουργήθηκαν 4 κανόνες Allow μόνο Private/Domain')
        print('PASS: 4 inline TestRules χωρίς αλλαγή δικτύου',flush=True)
        block=plain("New-NetFirewallRule -Name 'School Intercom Audit Test Block' -DisplayName 'School Intercom Audit Test Block' -Direction Inbound -Action Block -LocalPort 50555 -Protocol TCP -Profile Private -RemoteAddress LocalSubnet | Out-Null")
        if block.returncode:raise RuntimeError(block.stderr)
        if run(create).returncode!=3:raise RuntimeError('Δεν εντοπίστηκε ο Block κανόνας')
        exists=plain("if (@(Get-NetFirewallRule -Name 'School Intercom Audit Test Block').Count -ne 1) { exit 1 }")
        if exists.returncode:raise RuntimeError('Ο έλεγχος διέγραψε τον Block κανόνα')
        print('PASS: εντοπισμός Block χωρίς διαγραφή του',flush=True)
    finally:
        plain("Get-NetFirewallRule -Name 'School Intercom Audit Test Block' -ErrorAction SilentlyContinue | Remove-NetFirewallRule")
        if run(commands['NetManagerRemove']).returncode:raise RuntimeError('Αποτυχία αφαίρεσης TestRules')
    return 0

if __name__=='__main__':raise SystemExit(main())
