import os,sys,ctypes as c,subprocess
from ctypes import wintypes as w

def adapters():
    if sys.platform!='win32': return 'N/A'
    try:
        cmd='Get-CimInstance Win32_VideoController | ForEach-Object { "$($_.Name) / $($_.DriverVersion)" }'
        return subprocess.check_output([os.path.join(os.environ['SystemRoot'],'System32','WindowsPowerShell','v1.0','powershell.exe'),'-NoProfile','-NonInteractive','-Command',cmd],timeout=8,creationflags=subprocess.CREATE_NO_WINDOW).decode('mbcs','replace').strip()
    except Exception: return 'N/A'

class Value(c.Structure):
    _fields_=[('status',w.DWORD),('number',c.c_double)]
class Item(c.Structure):
    _fields_=[('name',w.LPWSTR),('val',Value)]
class GPU:
    def __init__(self):
        self.ok=False
        if sys.platform!='win32':return
        self.api=c.WinDLL('pdh')
        self.query,self.counter=w.HANDLE(),w.HANDLE()
        if self.api.PdhOpenQueryW(None,0,c.byref(self.query)):return
        if self.api.PdhAddEnglishCounterW(self.query,r'\GPU Engine(*)\Utilization Percentage',0,c.byref(self.counter)):return
        self.ok=True
        self.sample()
    def sample(self):
        if not self.ok or self.api.PdhCollectQueryData(self.query):return None
        size,n=w.DWORD(),w.DWORD()
        def get(buf):
            return self.api.PdhGetFormattedCounterArrayW(self.counter,0x200,c.byref(size),c.byref(n),buf)
        get(None)
        if not size.value:return None
        buf=c.create_string_buffer(size.value)
        if get(buf):return None
        array=c.cast(buf,c.POINTER(Item))
        values=[x.val.number for x in array[:n.value] if x.name and x.name.startswith(f'pid_{os.getpid()}_') and x.val.status in (0,1)]
        return max(values,default=None)
