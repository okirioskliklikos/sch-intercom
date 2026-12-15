"""Στιγμιότυπα πραγματικού Windows οδηγού πριν από την εγκατάσταση: καμία αλλαγή συστήματος."""
import ctypes
import getpass
import json
from ctypes import wintypes
from pathlib import Path
import subprocess
import time
from PIL import ImageGrab
import psutil


def check_layout(shot, controls):
    """Μετρήσεις ορατών native controls και pixels στο πραγματικό screenshot."""
    def find(prefix):
        return next((c for c in controls if c['text'].startswith(prefix)),None)
    results=[]
    intro=find('Θα εγκατασταθεί ο ')
    product=next((c for c in controls if c['text'].startswith('School Intercom ') and 'StaticText' in c['class']),None)
    if intro and product:
        assert intro['font_weight']<700 and product['font_weight']>=700, ('product emphasis',intro,product)
        assert product['rect'][1]>=intro['rect'][1], ('product flow',intro,product)
        results.append({'bold_product':product['text'],'weight':product['font_weight']})
        if 'Manager' in product['text']:
            account=find(getpass.getuser()+'.')
            assert account and account['font_weight']>=700, ('account emphasis',account,product)
            suffix=find(' για τον λογαριασμό ')
            assert suffix and suffix['font_weight']<700, ('account prefix',suffix)
            results.append({'bold_account':account['text'],'weight':account['font_weight']})
    title=find('Βήμα ')
    if title:
        x,y,r,b=title['rect']
        subtitles=[c for c in controls if c['text'] and 'StaticText' in c['class']
                   and c['rect'][1]>=b and c['rect'][1]<b+35]
        if subtitles:
            sub=min(subtitles,key=lambda c:c['rect'][1]);sx,sy,_,_=sub['rect']
            assert sx==x, ('header indent',title,sub)
            assert 0<=sy-b<=8, ('header gap',title,sub)
            results.append('header aligned')
    pairs=[
        ('Ενημέρωση','Η ταυτότητα,'),('Επανεγκατάσταση','Η ταυτότητα,'),
        ('Ενημέρωση / επανεγκατάσταση','Δεν βρέθηκαν αποθηκευμένες ρυθμίσεις.'),
        ('Απεγκατάσταση','Αφαιρείται το πρόγραμμα.'),
        ('Εγκατάσταση','Θα εγκατασταθεί ο '),
        ('Εγκατάσταση','Βρέθηκαν αποθηκευμένες ρυθμίσεις Client.'),
        ('Αυτόματη εκκίνηση με τα Windows','Ο Manager ξεκινά'),
        ('Ορισμός του δικτύου','Σε δημόσιο δίκτυο'),
        ('Εξαίρεση του φακέλου','Ζητά κωδικό'),
        ('Διαγραφή και όλων','Ταυτότητα, αίθουσες,'),
        ('Διαγραφή και των δεδομένων','Χωρίς αυτή την επιλογή,'),
    ]
    for choice_prefix,hint_prefix in pairs:
        # Avoid buttons/header labels with the same caption as the native choice.
        choice=next((c for c in controls if c['text'].startswith(choice_prefix)
                     and ('RadioButton' in c['class'] or 'CheckBox' in c['class'])),None)
        hint=find(hint_prefix)
        if not choice or not hint:continue
        x,y,r,b=choice['rect'];hx,hy,hr,hb=hint['rect']
        assert abs((hx-x)-(b-y))<=3, ('explanation indent',choice,hint)
        assert 0<=hy-b<=6, ('explanation gap',choice,hint)
        region=shot.crop((hx,hy,hr,hb))
        assert (85,85,85) in region.getdata(), ('muted text pixels',hint)
        results.append({'choice':choice['text'],'hint':hint['text'],'indent':hx-x,'gap':hy-b,'gray':'#555555'})
    # The next choice follows the actual wrapped hint by a 12-unit group gap.
    for check in results:
        if not isinstance(check,dict) or 'hint' not in check:continue
        hint=next(c for c in controls if c['text']==check['hint'])
        below=[c for c in controls if ('RadioButton' in c['class'] or 'CheckBox' in c['class'])
               and c['rect'][1]>=hint['rect'][3]]
        if below:
            following=min(below,key=lambda c:c['rect'][1])
            gap=following['rect'][1]-hint['rect'][3]
            assert 8<=gap<=28, ('choice group gap',hint,following,gap)
            check['next_group_gap']=gap
    for prefix in ('Θα ζητηθεί κωδικός διαχειριστή μία φορά', 'Αν δεν δοθεί κωδικός διαχειριστή,'):
        notice=find(prefix)
        if not notice:continue
        assert '\n' not in notice['text'] and '\r' not in notice['text'], ('forced line break',notice)
        x,y,r,b=notice['rect'];px,py,pr,pb=notice['parent_rect']
        assert abs(r-pr)<=1, ('notice available width',notice)
        assert 10<=pb-b<=30, ('notice bottom padding',notice)
        assert y>=py+(pb-py)*.7, ('notice must be at page bottom',notice)
        icon_top=max(py,y-20)
        icon=shot.crop((px,icon_top,min(x,pr),min(pb,y+35)))
        blue=[iy+icon_top for iy in range(icon.height)
              if any(icon.getpixel((ix,iy))==(0,120,215) for ix in range(icon.width))]
        assert blue, ('notice info icon',notice)
        icon_center=(min(blue)+max(blue)+1)/2
        line_center=y+notice['first_line_height']/2
        assert abs(icon_center-line_center)<=1, ('notice first line center',notice,icon_center,line_center)
        results.append({'notice':notice['text'],'bottom_padding':pb-b,'uses_full_width':True,
                        'first_line_height':notice['first_line_height'],'text_height':b-y,
                        'icon_center_y':icon_center,'first_line_center_y':line_center})
    return results


def capture(setup: Path, folder: Path, *, role='manager', args=(), expected_titles=None, remove=False, purge=False, finish=False, progress=False, wrap_notice=False) -> None:
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    user=ctypes.windll.user32;gdi=ctypes.windll.gdi32
    class LOGFONTW(ctypes.Structure):
        _fields_=[('height',ctypes.c_long),('width',ctypes.c_long),('escapement',ctypes.c_long),
                  ('orientation',ctypes.c_long),('weight',ctypes.c_long),('italic',wintypes.BYTE),
                  ('underline',wintypes.BYTE),('strikeout',wintypes.BYTE),('charset',wintypes.BYTE),
                  ('outprecision',wintypes.BYTE),('clipprecision',wintypes.BYTE),('quality',wintypes.BYTE),
                  ('pitch',wintypes.BYTE),('face',wintypes.WCHAR*32)]
    gdi.GetObjectW.argtypes=[wintypes.HANDLE,ctypes.c_int,ctypes.c_void_p]
    gdi.GetObjectW.restype=ctypes.c_int
    user.GetDC.argtypes=[wintypes.HWND];user.GetDC.restype=wintypes.HDC
    user.ReleaseDC.argtypes=[wintypes.HWND,wintypes.HDC]
    gdi.SelectObject.argtypes=[wintypes.HDC,wintypes.HANDLE];gdi.SelectObject.restype=wintypes.HANDLE
    user.DrawTextW.argtypes=[wintypes.HDC,wintypes.LPCWSTR,ctypes.c_int,ctypes.POINTER(wintypes.RECT),wintypes.UINT]
    user.DrawTextW.restype=ctypes.c_int
    CALLBACK=ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
    user.SendMessageW.argtypes=[wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM]
    user.SendMessageW.restype=ctypes.c_ssize_t
    user.PostMessageW.argtypes=[wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM]
    user.PostMessageW.restype=wintypes.BOOL
    user.GetParent.argtypes=[wintypes.HWND];user.GetParent.restype=wintypes.HWND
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
        steps=len(expected_titles) if expected_titles else 2
        for step in range(1,steps+1):
            children=controls();texts=[text for _,text in children]
            if role=='client' and step==1:
                for hwnd,text in children:
                    if text in ('Εγκατάσταση','Ενημέρωση / επανεγκατάσταση'):
                        assert user.SendMessageW(hwnd,0x00F0,0,0)==1, ('default action',text)
            if role=='client' and remove and step==2:
                checkbox=next(hwnd for hwnd,text in children if text=='Διαγραφή και των δεδομένων του Client')
                assert user.SendMessageW(checkbox,0x00F0,0,0)==0, 'Το purge δεν πρέπει να είναι προεπιλεγμένο'
            if purge and step==2:
                checkbox=next(hwnd for hwnd,text in children if text.startswith('Διαγραφή και όλων'))
                user.SendMessageW(checkbox,0x00F5,0,0)
                time.sleep(.2)
                children=controls();texts=[text for _,text in children]
                assert 'Απεγκατάσταση και διαγραφή' in texts, texts
            if expected_titles:
                assert expected_titles[step-1] in texts, (expected_titles[step-1],texts,[[text for _,text in controls(window)] for window in windows()])
            assert progress or any('Επόμενο >' in text or 'Εγκατάσταση' == text or text.startswith('Απεγκατάσταση') or (finish and text=='Τέλος') for text in texts), texts
            if step==1 and not finish and not progress:
                assert any(text=='Επόμενο >' for text in texts), texts
            if step>=2:
                assert any('< Προηγούμενο' in text for text in texts), texts
            rect=wintypes.RECT();user.GetWindowRect(handle,ctypes.byref(rect))
            # GetWindowRect includes invisible resize borders; capture the visible frame only.
            visible=wintypes.RECT()
            if ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(handle),9,ctypes.byref(visible),ctypes.sizeof(visible))==0:
                rect=visible
            shot=ImageGrab.grab(bbox=(rect.left,rect.top,rect.right,rect.bottom),all_screens=True).convert('RGB')
            # Πραγματικά pixels και όχι απλώς έλεγχος του πηγαίου κώδικα.
            width,height=shot.size
            rows=[y for y in range(min(height//3,160))
                  if sum(shot.getpixel((x,y))==(238,238,238) for x in range(width))>width*.8]
            lines=[y for y in range(min(height//3,160))
                   if sum(shot.getpixel((x,y))==(136,136,136) for x in range(width))>width*.8]
            shot.save(folder/f'{role}-step-{step}.png')
            if not finish:assert rows and len(lines)>=2, ('header pixels', rows,lines)
            geometry=[]
            for hwnd,text in children:
                bounds=wintypes.RECT();user.GetWindowRect(hwnd,ctypes.byref(bounds))
                cls=ctypes.create_unicode_buffer(128);user.GetClassNameW(hwnd,cls,128)
                control={'text':text,'class':cls.value,
                    'rect':[bounds.left-rect.left,bounds.top-rect.top,bounds.right-rect.left,bounds.bottom-rect.top]}
                if 'StaticText' in cls.value and text:
                    font=user.SendMessageW(hwnd,0x0031,0,0);info=LOGFONTW()
                    assert gdi.GetObjectW(font,ctypes.sizeof(info),ctypes.byref(info))>0, ('font handle',text)
                    control['font_weight']=info.weight
                if text.startswith(('Θα ζητηθεί κωδικός διαχειριστή μία φορά','Αν δεν δοθεί κωδικός διαχειριστή,')):
                    parent=wintypes.RECT();user.GetWindowRect(user.GetParent(hwnd),ctypes.byref(parent))
                    control['parent_rect']=[parent.left-rect.left,parent.top-rect.top,parent.right-rect.left,parent.bottom-rect.top]
                    dc=user.GetDC(hwnd);font=user.SendMessageW(hwnd,0x0031,0,0)
                    previous=gdi.SelectObject(dc,font)
                    try:
                        measured=wintypes.RECT(0,0,10000,0)
                        assert user.DrawTextW(dc,'Ag',2,ctypes.byref(measured),0x400|0x20|0x800)>0
                        control['first_line_height']=measured.bottom+1
                    finally:
                        if previous:gdi.SelectObject(dc,previous)
                        user.ReleaseDC(hwnd,dc)
                geometry.append(control)
            checks=check_layout(shot,geometry)
            if wrap_notice and step==2:
                notices=[c for c in checks if isinstance(c,dict) and 'notice' in c]
                assert len(notices)==1 and notices[0]['text_height']>notices[0]['first_line_height'], ('wrapped fixture',notices)
            if finish:
                code=next(c for c in geometry if c['text']=='AAAA-BBBB-CCCC')
                hint=next(c for c in geometry if c['text'].startswith('Τον βρίσκετε πάντα'))
                launch=next(c for c in geometry if 'CheckListBox' in c['class'])
                assert code['rect'][3]<hint['rect'][1]<hint['rect'][3]<launch['rect'][1], ('finish overlap',geometry)
                heading=next(c for c in geometry if c['text'].startswith('Η εγκατάσταση του School'))
                assert code['rect'][0]>=heading['rect'][0] and code['rect'][2]<=heading['rect'][2], ('finish body',code,heading)
                box=shot.crop((code['rect'][0]-15,code['rect'][1]-15,code['rect'][2]+15,code['rect'][3]+15))
                assert (201,216,236) in box.getdata(), 'Δεν αποδόθηκε το μπλε περίγραμμα κωδικού'
                assert (243,247,252) in box.getdata(), 'Δεν αποδόθηκε το απαλό φόντο κωδικού'
                checks.append('finish code/hint/launch do not overlap')
            records.append({'step':step,'texts':texts,'header_rows':rows,'border_rows':lines,
                            'controls':geometry,'layout_checks':checks})
            if step<steps:
                if remove and step==1:
                    radio=next(hwnd for hwnd,text in children if text=='Απεγκατάσταση')
                    user.SendMessageW(radio,0x00F5,0,0)
                    assert user.SendMessageW(radio,0x00F0,0,0)==1, 'Δεν επιλέχθηκε η αφαίρεση'
                button=next(hwnd for hwnd,text in children if 'Επόμενο' in text)
                user.PostMessageW(button,0x00F5,0,0)
                time.sleep(1)
        if role=='client' and any('Επιπλέον ενέργειες' in text for _,text in controls()):
            def task(prefix):return next(hwnd for hwnd,text in controls() if text.startswith(prefix))
            private=task('Ορισμός του δικτύου');defender=task('Εξαίρεση του φακέλου')
            assert user.SendMessageW(private,0x00F0,0,0)==1
            assert user.SendMessageW(defender,0x00F0,0,0)==0
            user.SendMessageW(private,0x00F5,0,0);user.SendMessageW(defender,0x00F5,0,0)
            back=task('< Προηγούμενο');user.PostMessageW(back,0x00F5,0,0);time.sleep(.4)
            nxt=task('Επόμενο');user.PostMessageW(nxt,0x00F5,0,0);time.sleep(.4)
            assert user.SendMessageW(task('Ορισμός του δικτύου'),0x00F0,0,0)==0
            assert user.SendMessageW(task('Εξαίρεση του φακέλου'),0x00F0,0,0)==1
            records[-1]['tasks_roundtrip']='PASS: ορατές επιλογές αποθηκεύονται στο native Tasks'
        (folder/'ui-checks.json').write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf-8')
        print(f'PASS: {role} UI {folder.name}: τίτλοι, πλοήγηση, εσοχές, γκρι επεξηγήσεις και αποστάσεις',flush=True)
    finally:
        # Μόνο ο dummy οδηγός, πριν πατηθεί Εγκατάσταση· κανένας Manager δεν εκτελείται.
        try:children=psutil.Process(process.pid).children(recursive=True)
        except psutil.Error:children=[]
        for child in reversed(children):
            try:child.terminate()
            except psutil.Error:pass
        psutil.wait_procs(children,timeout=10)
        if process.poll() is None:process.terminate();process.wait(timeout=10)
