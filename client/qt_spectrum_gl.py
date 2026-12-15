"""«Φάσμα» σε GPU (Ζωντανή ανακοίνωση Α3, απόφαση χρήστη 1/12/2026).

Η κορδέλα του demo 33 ζωγραφίζεται από fragment shader σε :class:`SpectrumGL`
(QOpenGLWidget): ο επεξεργαστής υπολογίζει μόνο το FFT και 241 τιμές (πόσο βγαίνει η κορδέλα
σε κάθε γωνία)· γέμισμα, περιγράμματα, το περιστραμμένο αντίγραφο και ο κύκλος γίνονται στην
κάρτα γραφικών. Η εσωτερική ροή υπολογίζεται μόνο στον shader της ανακοίνωσης.

Χωρίς OpenGL (:func:`gl_info` → None) ή αν αποτύχει ο shader, ο Client περνά **κατευθείαν**
στο «Απλό».
"""
from __future__ import annotations

import math
import time

import numpy as np
from PySide6.QtCore import Signal
from PySide6.QtGui import QColor, QOffscreenSurface, QOpenGLContext, QSurfaceFormat
from PySide6.QtOpenGL import QOpenGLBuffer, QOpenGLShader, QOpenGLShaderProgram
from PySide6.QtOpenGLWidgets import QOpenGLWidget

from client import popup as pp
from client import spectrum_particles as rain
from shared.ui import theme

GL_VENDOR, GL_RENDERER, GL_VERSION = 0x1F00, 0x1F01, 0x1F02
GL_POINTS = 0x0000
GL_PROGRAM_POINT_SIZE = 0x8642
GL_BLEND = 0x0BE2
GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA = 0x0302, 0x0303
GL_FLOAT = 0x1406
GL_TRIANGLE_STRIP = 0x0005
GL_COLOR_BUFFER_BIT = 0x4000

_info: dict | None | bool = False      # False = δεν ελέγχθηκε ακόμη


def gl_info() -> dict | None:
    """{vendor, renderer, version} αν υπάρχει OpenGL ≥ 2.0 (ή OpenGL ES 2), αλλιώς None."""
    global _info
    if _info is not False:
        return _info
    result = None
    try:
        context = QOpenGLContext()
        if context.create():
            surface = QOffscreenSurface()
            surface.setFormat(context.format())
            surface.create()
            if surface.isValid() and context.makeCurrent(surface):
                functions = context.functions()
                major = context.format().majorVersion()
                result = {"vendor": str(functions.glGetString(GL_VENDOR) or ""),
                          "renderer": str(functions.glGetString(GL_RENDERER) or ""),
                          "version": str(functions.glGetString(GL_VERSION) or ""),
                          "es": bool(context.isOpenGLES())}
                context.doneCurrent()
                if major < 2:
                    result = None
            surface.destroy()
    except Exception:  # noqa: BLE001 — οποιοδήποτε πρόβλημα οδηγού = χωρίς OpenGL
        result = None
    _info = result
    return result


VERTEX = """
attribute vec2 corner;
uniform vec2 size;
varying vec2 pos;
void main() {
    pos = (corner * 0.5 + 0.5) * size;
    pos.y = size.y - pos.y;
    gl_Position = vec4(corner, 0.0, 1.0);
}
"""

FRAGMENT = """
#ifdef GL_ES
precision highp float;
#endif
const int N = %(points)d;
const float PI = 3.14159265358979;
uniform float spans[N];
uniform float bumps[N];
uniform vec2 center;
uniform float scale;
uniform float pixel;
uniform float wave;
uniform vec3 back;
uniform vec3 mainColor;
uniform vec3 glow;
uniform vec3 edge;
uniform vec3 idleFill;
uniform vec3 idleEdge;
uniform vec3 ring;
varying vec2 pos;

float at(float angle, int which) {
    float f = (angle + PI) / (2.0 * PI) * float(N - 1);
    int i = int(floor(f));
    i = i < 0 ? 0 : (i > N - 2 ? N - 2 : i);
    float t = f - float(i);
    if (which == 0) return mix(spans[i], spans[i + 1], t);
    return mix(bumps[i], bumps[i + 1], t);
}

// Κλίση της καμπύλης (px του mockup ανά rad), για σωστό πάχος γραμμής στις απότομες πλευρές.
float slope(float angle, int which) {
    float f = (angle + PI) / (2.0 * PI) * float(N - 1);
    int i = int(floor(f));
    i = i < 0 ? 0 : (i > N - 2 ? N - 2 : i);
    float step = 2.0 * PI / float(N - 1);
    if (which == 0) return (spans[i + 1] - spans[i]) / step;
    return (bumps[i + 1] - bumps[i]) / step;
}

float wrap(float angle) {
    return angle > PI ? angle - 2.0 * PI : (angle < -PI ? angle + 2.0 * PI : angle);
}

// Γραμμή πάχους w (px του mockup) σε απόσταση d (λογικά px)· ομαλή άκρη ενός pixel.
float stroke(float d, float w) {
    return clamp((w * scale * 0.5 - d) / pixel + 0.5, 0.0, 1.0);
}

vec4 over(vec4 below, vec3 color, float alpha) {
    return vec4(color * alpha + below.rgb * (1.0 - alpha), alpha + below.a * (1.0 - alpha));
}

// Η κορδέλα (γέμισμα 7 ζωνών + τρία περιγράμματα) σε μία γωνία· premultiplied.
vec4 layer(float angle, float r) {
    vec4 c = vec4(0.0);
    if (wave < 0.5) return c;
    float s = at(angle, 0);
    if (s > 0.0) {
        float t = (r - %(radius)f) / s;
        float k = slope(angle, 0) / max(r, 1.0);
        float inside = clamp((%(radius)f + s - r) * scale / sqrt(1.0 + k * k) / pixel + 0.5,
                             0.0, 1.0)
                     * clamp((r - %(radius)f) * scale / pixel + 0.5, 0.0, 1.0);
        float a = t < 0.08 ? 0.30 : t < 0.17 ? 0.35 : t < 0.25 ? 0.40 : t < 0.33 ? 0.45
                : t < 0.42 ? 0.50 : t < 0.50 ? 0.55 : 0.60;
        c = over(c, mainColor, a * inside);
    }
    if (s > 0.22) {
        float k = slope(angle, 0) / max(r, 1.0);
        float d = abs(r - (%(radius)f + s)) * scale / sqrt(1.0 + k * k);
        c = over(c, glow, 55.0 / 255.0 * stroke(d, 3.8));
        c = over(c, edge, 100.0 / 255.0 * stroke(d, 1.9));
        c = over(c, mainColor, stroke(d, 0.8));
    }
    return c;
}

void main() {
    vec2 d = pos - center;
    float r = length(d) / scale;
    float angle = atan(d.y, d.x);
    vec4 c = vec4(back, 1.0);
    if (r < %(radius)f * 0.8) {       // μέσα στον κύκλο: μόνο φόντο
        gl_FragColor = c;
        return;
    }
    float b = at(angle, 1);
    if (abs(b) > 0.22) {
        float lo = min(%(radius)f, %(radius)f + b), hi = max(%(radius)f, %(radius)f + b);
        float inside = clamp((hi - r) * scale / pixel + 0.5, 0.0, 1.0)
                     * clamp((r - lo) * scale / pixel + 0.5, 0.0, 1.0);
        c = over(c, idleFill, 90.0 / 255.0 * inside);
        float k = slope(angle, 1) / max(r, 1.0);
        c = over(c, idleEdge, 90.0 / 255.0 * stroke(abs(r - (%(radius)f + b)) * scale
                                                     / sqrt(1.0 + k * k), 0.9));
    }
    vec4 turned = layer(wrap(angle - PI / 2.0), r);
    c = vec4(turned.rgb * 0.5 + c.rgb * (1.0 - turned.a * 0.5), 1.0);
    vec4 straight = layer(angle, r);
    c = vec4(straight.rgb + c.rgb * (1.0 - straight.a), 1.0);
    c = over(c, ring, 225.0 / 255.0 * stroke(abs(r - %(radius)f) * scale, %(ring)f));
    gl_FragColor = vec4(c.rgb, 1.0);
}
"""


# Ίδια κίνηση και κάλυψη υποπίξελ με την εγκεκριμένη δοκιμή WebGL.
PARTICLE_VERTEX = """
#ifdef GL_ES
precision highp float;
#endif
uniform float travelLimit;
uniform float dpr;
attribute vec4 ray;
attribute vec3 dotData;
uniform float time;
uniform vec2 viewport;
uniform float unit;
varying float opacity;
varying vec2 center;
varying float radius;
void main(){
    float t=time;
    float d=fract(dotData.x+t*dotData.y);
    if (d >= travelLimit) {
        gl_Position = vec4(3., 3., 0., 1.);
        gl_PointSize = 1.;
        return;
    }
    float p=d/travelLimit;
    float r=468.*(1.-d);
    float margin=max(1.6*unit,1.5625*dpr)+dpr+4.1*unit;
    float edgeFade = clamp(((472. - r) * unit - margin) / (1.5 * dpr), 0., 1.);
    opacity = ray.w * (.84 + .16 * sin(ray.z + t * 1.7))
              * pow(1. - p, 0.65) * min(1., p * 35.) * edgeFade;
    vec2 offset=vec2(ray.x,-ray.y)*r*unit;
    center=viewport*.5+offset;
    radius=.95*dotData.z*(1.-.65*p)*unit;
    gl_Position=vec4(2.*offset/viewport,0.,1.);
    gl_PointSize=ceil(radius*2.+1.);
}
"""

PARTICLE_FRAGMENT = """
#ifdef GL_ES
precision highp float;
#endif
uniform float gain;
uniform vec3 tint;
varying float opacity;
varying vec2 center;
varying float radius;
void main(){
    vec2 d=abs(gl_FragCoord.xy-center);
    float halfWidth=radius*.886226925;
    vec2 coverage=clamp(min(vec2(1.),min(vec2(2.*halfWidth),vec2(.5+halfWidth)-d)),0.,1.);
    gl_FragColor=vec4(tint,min(1.0,0.85*gain*opacity*coverage.x*coverage.y));
}
"""


def _vec(color) -> tuple[float, float, float]:
    value = QColor(color) if isinstance(color, str) else QColor(*color)
    return value.redF(), value.greenF(), value.blueF()


class SpectrumRenderer:
    """Η σχεδίαση του «Φάσματος» σε τρέχον OpenGL context: την κάνει το :class:`SpectrumGL`
    στην ανακοίνωση και ο έλεγχος γραφικών (``client.graphics_check``) σε κρυφή επιφάνεια,
    με τον ίδιο κώδικα (#125)."""

    def __init__(self, scale: float):
        self.scale = scale
        self.program: QOpenGLShaderProgram | None = None
        self.buffer: QOpenGLBuffer | None = None
        self.particle_program: QOpenGLShaderProgram | None = None
        self.particle_buffer: QOpenGLBuffer | None = None
        self.ok = False
        self.error = ""
        self.frames = 0
        self._rain_start = time.monotonic()
        self._spans = np.zeros(pp.POINTS, np.float32)
        self._bumps = np.zeros(pp.POINTS, np.float32)
        self._wave = False

    def set_shape(self, ribbon: np.ndarray, bumps: list[np.ndarray]) -> None:
        self._wave = bool(ribbon.max() > .22)
        self._spans = np.asarray(ribbon, np.float32)
        total = np.zeros(pp.POINTS, np.float32)
        for span in bumps:
            total += span
        self._bumps = total

    def init(self, parent=None) -> str:
        """Shaders και buffers στο τρέχον context· "" αν πέτυχε, αλλιώς το σφάλμα."""
        try:
            program = QOpenGLShaderProgram(parent)
            source = FRAGMENT % {"points": pp.POINTS, "radius": pp.RADIUS,
                                 "ring": pp.RING_WIDTH}
            if not program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, VERTEX):
                return program.log() or "vertex shader"
            if not program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, source):
                return program.log() or "fragment shader"
            program.bindAttributeLocation("corner", 0)
            if not program.link():
                return program.log() or "link"
            buffer = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
            buffer.create()
            buffer.bind()
            data = np.array([-1, -1, 1, -1, -1, 1, 1, 1], np.float32).tobytes()
            buffer.allocate(data, len(data))
            buffer.release()
            particles = QOpenGLShaderProgram(parent)
            for kind, code in ((QOpenGLShader.ShaderTypeBit.Vertex, PARTICLE_VERTEX),
                               (QOpenGLShader.ShaderTypeBit.Fragment, PARTICLE_FRAGMENT)):
                if not particles.addShaderFromSourceCode(kind, code):
                    return particles.log() or "particle shader"
            particles.bindAttributeLocation("ray", 0)
            particles.bindAttributeLocation("dotData", 1)
            if not particles.link():
                return particles.log() or "particle link"
            dots = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
            if not dots.create() or not dots.bind():
                return "Αποτυχία δημιουργίας buffer σωματιδίων"
            data = rain.particle_data()
            dots.allocate(data, len(data))
            dots.release()
            self.particle_program, self.particle_buffer = particles, dots
            self.program, self.buffer, self.ok = program, buffer, True
            return ""
        except Exception as exc:  # noqa: BLE001
            return f"{type(exc).__name__}: {exc}"

    def paint(self, context: QOpenGLContext, width: int, height: int, dpr: float) -> None:
        """Ένα καρέ (``width``×``height`` λογικά px, ``dpr`` φυσικά px ανά λογικό)."""
        if not self.ok:
            return
        functions = context.functions()
        program = self.program
        program.bind()
        self.buffer.bind()
        program.enableAttributeArray(0)
        program.setAttributeBuffer(0, GL_FLOAT, 0, 2)
        program.setUniformValue("size", float(width), float(height))
        program.setUniformValue("center", width / 2.0, height / 2.0)
        program.setUniformValue1f("scale", float(self.scale))
        program.setUniformValue1f("pixel", 1.0 / max(1.0, dpr))
        program.setUniformValue1f("wave", 1.0 if self._wave else 0.0)
        for name, color in (("back", theme.CARD_BG), ("mainColor", theme.SPECTRUM),
                            ("glow", (176, 117, 242)), ("edge", (139, 72, 221)),
                            ("idleFill", (157, 101, 224)), ("idleEdge", (115, 61, 195)),
                            ("ring", (91, 43, 173))):
            program.setUniformValue(name, *_vec(color))
        program.setUniformValueArray("spans", self._spans.tolist(), pp.POINTS, 1)
        program.setUniformValueArray("bumps", self._bumps.tolist(), pp.POINTS, 1)
        functions.glDrawArrays(GL_TRIANGLE_STRIP, 0, 4)
        program.disableAttributeArray(0)
        self.buffer.release()
        program.release()
        self._draw_particles(context, functions, width, height, max(1.0, dpr))
        self.frames += 1

    def _draw_particles(self, context, functions, width: int, height: int, dpr: float) -> None:
        program, buffer = self.particle_program, self.particle_buffer
        desktop = not context.isOpenGLES()
        program.bind()
        buffer.bind()
        program.enableAttributeArray(0)
        program.enableAttributeArray(1)
        program.setAttributeBuffer(0, GL_FLOAT, 0, 4, 28)
        program.setAttributeBuffer(1, GL_FLOAT, 16, 3, 28)
        program.setUniformValue("viewport", float(round(width * dpr)),
                                float(round(height * dpr)))
        program.setUniformValue1f("unit", pp.RADIUS * self.scale * dpr / 472.0)
        program.setUniformValue1f("dpr", dpr)
        program.setUniformValue1f("time", (time.monotonic() - self._rain_start) * rain.SPEED)
        program.setUniformValue1f("travelLimit", 1.0 - rain.CENTER)
        program.setUniformValue1f("gain", rain.GAIN)
        program.setUniformValue("tint", *_vec(theme.SPECTRUM_PARTICLES))
        if desktop:
            functions.glEnable(GL_PROGRAM_POINT_SIZE)
        functions.glEnable(GL_BLEND)
        functions.glBlendFuncSeparate(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA, 1, GL_ONE_MINUS_SRC_ALPHA)
        functions.glDrawArrays(GL_POINTS, 0, rain.RAYS * rain.DOTS)
        functions.glDisable(GL_BLEND)
        if desktop:
            functions.glDisable(GL_PROGRAM_POINT_SIZE)
        program.disableAttributeArray(1)
        program.disableAttributeArray(0)
        buffer.release()
        program.release()


class SpectrumGL(QOpenGLWidget):
    """Η περιοχή του «Φάσματος»· ``set_shape`` σε κάθε καρέ, μετά ``update()``."""

    #: Το OpenGL ή ο shader απέτυχε: ο Client περνά στο «Απλό».
    failed = Signal(str)

    def __init__(self, scale: float, parent=None):
        super().__init__(parent)
        self.renderer = SpectrumRenderer(scale)
        self.error = ""

    @property
    def scale(self) -> float:
        return self.renderer.scale

    @scale.setter
    def scale(self, value: float) -> None:
        self.renderer.scale = value

    @property
    def ok(self) -> bool:
        return self.renderer.ok

    @ok.setter
    def ok(self, value: bool) -> None:
        self.renderer.ok = value

    @property
    def _rain_start(self) -> float:
        return self.renderer._rain_start

    @property
    def frames(self) -> int:
        return self.renderer.frames

    def set_shape(self, ribbon: np.ndarray, bumps: list[np.ndarray]) -> None:
        self.renderer.set_shape(ribbon, bumps)

    def _fail(self, error: str) -> None:
        self.renderer.ok = False
        self.error = error
        self.failed.emit(error)

    def initializeGL(self) -> None:   # noqa: N802 (Qt)
        error = self.renderer.init(self)
        if error:
            self._fail(error)

    def paintGL(self) -> None:   # noqa: N802 (Qt)
        self.renderer.paint(self.context(), self.width(), self.height(),
                            self.devicePixelRatioF())


__all__ = ["SpectrumGL", "SpectrumRenderer", "gl_info"]
