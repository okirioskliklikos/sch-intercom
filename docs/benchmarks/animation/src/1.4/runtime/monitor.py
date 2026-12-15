import os,sys,time,json,subprocess,threading,queue,tempfile,platform,ctypes as c
from ctypes import wintypes as w
from pathlib import Path
from datetime import datetime
import psutil
from gpu import Item,adapters
win=sys.platform=='win32'
quick='--quick' in sys.argv
class Graphics:
    def __init__(self):
        self.counters=[]
        if not win:return
        self.api=c.WinDLL('pdh')
        self.q=w.HANDLE()
        if self.api.PdhOpenQueryW(None,0,c.byref(self.q)):return
        for key in ['Dedicated Usage','Shared Usage']:
            h=w.HANDLE()
            rc=self.api.PdhAddEnglishCounterW(self.q,'\\GPU Process Memory(*)\\'+key,0,c.byref(h))
            self.counters.append(None if rc else h)
    def read(self,pid):
        if not self.counters or self.api.PdhCollectQueryData(self.q):return [None,None]
        def one(h):
            if not h:return None
            size,n=w.DWORD(),w.DWORD()
            def get(buf):
                return self.api.PdhGetFormattedCounterArrayW(h,0x200,c.byref(size),c.byref(n),buf)
            get(None)
            if not size.value:return None
            buf=c.create_string_buffer(size.value)
            if get(buf):return None
            entries=c.cast(buf,c.POINTER(Item))
            matches=[x.val.number for x in entries[:n.value] if x.name and x.name.startswith(f'pid_{pid}_') and x.val.status in (0,1)]
            return sum(matches) if matches else None
        return [one(h) for h in self.counters]

def measure(p,g):
    m=p.memory_info()
    try:uss=p.memory_full_info().uss
    except Exception:uss=None
    try:gpu=g.read(p.pid)
    except Exception:gpu=[None,None]
    return [None if v is None else v/1048576 for v in [m.rss,getattr(m,'private',None),uss,*gpu]]

def fmt(x):return ' | '.join(f'{v:8.2f}' if v is not None else '     N/A' for v in x)
def log(line):
    with report.open('a',encoding='utf8') as fp:fp.write(line+'\n')
    if sys.stdout:print(line,flush=True)
rows={}
issues=[]
def delta(label,a,b):
    if a not in rows or b not in rows:return
    vals=[x-y if x!=None and y!=None else None for x,y in zip(rows[a],rows[b])]
    log(f'{label:39} '+fmt(vals))
    return vals

def probe(mode,g):
    exe=str(Path(sys.executable).with_name('python.exe')) if win else sys.executable
    cmd=[exe,'-B','start.py','--worker',mode]+sys.argv[1:]
    log('\n'+mode+'  '+('PyAV + FFmpeg' if mode=='B' else 'Control, no PyAV or FFmpeg'))
    log('Checkpoint                             |  WS MiB |  Private |   USS    | GPU ded. | GPU shared')
    child=subprocess.Popen(cmd,stdout=subprocess.PIPE,stdin=subprocess.PIPE,stderr=subprocess.STDOUT,creationflags=0x08000000 if win else 0)
    p=psutil.Process(child.pid)
    messages=queue.Queue()
    def reader():
        for line in child.stdout:messages.put(line.decode('utf8','replace').strip())
        messages.put(None)
    threading.Thread(target=reader,daemon=True).start()
    active=None
    try:
        while True:
            try:line=messages.get(timeout=.5 if active else 90)
            except queue.Empty:
                if not active:raise RuntimeError('No checkpoint for 90 s')
                if child.poll() is None:samples.append(measure(p,g))
                continue
            if line is None:break
            if not line.startswith('MB14 '):
                log(line)
                continue
            obj=json.loads(line[5:])
            if 'point' in obj:
                key=mode+'.'+obj['point']
                values=measure(p,g)
                rows[key]=values
                log(f'{key:39} '+fmt(values))
                child.stdin.write(b'1\n')
                child.stdin.flush()
            elif 'begin' in obj:
                active=mode+'.'+obj['begin']
                samples=[measure(p,g)]
            elif 'end' in obj:
                samples.append(measure(p,g))
                for label,fn in [('mean',lambda a:sum(a)/len(a)),('max',max)]:
                    result=[]
                    for col in zip(*samples):
                        good=[v for v in col if v is not None]
                        result.append(fn(good) if good else None)
                    key=active+'_'+label
                    rows[key]=result
                    log(f'{key:39} '+fmt(result))
                active=None
            else:
                msg=obj['note']
                if 'Linux timing simulation' in msg or msg.startswith(('WARN','SKIP')):issues.append(msg)
                log(msg)
        rc=child.wait(timeout=10)
        log(f'{mode} worker exit {rc}')
        return rc
    finally:
        if child.poll() is None:child.terminate();child.wait()

def main():
    global report
    for folder in (Path('..'),Path.home(),Path(tempfile.gettempdir())):
        try:
            report=(folder/datetime.now().strftime('Benchmark-Memory-%Y%m%d-%H%M%S.txt')).resolve()
            report.write_text('School Intercom • Memory Benchmark 1.4\n',encoding='utf-8-sig')
            break
        except OSError:continue
    else:raise OSError('Cannot save report')
    log(platform.platform()+' / '+platform.processor()+' / '+str(os.cpu_count())+' logical')
    log('GPU '+adapters())
    log('MiB per worker, monitor excluded. WS, private commit, USS, GPU dedicated/shared. N/A unavailable. Playback samples ~0.5 s.')
    log('Standalone surrogate, not production Client. No forced working set trim.')
    g=Graphics()
    for mode in 'AB':
        rc=probe(mode,g)
        if rc:
            issues.append('STOP '+mode+' '+str(rc))
            break
    log('\nDIFFERENCES in MiB (signed, columns as above)')
    for mode in 'AB':
        def diff(label,a,b):
            return delta(mode+' '+label,mode+'.'+a,mode+'.'+b)
        diff('NumPy','numpy','python')
        diff('Qt imports','qt_widgets','numpy')
        diff('QApplication','qt_app','qt_widgets')
        diff('plain window','plain_window','qt_app')
        diff('FFmpeg DLLs after verification','ffmpeg_dlls','cache_verified')
        diff('PyAV import after DLLs','after_av','ffmpeg_dlls')
        diff('AV complete vs before','after_av','before_av')
        diff('GL context probe','gl_probe','scene_import')
        diff('empty GL','gl_empty','gl_probe')
        diff('spectrum widget + shader','common_widgets','gl_empty_released')
        diff('music data','common_music','common_widgets')
        diff('video queue + shader','bear_queue_shader','bear_widgets')
        for label in ('common','bear','both1','both2'):
            late=label+('_plus1' if quick else '_plus5' if label=='bear' else '_plus30')
            diff(label+' active minus settled',label+'_active',late)
    late='_plus1' if quick else '_plus30'
    for stage in ['before_av','after_av','common_mean','common'+late,'window_closed']:
        if stage!='window_closed':delta('B-A '+stage,'B.'+stage,'A.'+stage)
    delta('B residual after video vs spectrum','B.both2'+late,'B.common'+late)
    delta('B settled cycle 2 minus cycle 1','B.both2'+late,'B.both1'+late)
    delta('B closed window vs pre-GL','B.window_closed','B.scene_import')
    status='Ολοκληρώθηκαν οι μετρήσεις' if not issues else 'Μερικά αποτελέσματα • Έλεγξε την αναφορά'
    log('RESULT '+str(issues or ['PASS A','PASS B']))
    if win and '--autoexit' not in sys.argv:
        c.windll.user32.MessageBoxW(None,status+'\n\n'+str(report),'Memory Benchmark 1.4',0x40)
