import time
import numpy as np
from PySide6.QtCore import QPointF,QRectF,Qt
from PySide6.QtGui import QImage,QPainter,QColor,QPolygonF,QPainterPath,QPen
from PySide6.QtWidgets import QWidget
from PySide6.QtOpenGL import QOpenGLWindow
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from client.qt_spectrum_gl import SpectrumGL
from client import popup as pp
from shared.ui import theme
from planes import Planes
_GLOW = (176, 117, 242)
_EDGE = (139, 72, 221)
_IDLE_FILL = (157, 101, 224)
_IDLE_EDGE = (115, 61, 195)
_RING = (91, 43, 173)
_BANDS = ((0, .30), (.08, .35), (.17, .40), (.25, .45), (.33, .50), (.42, .55), (.50, .60))


def _rgb(color: str) -> tuple[int, int, int]:
    value = QColor(color)
    return value.red(), value.green(), value.blue()


def _pen(rgb, alpha: int, width: float) -> QPen:
    result = QPen(QColor(*rgb, alpha), width)
    result.setCapStyle(Qt.PenCapStyle.RoundCap)
    result.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return result
class Stats:
    def reset(self):
        self.paints=0
        self.video=[]
        self.indices=[]
        self.last=-1
        self.frames=0
    def counted(self):
        self.paints+=1
        if self.part!='fft' and self.frame is not None and self.index!=self.last:
            self.video.append(time.perf_counter())
            self.indices.append(self.index)
            self.last=self.index
    def shape(self,x):
        self._ribbon=x

class Raster(QWidget,Stats):
    part='both'
    index=-1
    frame=None
    blank=True
    ascale=360/260
    min_pen=.7
    _bumps=[]
    _layer=None
    def apx(self,v):return round(v*self.ascale)
    def _w(self,v):return max(self.min_pen,v*self.ascale)
    def paintEvent(self,event):
        p=QPainter(self)
        p.fillRect(self.rect(),Qt.white)
        if not self.blank:
            p.fillRect(0,0,640,360,QColor('#ff0000'))
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.setRenderHint(QPainter.Antialiasing)
            if self.frame is not None:
                h=640*528/960
                p.drawImage(QRectF(0,(360-h)/2,640,h),self.frame)
            if self.show_fft:self._paint_spectrum(p,QPointF(820,180))
            self.frames+=1
        p.end()
        self.counted()
    def _contour(self, center: QPointF, span: np.ndarray) -> list[QPointF]:
        radius = (pp.RADIUS + span) * self.ascale
        xs = center.x() + radius * pp.COS
        ys = center.y() + radius * pp.SIN
        return [QPointF(x, y) for x, y in zip(xs.tolist(), ys.tolist())]

    def _outline(self, center: QPointF, span: np.ndarray) -> QPainterPath:
        path = QPainterPath()
        previous = False
        for point, active in zip(self._contour(center, span), (np.abs(span) > .22).tolist()):
            if active:
                if previous:
                    path.lineTo(point)
                else:
                    path.moveTo(point)
            previous = active
        return path

    @staticmethod
    def _band(painter: QPainter, outer: list[QPointF], inner: list[QPointF], rgb,
              alpha: int) -> None:
        path = QPainterPath()
        path.addPolygon(QPolygonF(outer + inner[::-1]))
        path.closeSubpath()
        painter.fillPath(path, QColor(*rgb, alpha))

    def _paint_spectrum(self, painter: QPainter, center: QPointF) -> None:
        main = _rgb(theme.SPECTRUM)
        circle = self._contour(center, np.zeros(pp.POINTS)) if self._bumps else []
        for span in self._bumps:
            self._band(painter, self._contour(center, span), circle, _IDLE_FILL, 90)
            painter.strokePath(self._outline(center, span), _pen(_IDLE_EDGE, 90, self._w(.9)))
        span = self._ribbon
        if span.max() > .22:
            side = self.apx(pp.SIDE)
            ratio = self.devicePixelRatioF()
            pixels = round(side * ratio)
            if self._layer is None or self._layer.width() != pixels:
                # Στην ανάλυση της οθόνης (π.χ. 125%), ώστε η κορδέλα να μη θολώνει.
                self._layer = QImage(pixels, pixels, QImage.Format.Format_ARGB32_Premultiplied)
                self._layer.setDevicePixelRatio(ratio)
            self._layer.fill(Qt.GlobalColor.transparent)
            local = QPointF(side / 2, side / 2)
            layer = QPainter(self._layer)
            layer.setRenderHint(QPainter.RenderHint.Antialiasing)
            outer = self._contour(local, span)
            opacity = 0.0
            for position, target in _BANDS:
                alpha = round(255 * (target - opacity) / (1 - opacity))
                self._band(layer, outer, self._contour(local, span * position), main, alpha)
                opacity += (1 - opacity) * alpha / 255
            edge = self._outline(local, span)
            layer.strokePath(edge, _pen(_GLOW, 55, self._w(3.8)))
            layer.strokePath(edge, _pen(_EDGE, 100, self._w(1.9)))
            layer.strokePath(edge, _pen(main, 255, self._w(.8)))
            layer.end()
            corner = QPointF(center.x() - side / 2, center.y() - side / 2)
            painter.save()
            painter.translate(center)
            painter.rotate(90)
            painter.setOpacity(.5)
            painter.drawImage(QPointF(-side / 2, -side / 2), self._layer)
            painter.restore()
            painter.drawImage(corner, self._layer)
        painter.setPen(_pen(_RING, 225, self._w(pp.RING_WIDTH)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        radius = pp.RADIUS * self.ascale
        painter.drawEllipse(center, radius, radius)

class GL(Stats):
    index=-1
    frame=None
    blank=True
    renderer=None
    movie_width=640
    view_width=360
    def setup(self,part):
        self.part=part
        self.scale=360/260
        self.ok=False
        self.error=''
        self.reset()
        self.shape(np.zeros(pp.POINTS))
    def shape(self,x):SpectrumGL.set_shape(self,x,[])
    def _fail(self,why):
        self.error=why
        self.ok=False
    def init_gl(self):
        f=self.context().functions()
        self.info=[str(f.glGetString(k)) for k in (0x1F00,0x1F01,0x1F02)]
    def shaders(self):
        self.renderer=Planes(self)
        SpectrumGL.initializeGL(self)
        if not self.ok:raise RuntimeError(self.error)
    def draw(self):
        if not self.ok:
            f=self.context().functions()
            f.glClearColor(1.,1.,1.,1.)
            f.glClear(0x4000)
            return
        try:
            f=self.context().functions()
            d=self.devicePixelRatioF()
            w,h=round(self.width()*d),round(self.height()*d)
            cut=round(640*d)
            f.glDisable(0x0c11)
            f.glDisable(0x0be2)
            f.glDisable(0x0b71)
            if self.blank or self.frame is None:
                f.glClearColor(1.,1.,1.,1.)
                f.glClear(0x4000)
            if not self.blank:
                if self.part!='fft' and self.frame is not None:
                    f.glViewport(0,0,cut,h)
                    self.renderer.draw(self,self.frame)
                if self.part!='movie' and self.show_fft:
                    x=0 if self.part=='fft' else cut
                    f.glViewport(x,0,w-x,h)
                    SpectrumGL.paintGL(self)
            f.glViewport(0,0,w,h)
            if getattr(self,'capture',False):
                import ctypes as c
                a=np.empty((h,w,4),np.uint8)
                fn=c.CFUNCTYPE(None,*([c.c_int]*6+[c.c_void_p]))(int(self.context().getProcAddress(b'glReadPixels')))
                fn(0,0,w,h,0x1908,0x1401,a.ctypes.data)
                self.sample=a[::-1][::4,::4,:3].copy()
                self.capture=False
            self.counted()
        except Exception as e:self._fail(repr(e))
class Widget(QOpenGLWidget,GL):
    def initializeGL(self):self.init_gl()
    def paintGL(self):self.draw()
class Native(QOpenGLWindow,GL):
    def initializeGL(self):self.init_gl()
    def paintGL(self):self.draw()
