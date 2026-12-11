"""Στιγμιότυπα πραγματικού Windows οδηγού πριν από την εγκατάσταση: καμία αλλαγή συστήματος."""
import ctypes
import json
from ctypes import wintypes
from pathlib import Path
import subprocess
import time
from PIL import ImageGrab
import psutil


def capture(setup: Path, folder: Path, *, role='manager', args=(), expected_titles=None, remove=False) -> None:
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    user=ctypes.windll.user32
    CALLBACK=ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
    user.SendMessageW.argtypes=[wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM]
    user.SendMessageW.restype=ctypes.c_ssize_t
    user.PostMessageW.argtypes=[wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM]
    user.PostMessageW.restype=wintypes.BOOL
    process=subprocess.Popen([str(setup),'/NORESTART',*args])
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
        records=[]
        def controls(parent=None):
            found=[]
            @CALLBACK
            def child(hwnd,_):
                if user.IsWindowVisible(hwnd):
                    buf=ctypes.create_unicode_buffer(1024);user.GetWindowTextW(hwnd,buf,1024)
                    found.append((hwnd,buf.value.replace('&','')))
                return True
            user.EnumChildWindows(handle if parent is None else parent,child,0)
            return found
        for step in (1,2):
            children=controls();texts=[text for _,text in children]
            if role=='client' and step==1:
                for hwnd,text in children:
                    if text in ('Εγκατάσταση','Ενημέρωση / επανεγκατάσταση'):
                        assert user.SendMessageW(hwnd,0x00F0,0,0)==1, ('default action',text)
            if role=='client' and remove and step==2:
                checkbox=next(hwnd for hwnd,text in children if text=='Διαγραφή και των δεδομένων του Client')
                assert user.SendMessageW(checkbox,0x00F0,0,0)==0, 'Το purge δεν πρέπει να είναι προεπιλεγμένο'
            if expected_titles:
                assert expected_titles[step-1] in texts, (expected_titles[step-1],texts,[[text for _,text in controls(window)] for window in windows()])
            assert any('Επόμενο >' in text or 'Εγκατάσταση' == text or 'Απεγκατάσταση' == text for text in texts), texts
            if step==1:
                assert any(text=='Επόμενο >' for text in texts), texts
            if step==2:
                assert any('< Προηγούμενο' in text for text in texts), texts
            rect=wintypes.RECT();user.GetWindowRect(handle,ctypes.byref(rect))
            shot=ImageGrab.grab(bbox=(rect.left,rect.top,rect.right,rect.bottom),all_screens=True).convert('RGB')
            # Πραγματικά pixels και όχι απλώς έλεγχος του πηγαίου κώδικα.
            width,height=shot.size
            rows=[y for y in range(min(height//3,160))
                  if sum(shot.getpixel((x,y))==(238,238,238) for x in range(width))>width*.8]
            lines=[y for y in range(min(height//3,160))
                   if sum(shot.getpixel((x,y))==(136,136,136) for x in range(width))>width*.8]
            shot.save(folder/f'{role}-step-{step}.png')
            assert rows and len(lines)>=2, ('header pixels', rows,lines)
            records.append({'step':step,'texts':texts,'header_rows':rows,'border_rows':lines})
            if step==1:
                if remove:
                    radio=next(hwnd for hwnd,text in children if text=='Απεγκατάσταση')
                    user.SendMessageW(radio,0x00F5,0,0)
                    assert user.SendMessageW(radio,0x00F0,0,0)==1, 'Δεν επιλέχθηκε η αφαίρεση'
                button=next(hwnd for hwnd,text in children if 'Επόμενο' in text)
                user.PostMessageW(button,0x00F5,0,0)
                time.sleep(1)
        (folder/'ui-checks.json').write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf-8')
        print(f'PASS: {role} UI {folder.name}: τίτλοι, πλοήγηση και χρώματα κεφαλίδας',flush=True)
    finally:
        # Μόνο ο dummy οδηγός, πριν πατηθεί Εγκατάσταση· κανένας Manager δεν εκτελείται.
        try:children=psutil.Process(process.pid).children(recursive=True)
        except psutil.Error:children=[]
        for child in reversed(children):
            try:child.terminate()
            except psutil.Error:pass
        psutil.wait_procs(children,timeout=10)
        if process.poll() is None:process.terminate();process.wait(timeout=10)
