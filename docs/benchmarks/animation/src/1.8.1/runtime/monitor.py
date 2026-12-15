import os,sys,time,json,subprocess,threading,queue,tempfile,platform,ctypes as c
from ctypes import wintypes as w
from pathlib import Path
from datetime import datetime
import psutil,statistics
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
        for key in ['Dedicated Usage','Shared Usage','Utilization Percentage']:
            h=w.HANDLE()
            path='\\GPU Process Memory(*)\\'+key
            if key=='Utilization Percentage':path=path.replace('Process Memory','Engine')
            rc=self.api.PdhAddEnglishCounterW(self.q,path,0,c.byref(h))
            self.counters.append(None if rc else h)
    def read(self,pid):
        if not self.counters or self.api.PdhCollectQueryData(self.q):return [None]*3
        def one(h,i):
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
            return (max(matches) if i==2 else sum(matches)) if matches else None
        return [one(h,i) for i,h in enumerate(self.counters)]

def measure(p,g):
    m=p.memory_info()
    try:uss=p.memory_full_info().uss
    except Exception:uss=None
    try:gpu=g.read(p.pid)
    except Exception:gpu=[None]*3
    return [None if v is None else v/1048576 for v in [m.rss,getattr(m,'private',None),uss,*gpu[:2]]]+[None,gpu[2],psutil.virtual_memory().available/1048576]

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
    log('\n'+mode+'  '+labels[mode])
    log('Checkpoint                             |  WS MiB |  Private |   USS    | GPU ded. | GPU shared | CPU %    | GPU %    | Available MiB')
    child=subprocess.Popen(cmd,stdout=subprocess.PIPE,stdin=subprocess.PIPE,stderr=subprocess.STDOUT,creationflags=0x08000000 if win else 0)
    p=psutil.Process(child.pid)
    messages=queue.Queue()
    def reader():
        for line in child.stdout:messages.put(line.decode('utf8','replace').strip())
        messages.put(None)
    threading.Thread(target=reader,daemon=True).start()
    active=None
    def cpu():
        times=p.cpu_times()
        return times.user+times.system
    def sample():
        nonlocal recent,previous
        now=time.monotonic()
        if now-recent<.18:return
        used=cpu()
        row=measure(p,g)
        row[5]=100*(used-previous)/(now-recent)/(os.cpu_count() or 1)
        samples.append(row)
        previous=used
        recent=now
    try:
        while True:
            try:line=messages.get(timeout=.5 if active else 90)
            except queue.Empty:
                if not active:raise RuntimeError('No checkpoint for 90 s')
                if time.monotonic()-started>60:raise RuntimeError('Playback timeout')
                if child.poll() is None:sample()
                continue
            if line is None:break
            if not line.startswith('MB16 '):
                log(line)
                continue
            obj=json.loads(line[5:])
            if 'point' in obj:
                key=mode+'.'+obj['point']
                sets=[]
                for _ in range(5):
                    sets.append(measure(p,g))
                    if not quick:time.sleep(.09)
                values=[statistics.median(v) if (v:=[x for x in col if x is not None]) else None for col in zip(*sets)]
                rows[key]=values
                log(f'{key:39} '+fmt(values))
                child.stdin.write(b'1\n')
                child.stdin.flush()
            elif 'begin' in obj:
                active=mode+'.'+obj['begin']
                samples=[]
                measure(p,g)
                initial=previous=cpu()
                started=recent=time.monotonic()
            elif 'end' in obj:
                sample()
                total=100*(cpu()-initial)/(time.monotonic()-started)/(os.cpu_count() or 1)
                for label,fn in [('mean',lambda a:sum(a)/len(a)),('max',max)]:
                    result=[]
                    for col in zip(*samples):
                        good=[v for v in col if v is not None]
                        result.append(fn(good) if good else None)
                    if label=='mean' and result:result[5]=total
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

labels={'D':'QPainter','F':'QOpenGLWindow'}
def main():
    global report
    for folder in (Path('..'),Path.home(),Path(tempfile.gettempdir())):
        try:
            report=(folder/datetime.now().strftime('Benchmark-GPU-RAM-%Y%m%d-%H%M%S.txt')).resolve()
            report.write_text('School Intercom • GPU Memory Benchmark 1.8.1\n',encoding='utf-8-sig')
            break
        except OSError:continue
    else:raise OSError('Cannot save report')
    log(platform.platform()+' / '+platform.processor()+' / '+str(os.cpu_count())+' logical')
    log('GPU '+adapters())
    log('MiB per worker, monitor excluded. WS, private commit, USS, GPU dedicated/shared. N/A unavailable. Playback samples ~0.5 s.')
    log('Standalone surrogate, not production Client. No forced working set trim.')
    g=Graphics()
    if win:
        power=(c.c_ubyte*12)()
        if c.windll.kernel32.GetSystemPowerStatus(c.byref(power)):log('AC connected: '+str({0:'no',1:'yes'}.get(power[0],'unknown')))
    log('GPU % = busiest worker engine, CPU % = worker / logical CPUs. VP9 PTS clock + 30Hz audio-driven spectrum. waveOut timestamps do not measure speaker latency.')
    log(f'Total system RAM {psutil.virtual_memory().total/1048576:.1f} MiB. Available is system-wide and noisy. Never add WS, USS and GPU allocations.')
    log('Points: median of five samples. Playback rows: mean / maximum. Delta: positive Available = more free memory.')
    log('Context includes Qt window and swap buffers. Shaders include vertex buffers. GPU allocations may be deferred until drawing.')
    log('Three cycles per process, 13 s video + 15 s combined. Decoder libvpx-vp9. Four queued frames plus display.')
    passed=[]
    for mode in labels:
        n=len(issues)
        log(f'Available before process {psutil.virtual_memory().available/1048576:.1f} MiB')
        try:rc=probe(mode,g)
        except Exception as exc:
            log('FAIL '+repr(exc))
            rc=-1
        if rc==20:
            issues.append('STOP '+mode)
            break
        if not quick:time.sleep(2)
        log(f'Available after process {psutil.virtual_memory().available/1048576:.1f} MiB')
        if rc or mode+'.3.closed_30s' not in rows:issues.append('Incomplete '+mode)
        if len(issues)==n:passed.append(mode)
        log(('PASS ' if mode in passed else 'FAIL/SKIP ')+mode)
    log('\nCHANGE BY STAGE (MiB, percentage points)   WS | Private | USS | GPU ded. | GPU shared | CPU % | GPU % | Available')
    for m in labels:
        for i in range(1,4):
            k=f'{m}.{i}.'
            steps=['shell']+(['gl_probe'] if m=='F' and i==1 else [])+(['context','shaders','textures'] if m=='F' else ['canvas'])+['ready','queue_ready','first_frame','video_mean','both_mean','decoder_closed']+(['gl_freed'] if m=='F' else [])+['surface_closed','closed_1s','closed_5s']
            if m=='F':delta(k+'total context vs shell',k+'context',k+'shell')
            for a,b in zip(steps,steps[1:]):
                delta(k+b+' minus '+a,k+b,k+a)
            delta(k+'closed vs imports',k+'closed_5s',m+'.imports')
            if i==3:delta(k+'30s vs 5s',k+'closed_30s',k+'closed_5s')
            if i>1:delta(k+'closed vs first close',k+'closed_5s',m+'.1.closed_5s')
    log('\nF minus D per cycle. Available is NOT a process metric.')
    for i in range(1,4):
        for name in ['ready','video_mean','both_mean','closed_5s']:
            a=f'{i}.{name}'
            delta('F-D '+a,'F.'+a,'D.'+a)
    status=f'ΣΥΝΟΛΟ {len(passed)}/2'
    log(status+' '+str(passed)+' / notes '+str(issues))
    if win and '--autoexit' not in sys.argv:
        c.windll.user32.MessageBoxW(None,status+'\n\n'+str(report),'GPU Memory Benchmark 1.8.1',0x40)
