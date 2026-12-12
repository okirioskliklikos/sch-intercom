"""Κατάσταση δικτύου/ανύψωση Windows, χωρίς εξάρτηση Qt."""
import base64
import json
import os
from pathlib import Path
import subprocess

SCRIPT = Path(__file__).with_name('windows-network.ps1')
# Σταθερό περιεχόμενο εφαρμογής: ποτέ ανάγνωση εξωτερικού script στην ανύψωση.
PRIVATE_SCRIPT = """$ErrorActionPreference = 'Stop'
try {
 foreach ($network in @(Get-NetConnectionProfile | Where-Object { $_.NetworkCategory -eq 'Public' })) {
  Set-NetConnectionProfile -InterfaceIndex $network.InterfaceIndex -NetworkCategory Private
 }
 exit 0
} catch { exit 1 }
"""


def private_command() -> list[str]:
    value = base64.b64encode(PRIVATE_SCRIPT.encode('utf-16le')).decode('ascii')
    return ['powershell.exe', '-NoProfile', '-NonInteractive', '-EncodedCommand', value]



def command(action: str, *, script=SCRIPT) -> list[str]:
    if action not in ('Query', 'Private', 'ManagerInstall', 'ManagerRemove'):
        raise ValueError('Άγνωστη ενέργεια δικτύου')
    return ['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
            '-File', str(script), '-Action', action]


def query() -> dict:
    if os.name != 'nt': return {'public': False, 'profiles': []}
    result = subprocess.run(command('Query'), capture_output=True, timeout=15,
                            encoding='utf-8', errors='replace', creationflags=0x08000000)
    if result.returncode: raise OSError('Δεν διαβάζεται η κατάσταση δικτύου Windows')
    value = json.loads(result.stdout)
    if not isinstance(value, dict): raise ValueError('Μη έγκυρη κατάσταση δικτύου')
    return value


def make_private() -> bool:
    if os.name != 'nt': return False
    if not query().get('public'): return True
    # Το runas εκτελεί μόνο τη σταθερή ενσωματωμένη ενέργεια Private.
    from ctypes import wintypes
    import ctypes
    class SHELLEXECUTEINFO(ctypes.Structure):
        _fields_ = [('cbSize', wintypes.DWORD), ('fMask', wintypes.ULONG), ('hwnd', wintypes.HWND),
            ('lpVerb', wintypes.LPCWSTR), ('lpFile', wintypes.LPCWSTR), ('lpParameters', wintypes.LPCWSTR),
            ('lpDirectory', wintypes.LPCWSTR), ('nShow', ctypes.c_int), ('hInstApp', wintypes.HINSTANCE),
            ('lpIDList', ctypes.c_void_p), ('lpClass', wintypes.LPCWSTR), ('hkeyClass', wintypes.HKEY),
            ('dwHotKey', wintypes.DWORD), ('hIcon', wintypes.HANDLE), ('hProcess', wintypes.HANDLE)]
    ctypes.windll.shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(SHELLEXECUTEINFO)]
    ctypes.windll.shell32.ShellExecuteExW.restype = wintypes.BOOL
    ctypes.windll.kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    ctypes.windll.kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    ctypes.windll.kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    info = SHELLEXECUTEINFO()
    info.cbSize = ctypes.sizeof(info); info.fMask = 0x40; info.lpVerb = 'runas'
    info.lpFile = 'powershell.exe'; info.lpParameters = subprocess.list2cmdline(private_command()[1:])
    info.nShow = 0
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)): return False
    try:
        ctypes.windll.kernel32.WaitForSingleObject(info.hProcess, 0xFFFFFFFF)
        status = wintypes.DWORD()
        ctypes.windll.kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(status))
        return status.value == 0
    finally: ctypes.windll.kernel32.CloseHandle(info.hProcess)
