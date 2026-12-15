import os,sys,time,threading,platform,math,json
from collections import deque
from pathlib import Path
from statistics import mean
from datetime import datetime
import numpy as np
av=sys.modules.get("av")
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
FPS=331/12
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
            offset=0.
            while not self.stop.is_set():
                origin=None
                prior=-1.
                with av.open('bear_v7.webm') as file:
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
                            if origin is None:origin=frame.pts
                            pts=float((frame.pts-origin)*frame.time_base)
                            if pts<=prior:raise ValueError("Non-monotonic timestamps")
                            prior=pts
                            end=pts+float(frame.duration*frame.time_base or 1/FPS)
                            if self.raw:img=frame
                            else:
                                a=frame.reformat(format='rgba',src_colorspace=1,src_color_range=2,dst_color_range=2).to_ndarray()
                                img=QImage(a.data,960,528,a.strides[0],QImage.Format_RGBA8888).copy()
                                del a
                            self.frames.append((self.count,img,offset+pts))
                            self.count+=1
                            del img
                    if origin is None:raise ValueError('No frames')
                    offset+=end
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
        if av is not None and isinstance(self.frame,av.VideoFrame):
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

