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
from gpu import GPU,adapters

clock=time.perf_counter
FPS=28.8
names=['Αδράνεια','Αρκουδάκι','Φάσμα','Αρκουδάκι + Φάσμα']
quick='--quick' in sys.argv
durations=[2,13,3,13] if quick else [15,60,60,60]
class Decode(threading.Thread):
    def __init__(self):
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
                            a=frame.to_ndarray(format='rgba')
                            if not self.count:
                                self.alpha=bool(a[:,:,3].min()==0 and a[:,:,3].max()==255)
                                if not self.alpha:raise ValueError('Alpha missing')
                            img=QImage(a.data,960,528,a.strides[0],QImage.Format_RGBA8888).copy()
                            self.frames.append((self.count,img))
                            self.count+=1
                            del a,img
                    if not self.count:raise ValueError('No frames')
        except Exception as e:self.error=repr(e)
    def close(self):
        self.stop.set()
        self.join(2)
        if self.is_alive():self.error='Decoder timeout'

class Movie(QOpenGLWidget):
    frame=None
    index=last=-1
    painted=0
    def paintGL(self):
        p=QPainter(self)
        p.fillRect(self.rect(),QColor('#e4efff'))
        if self.frame is not None:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            w=min(self.width(),self.height()*960/528)
            h=w*528/960
            p.drawImage(QRectF((self.width()-w)/2,(self.height()-h)/2,w,h),self.frame)
            if self.last!=self.index:
                self.painted+=1
                self.last=self.index
        p.end()

def stats(values,unit):
    if not values:return 'N/A'
    return f'{mean(values):.2f} / {max(values):.2f} {unit}'

class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('School Intercom   •   Animation Benchmark')
        self.resize(1120,630)
        self.setStyleSheet('QWidget{background:#f4f7fc;color:#163456;font:15px "Segoe UI"} QPushButton{background:#2062c8;color:white;border-radius:6px;padding:10px} QProgressBar{border:0;background:#dce7f8} QProgressBar::chunk{background:#2469d6}')
        main=QVBoxLayout(self)
        main.setContentsMargins(26,22,26,22)
        self.title=QLabel('Έλεγχος γραφικών…')
        self.title.setStyleSheet('font-size:23px;font-weight:bold')
        main.addWidget(self.title)
        self.detail=QLabel('Τοπική δοκιμή χωρίς μικρόφωνο ή αναπαραγωγή ήχου')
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
        self.log.setFixedHeight(94)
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
        self.lines=['School Intercom • Animation Benchmark 1.0',str(datetime.now()),platform.platform(),f'CPU {cpu} / {os.cpu_count()} logical',f'GPU / driver: {adapters()}',f'OpenGL {info}',f'PyAV {av.__version__}, Qt {qt_version}, FFmpeg {av.library_versions}',f'Window {self.width()}x{self.height()} DPR {self.devicePixelRatioF()}','bear.webm 960x528 28.8 fps / CPU libvpx-vp9 RGBA / 5 frames / OpenGL','SpectrumGL + FFT / synthetic PCM, no audio output','CPU (% total), RSS and GPU (busiest process engine): mean / max, sampled every second','PASS: >=98% video frames painted, >=28.5 spectrum fps, no decoder/GL error. FPS counts paintGL, not physical display.','Quick run' if quick else 'Full run']
        software=any(v in str(info).lower() for v in ['llvmpipe','softpipe','swiftshader','gdi generic','basic render','software rasterizer'])
        if not info or (software and '--software-test' not in sys.argv):
            self.fallback('OpenGL unavailable or software renderer')
            return
        self.movie=Movie()
        self.spec=SpectrumGL(1,self)
        self.row.addWidget(self.movie,2)
        self.row.addWidget(self.spec,1)
        self.movie.show()
        self.spec.show()
        self.spec.scale=1.2
        self.wave=pp.Spectrum()
        self.tone=np.arange(pp.WINDOW)/pp.RATE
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
        self.next()
    def next(self):
        self.i+=1
        if self.i==4:
            self.finish(f'ΣΥΝΟΛΟ {sum(self.results)}/4')
            return
        self.video=self.i in (1,3)
        self.spectrum=self.i>=2
        self.title.setText(f'{self.i+1} / 4     {names[self.i]}')
        self.movie.frame=None
        self.movie.update()
        self.spec.set_shape(np.zeros(pp.POINTS),[])
        self.spec.update()
        if self.video:
            self.decoder=Decode()
            self.decoder.start()
        self.warm=clock()
        QTimer.singleShot(250,self.begin)
    def begin(self):
        if self.decoder and not self.decoder.frames and not self.decoder.error and clock()-self.warm<5:
            QTimer.singleShot(30,self.begin)
            return
        self.cpu,self.ram,self.load=[],[],[]
        self.movie.painted=0
        self.movie.last=-1
        self.start_spec=self.spec.frames
        self.spec_index=-1
        self.proc.cpu_percent()
        self.gpu.sample()
        self.start=self.sample_time=clock()
        self.timer.start(5 if self.video or self.spectrum else 100)
    def tick(self):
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
        if self.video:
            d=self.decoder
            target=int(t*FPS)
            for _ in range(4):
                if not d.frames or d.frames[0][0]>target:break
                self.movie.index,self.movie.frame=d.frames.popleft()
                d.slots.release()
                self.movie.update()
        if self.spectrum and int(t*30)>self.spec_index:
            self.spec_index=int(t*30)
            x=self.tone+t
            samples=(.15*np.sin(2*np.pi*(105*x+20*x*x))+.18*np.sin(2*np.pi*220*x)*math.cos(t*6)+.12*np.sin(2*np.pi*1600*x)*math.sin(t*4)).astype(np.float32)
            self.spec.set_shape(pp.ribbon(self.wave.update(samples)),[])
            self.spec.update()
    def end_stage(self,t):
        self.timer.stop()
        self.finished+=durations[self.i]
        ok=bool(self.cpu) and self.movie.isValid() and self.spec.ok
        data=[f'{t:.2f}s', 'CPU '+stats(self.cpu,'%'),'RSS '+stats(self.ram,'MiB'),'GPU '+stats(self.load,'%')]
        if self.video:
            d=self.decoder
            d.close()
            self.decoder=None
            expected=math.ceil(t*FPS)
            shown=self.movie.painted
            lost=max(0,expected-shown)
            ok=ok and not d.error and d.alpha and shown>=expected*.98
            data.append(f'Video {shown/t:.2f} FPS / decoded {d.count} / painted {shown} / expected {expected} / dropped {lost} / alpha {d.alpha} {d.error}')
        if self.spectrum:
            rate=(self.spec.frames-self.start_spec)/t
            ok=ok and rate>=28.5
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
        self.done=True
        self.title.setText(msg)
        self.lines.append(msg)
        self.detail.setText(self.save())
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.button.setText('Κλείσιμο')
        self.progress.setValue(1000)
        if '--autoexit' in sys.argv:QTimer.singleShot(300,self.close)
    def closeEvent(self,event):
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
