"""Στιγμιότυπα πραγματικού Windows οδηγού πριν από την εγκατάσταση: καμία αλλαγή συστήματος."""
import ctypes
from ctypes import wintypes
from pathlib import Path
import subprocess
import time
from PIL import ImageGrab
import psutil


def capture(setup: Path, folder: Path) -> None:
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    user=ctypes.windll.user32
    CALLBACK=ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
    user.SendMessageW.argtypes=[wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM]
    user.SendMessageW.restype=ctypes.c_ssize_t
    process=subprocess.Popen([str(setup),'/NORESTART'])
    def windows():
        found=[]
        pids={process.pid}
        try:pids.update(child.pid for child in psutil.Process(process.pid).children(recursive=True))
        except psutil.Error:pass
        @CALLBACK
        def visit(hwnd,_):
            pid=wintypes.DWORD();user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
            if pid.value in pids and user.IsWindowVisible(hwnd):found.append(hwnd)
            return True
        user.EnumWindows(visit,0)
        return found
    try:
        handle=None
        for _ in range(80):
            matches=windows()
            if matches:handle=matches[0];break
            if process.poll() is not None:raise RuntimeError('Ο οδηγός έκλεισε πριν το screenshot')
            time.sleep(.25)
        if handle is None:raise RuntimeError('Δεν εμφανίστηκε ο οδηγός Inno')
        time.sleep(1)
        for step in (1,2):
            rect=wintypes.RECT();user.GetWindowRect(handle,ctypes.byref(rect))
            ImageGrab.grab(bbox=(rect.left,rect.top,rect.right,rect.bottom),all_screens=True).save(folder/f'manager-step-{step}.png')
            if step==1:
                buttons=[]
                @CALLBACK
                def child(hwnd,_):
                    buf=ctypes.create_unicode_buffer(256);user.GetWindowTextW(hwnd,buf,256)
                    if 'Επόμενο' in buf.value:buttons.append(hwnd)
                    return True
                user.EnumChildWindows(handle,child,0)
                if not buttons:raise RuntimeError('Δεν βρέθηκε το ελληνικό Επόμενο')
                user.SendMessageW(buttons[0],0x00F5,0,0)
                time.sleep(1)
    finally:
        # Μόνο ο dummy οδηγός, πριν πατηθεί Εγκατάσταση· κανένας Manager δεν εκτελείται.
        try:children=psutil.Process(process.pid).children(recursive=True)
        except psutil.Error:children=[]
        for child in reversed(children):
            try:child.terminate()
            except psutil.Error:pass
        psutil.wait_procs(children,timeout=10)
        if process.poll() is None:process.terminate();process.wait(timeout=10)
