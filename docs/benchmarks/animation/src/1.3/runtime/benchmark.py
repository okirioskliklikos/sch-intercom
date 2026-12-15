import os,sys,time,threading,platform,math,json
from collections import deque
from pathlib import Path
from statistics import mean
from datetime import datetime
import psutil,av,numpy as np
from PySide6 import __version__ as qt_version
from PySide6.QtCore import Qt,QTimer,QRectF
from PySide6.QtGui import QImage,QPainter,QColor,QPixmap
from PySide6.QtWidgets import QApplication,QWidget,QLabel,QHBoxLayout,QVBoxLayout,QProgressBar,QPushButton
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from client.qt_spectrum_gl import gl_info,SpectrumGL
from client import popup as pp
from planes import Planes,reference709
from music import Music
from gpu import GPU,adapters

clock=time.perf_counter
FPS=28.8
names=['Αδράνεια','VP9 + Alpha μόνο','A • Αρκουδάκι','B • Αρκουδάκι','Φάσμα + μουσική','A • Μαζί','B • Μαζί']
quick='--quick' in sys.argv
durations=[2,3,12,12,3,5,5] if quick else [15,30,60,60,60,60,60]
class Decode(threading.Thread):
    def __init__(self,raw=False):
        self.raw=raw
        super().__init__(daemon=True)
        self.frames=deque()
        self.slots=threading.Semaphore(4) # 4 σε αναμονή και 1 στην οθόνη
        self.stop=threading.Event()
        self.error=''
        self.count=0
        self.alpha=False
    def run(self):
        try:
            while not self.stop.is_set():
                with av.open('bear.webm') as file:
                    dec=av.CodecContext.create('libvpx-vp9','r')
                    dec.thread_count=2
                    for packet in file.demux(video=0):
                        for frame in dec.decode(packet):
                            while not self.slots.acquire(timeout=.04):
                                if self.stop.is_set():return
                            if self.stop.is_set():return
                            if not self.count:
                                if frame.format.name!='yuva420p':raise ValueError(frame.format.name)
                                alpha=np.frombuffer(frame.planes[3],np.uint8).reshape(528,-1)[:,:960]
                                self.alpha=bool(alpha.min()==0 and alpha.max()==255)
                                del alpha
                                if not self.alpha:raise ValueError('Alpha missing')
                            if self.raw:img=frame
                            else:
                                a=frame.to_ndarray(format='rgba')
                                img=QImage(a.data,960,528,a.strides[0],QImage.Format_RGBA8888).copy()
                                del a
                            self.frames.append((self.count,img))
                            self.count+=1
                            del img
                    if not self.count:raise ValueError('No frames')
        except Exception as e:self.error=repr(e)
    def close(self):
        self.stop.set()
        self.join(2)
        if self.is_alive():self.error='Decoder timeout'

class Visual(SpectrumGL):
    def paintGL(self):
        super().paintGL()
        if self.ok and hasattr(self,'times'):self.times.append(clock())

def gaps(ts):
    if len(ts)<2:return 'N/A'
    delta=np.diff(ts)*1000
    return f'max gap {max(delta):.1f} ms, p99 {np.percentile(delta,99):.1f} ms, gaps >100ms {sum(delta>100)}'

class Movie(QOpenGLWidget):
    frame=None
    index=last=-1
    painted=0
    renderer=None
    error=''
    def paintGL(self):
        if isinstance(self.frame,av.VideoFrame):
            try:
                if self.renderer is None:self.renderer=Planes(self)
                self.renderer.draw(self,self.frame)
                if self.index!=self.last:
                    self.painted+=1
                    self.times.append(clock())
                    self.last=self.index
            except Exception as e:self.error=repr(e)
            return
        p=QPainter(self)
        p.fillRect(self.rect(),QColor('#e4efff'))
        if self.frame is not None:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            w=min(self.width(),self.height()*960/528)
            h=w*528/960
            p.drawImage(QRectF((self.width()-w)/2,(self.height()-h)/2,w,h),self.frame)
            if self.last!=self.index:
                self.painted+=1
                self.times.append(clock())
                self.last=self.index
        p.end()

def stats(values,unit):
    if not values:return 'N/A'
    return f'{mean(values):.2f} / {max(values):.2f} {unit}'

class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('School Intercom   •   Animation Benchmark')
        self.setFixedSize(1120,630)
        self.setStyleSheet('QWidget{background:#f4f7fc;color:#163456;font:15px "Segoe UI"} QPushButton{background:#2062c8;color:white;border-radius:6px;padding:10px} QProgressBar{border:0;background:#dce7f8} QProgressBar::chunk{background:#2469d6}')
        main=QVBoxLayout(self)
        main.setContentsMargins(26,22,26,22)
        self.title=QLabel('Έλεγχος γραφικών…')
        self.title.setStyleSheet('font-size:23px;font-weight:bold')
        main.addWidget(self.title)
        self.detail=QLabel('Η μουσική ξεκινά στο τρίτο στάδιο • Esc για έξοδο')
        main.addWidget(self.detail)
        self.row=QHBoxLayout()
        main.addLayout(self.row,1)
        self.progress=QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0,1000)
        self.progress.setFixedHeight(7)
        main.addWidget(self.progress)
        self.log=QLabel()
        self.log.setWordWrap(True)
        self.log.setFixedHeight(165)
        self.log.hide()
        self.summary=[]
        self.log.setTextInteractionFlags(Qt.TextSelectableByMouse)
        main.addWidget(self.log)
        self.button=QPushButton('Διακοπή και αποθήκευση')
        self.button.clicked.connect(self.close)
        main.addWidget(self.button)
        self.timer=QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.proc=psutil.Process()
        self.i=-1
        self.results=[]
        self.decoder=None
        self.done=False
        self.lines=[]
        self.finished=0
        self.report='Benchmark-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'.txt'
        QTimer.singleShot(60,self.prepare)
    def prepare(self):
        info=gl_info() or {}
        self.gpu=GPU()
        cpu=platform.processor()
        if sys.platform=='win32':
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'HARDWARE\DESCRIPTION\System\CentralProcessor\0') as k:
                cpu=winreg.QueryValueEx(k,'ProcessorNameString')[0]
        self.lines=['School Intercom • Animation Benchmark 1.3',str(datetime.now()),platform.platform(),f'CPU {cpu} / {os.cpu_count()} logical',f'GPU / driver: {adapters()}',f'OpenGL {info}',f'PyAV {av.__version__}, Qt {qt_version}, FFmpeg {av.library_versions}',f'Window {self.width()}x{self.height()} DPR {self.devicePixelRatioF()}','bear.webm 960x528 28.8 fps / CPU libvpx-vp9 / 5 frames / A: RGBA polling 5ms / B: YUVA shader deadline timer','SpectrumGL + FFT / original music 48 kHz mono / waveOut / FFT 16 kHz','CPU (% total), RSS and GPU (busiest process engine): mean / max, sampled every second','PASS: >=98% video frames painted, >=28.5 spectrum fps, valid audio clock, FFT motion and framebuffer changes, no decoder/GL error. FPS counts paintGL, not physical display.','Quick run' if quick else 'Full run']
        software=any(v in str(info).lower() for v in ['llvmpipe','softpipe','swiftshader','gdi generic','basic render','software rasterizer'])
        if not info or (software and '--software-test' not in sys.argv):
            self.fallback('OpenGL unavailable or software renderer')
            return
        self.movie=Movie()
        self.spec=Visual(1,self)
        self.row.addWidget(self.movie,2)
        self.row.addWidget(self.spec,1)
        self.movie.show()
        self.spec.show()
        self.spec.scale=1.2
        self.wave=pp.Spectrum()
        self.music=Music()
        QTimer.singleShot(700,self.check)
    def fallback(self,reason):
        d=Decode()
        d.start()
        deadline=clock()+4
        while not d.frames and not d.error and clock()<deadline:time.sleep(.02)
        d.close()
        if d.frames:
            pic=QLabel()
            pic.setAlignment(Qt.AlignCenter)
            pic.setPixmap(QPixmap.fromImage(d.frames[0][1]).scaledToWidth(600,Qt.SmoothTransformation))
            self.row.addWidget(pic)
        self.lines+=['FAIL '+reason,'First frame: '+('PASS' if d.frames else 'FAIL '+d.error)]
        self.finish('Μόνο στατική εικόνα • Δεν ολοκληρώθηκαν οι δοκιμές OpenGL')
    def check(self):
        if not self.movie.isValid() or not self.spec.ok:
            self.movie.hide()
            self.spec.hide()
            self.fallback('OpenGL init: '+self.spec.error)
            return
        # Compare actual rendered pixels before starting the timer.
        images=[]
        for i in range(16):
            self.spec.set_shape(pp.ribbon(self.wave.update(self.music.chunk(i/30))),[])
            if i in (0,7,15):
                q=self.spec.grabFramebuffer()
                if not q.isNull():images.append(np.frombuffer(q.bits(),np.uint8).copy())
        self.visual_ok=len(images)==3 and all(not np.array_equal(a,b) for a,b in zip(images,images[1:]))
        self.lines.append('Spectrum framebuffer motion: '+('PASS' if self.visual_ok else 'FAIL'))
        self.can_b=False
        self.movie.times=[]
        try:
            def capture(img):
                self.movie.frame=img
                q=self.movie.grabFramebuffer().convertToFormat(QImage.Format_RGBA8888)
                return np.frombuffer(q.bits(),np.uint8).reshape(q.height(),q.width(),4)[:,:,:3].astype(float)
            with av.open('bear.webm') as file:
                dec=av.CodecContext.create('libvpx-vp9','r')
                frame=next(f for p in file.demux(video=0) for f in dec.decode(p))
                a=frame.to_ndarray(format='rgba')
                old=capture(QImage(a.data,960,528,a.strides[0],QImage.Format_RGBA8888).copy())
                a=reference709(frame)
                reference=capture(QImage(a.data,960,528,a.strides[0],QImage.Format_RGBA8888).copy())
                test=capture(frame)
                diff=np.abs(test-reference)
                mask=np.max(abs(reference-[228,239,255]),axis=2)>20
                fg=diff[mask].mean()
                bg=diff[~mask].mean()
                self.can_b=not self.movie.error and fg<5 and bg<2 and np.mean(mask)>.01
                self.lines.append(f'A foreground vs BT.709 {np.abs(old-reference)[mask].mean():.3f}; B first-frame vs BT.709 mean absolute RGB error /255: foreground {fg:.3f}, background {bg:.3f} {self.movie.error}')
        except Exception as e:self.lines.append('B init: '+repr(e))
        self.lines.append('B color/alpha preflight '+('PASS' if self.can_b else 'FAIL'))
        self.movie.frame=None
        self.movie.times=[]
        self.next()
    def next(self):
        self.i+=1
        if self.i==7:
            self.movie.hide()
            self.spec.hide()
            self.finish(f'ΣΥΝΟΛΟ {sum(self.results)}/7')
            return
        self.baseline=self.i==1
        self.opt=self.i in (1,3,6)
        self.video=self.i in (2,3,5,6)
        self.spectrum=self.i>=4
        if self.i in (3,6) and not self.can_b:
            self.lines.append('SKIP '+names[self.i]+' GPU preflight failed')
            self.summary.append(self.lines[-1])
            self.log.setText('\n'.join(self.summary))
            self.finished+=durations[self.i]
            self.next()
            return
        self.title.setText(f'{self.i+1} / 7     {names[self.i]}')
        self.detail.setText('Μέτρηση χωρίς εικόνα' if self.i<=1 else 'Esc για διακοπή και αποθήκευση')
        self.movie.setVisible(self.video)
        self.spec.setVisible(self.spectrum)
        self.movie.frame=None
        self.movie.update()
        self.spec.set_shape(np.zeros(pp.POINTS),[])
        self.spec.update()
        if self.video or self.baseline:
            self.decoder=Decode(self.opt)
            self.decoder.start()
        self.warm=clock()
        QTimer.singleShot(250,self.begin)
    def begin(self):
        if self.decoder and not self.decoder.frames and not self.decoder.error and clock()-self.warm<5:
            QTimer.singleShot(30,self.begin)
            return
        self.cpu,self.ram,self.load=[],[],[]
        self.movie.painted=0
        self.movie.times=[]
        self.spec.times=[]
        self.motion=[]
        self.prev=None
        if self.spectrum:
            self.wave=pp.Spectrum()
            self.spec.scale=max(.5,min(self.spec.width(),self.spec.height())/260)
            self.music.start()
        self.movie.last=-1
        self.start_spec=self.spec.frames
        self.spec_index=-1
        self.proc.cpu_percent()
        self.gpu.sample()
        self.start=self.sample_time=clock()
        self.callbacks=0
        self.consumed=0
        self.timer.setSingleShot(self.opt)
        self.timer.start(0 if self.opt else (5 if self.video or self.spectrum else 100))
    def tick(self):
        self.callbacks+=1
        now=clock()
        t=now-self.start
        duration=durations[self.i]
        if now-self.sample_time>=.99:
            self.sample_time=now
            self.cpu.append(self.proc.cpu_percent()/(os.cpu_count() or 1))
            self.ram.append(self.proc.memory_info().rss/1048576)
            g=self.gpu.sample()
            if g is not None:self.load.append(g)
            self.detail.setText(f'{int(t)} / {duration} s     CPU {self.cpu[-1]:.1f}%     RAM {self.ram[-1]:.0f} MiB     GPU '+(f'{g:.1f}%' if g is not None else 'N/A'))
            self.progress.setValue(int(1000*(self.finished+t)/sum(durations)))
        if t>=duration:
            self.end_stage(t)
            return
        if self.video or self.baseline:
            d=self.decoder
            target=int(t*FPS)
            for _ in range(4):
                if not d.frames or d.frames[0][0]>target:break
                self.movie.index,self.movie.frame=d.frames.popleft()
                d.slots.release()
                self.consumed+=1
                if self.video:self.movie.update()
        if self.spectrum and int(t*30)>self.spec_index:
            self.spec_index=int(t*30)
            samples=self.music.chunk(t)
            shape=pp.ribbon(self.wave.update(samples))
            if self.prev is not None:self.motion.append(float(np.max(np.abs(shape-self.prev))))
            self.prev=shape
            self.spec.set_shape(shape,[])
            self.spec.update()
        if self.opt:
            deadline=min(duration,(int(t*FPS)+1)/FPS)
            if self.spectrum:deadline=min(deadline,(int(t*30)+1)/30)
            self.timer.start(max(1,math.ceil((self.start+deadline-clock())*1000)))
    def end_stage(self,t):
        self.timer.stop()
        self.finished+=durations[self.i]
        if self.spectrum:self.music.stop()
        ok=bool(self.cpu) and self.movie.isValid() and self.spec.ok
        data=[f'{t:.2f}s', 'CPU '+stats(self.cpu,'%'),'RSS '+stats(self.ram,'MiB'),'GPU '+stats(self.load,'%')]
        data.append(f'ticks/s {self.callbacks/t:.1f}')
        if self.baseline:
            d=self.decoder
            d.close()
            self.decoder=None
            self.movie.frame=None
            data.append(f'Decode only + queue: {self.consumed/t:.2f} fps, alpha {d.alpha} {d.error}')
            ok=ok and not d.error and d.alpha and self.consumed/t>28
        if self.video:
            data.append(f'area {self.movie.width()}x{self.movie.height()}')
            if self.opt and self.movie.error:
                ok=False
                data.append(self.movie.error)
            d=self.decoder
            data.append("Video "+gaps(self.movie.times))
            d.close()
            self.decoder=None
            expected=math.ceil(t*FPS)
            shown=self.movie.painted
            lost=max(0,expected-shown)
            ok=ok and not d.error and d.alpha and shown>=expected*.98
            data.append(f'Video {shown/t:.2f} FPS / decoded {d.count} / painted {shown} / expected {expected} / dropped {lost} / alpha {d.alpha} {d.error}')
        if self.spectrum:
            rate=(self.spec.frames-self.start_spec)/t
            moved=sum(x>.5 for x in self.motion)
            audio_ok=not self.music.error and self.music.last>=t-.75
            data.append('Spectrum '+gaps(self.spec.times))
            data.append(f'FFT changes {moved}/{len(self.motion)} / audio clock {self.music.last:.2f}s {self.music.error}')
            ok=ok and rate>=28.5 and moved>len(self.motion)*.2 and audio_ok and self.visual_ok
            data.append(f'Spectrum {rate:.2f} FPS')
        self.results.append(bool(ok))
        line=('PASS' if ok else 'FAIL')+'   '+names[self.i]+'    '+'   |   '.join(data)
        self.lines.append(line)
        self.summary.append(line.split('    ')[0]+'    CPU '+stats(self.cpu,'%')+'    RAM '+stats(self.ram,'MiB')+('    '+str(lost)+' χαμένα καρέ' if self.video else ''))
        self.log.setText('\n'.join(self.summary))
        self.save()
        self.next()
    def save(self):
        for folder in (Path('..'),Path.home()):
            try:
                path=(folder/self.report).resolve()
                path.write_text('\n'.join(self.lines)+'\n',encoding='utf-8-sig')
                return str(path)
            except OSError:pass
        return 'Αποτυχία εγγραφής αρχείου'
    def finish(self,msg):
        self.log.show()
        self.done=True
        self.title.setText(msg)
        self.lines.append(msg)
        self.detail.setText(self.save())
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.button.setText('Κλείσιμο')
        self.progress.setValue(1000)
        if '--autoexit' in sys.argv:QTimer.singleShot(300,self.close)
    def keyPressEvent(self,event):
        if event.key()==Qt.Key_Escape:self.close()
        else:super().keyPressEvent(event)
    def closeEvent(self,event):
        if hasattr(self,'music'):self.music.stop()
        self.timer.stop()
        if self.decoder:self.decoder.close()
        if not self.done:
            self.lines.append('Διακοπή από τον χρήστη')
            self.save()
        event.accept()

def run():
    app=QApplication([])
    win=Window()
    win.show()
    app.exec()
