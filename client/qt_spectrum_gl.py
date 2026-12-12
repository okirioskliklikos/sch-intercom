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
from shared.ui import theme

GL_VENDOR, GL_RENDERER, GL_VERSION = 0x1F00, 0x1F01, 0x1F02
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
uniform float rainTime;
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

// Σταθερό κόστος ανά pixel: μόνο η κοντινότερη ακτίνα και το τρέχον κελί.
// Το ρολόι επαναλαμβάνεται ανά 64 s με ακέραιο πλήθος κύκλων ανά ακτίνα.
float rain(float angle, float r) {
    const float rays = 252.0;
    const float cells = 70.0;  // round(234 * 0.19 / 0.64), όπως στο HTML
    const float radius = %(radius)f;
    float depth = 1.0 - r / radius;
    float u = (angle / (2.0 * PI) + 0.5) * rays;
    float id = min(floor(u), rays - 1.0);
    vec3 seed = fract((id + 1.0) * vec3(0.1031, 0.11369, 0.13787));
    seed = fract(seed * (seed.yzx + 19.19));
    float rate = 1.7 * 0.64 * (0.38 + 0.23 * seed.x);
    float travel = rainTime * floor(64.0 * rate + 0.5) / 64.0;
    float v = (depth - travel + seed.y) * cells;
    float cell = mod(floor(v), cells);
    float h = fract((cell + seed.z) * 0.618034);
    h = fract(h * (h + 31.7));
    vec2 delta = vec2((u - id - 0.5) * r * (2.0 * PI / rays),
                      (fract(v) - 0.25 - 0.5 * h) * radius / cells);
    float progress = depth / 0.69;
    float dotRadius = (0.33 + 0.25 * h) * (1.0 - 0.65 * progress);
    float coverage = clamp((dotRadius - length(delta)) * scale / pixel + 0.5, 0.0, 1.0);
    float gap = radius - r - %(ring)f * 0.5;
    float fade = smoothstep(0.0, 2.0, gap * scale / pixel);
    return coverage * fade * (1.0 - progress) * (0.18 + 0.78 * seed.z) * (0.45 + 0.55 * h);
}

void main() {
    vec2 d = pos - center;
    float r = length(d) / scale;
    if (r <= %(radius)f * 0.31) {
        gl_FragColor = vec4(back, 1.0);
        return;
    }
    float angle = atan(d.y, d.x);
    vec4 c = vec4(back, 1.0);
    if (r < %(radius)f - %(ring)f * 0.5)
        c = over(c, mainColor, rain(angle, r));
    if (r < %(radius)f * 0.8) {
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


def _vec(color) -> tuple[float, float, float]:
    value = QColor(color) if isinstance(color, str) else QColor(*color)
    return value.redF(), value.greenF(), value.blueF()


class SpectrumGL(QOpenGLWidget):
    """Η περιοχή του «Φάσματος»· ``set_shape`` σε κάθε καρέ, μετά ``update()``."""

    #: Το OpenGL ή ο shader απέτυχε: ο Client περνά στο «Απλό».
    failed = Signal(str)

    def __init__(self, scale: float, parent=None):
        super().__init__(parent)
        self.scale = scale
        self.program: QOpenGLShaderProgram | None = None
        self.buffer: QOpenGLBuffer | None = None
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

    def _fail(self, error: str) -> None:
        self.ok = False
        self.error = error
        self.failed.emit(error)

    def initializeGL(self) -> None:   # noqa: N802 (Qt)
        try:
            program = QOpenGLShaderProgram(self)
            source = FRAGMENT % {"points": pp.POINTS, "radius": pp.RADIUS,
                                 "ring": pp.RING_WIDTH}
            if not program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, VERTEX):
                return self._fail(program.log())
            if not program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, source):
                return self._fail(program.log())
            program.bindAttributeLocation("corner", 0)
            if not program.link():
                return self._fail(program.log())
            buffer = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
            buffer.create()
            buffer.bind()
            data = np.array([-1, -1, 1, -1, -1, 1, 1, 1], np.float32).tobytes()
            buffer.allocate(data, len(data))
            buffer.release()
            self.program, self.buffer, self.ok = program, buffer, True
        except Exception as exc:  # noqa: BLE001
            self._fail(f"{type(exc).__name__}: {exc}")

    def paintGL(self) -> None:   # noqa: N802 (Qt)
        if not self.ok:
            return
        functions = self.context().functions()
        program = self.program
        program.bind()
        self.buffer.bind()
        program.enableAttributeArray(0)
        program.setAttributeBuffer(0, GL_FLOAT, 0, 2)
        width, height = self.width(), self.height()
        program.setUniformValue("size", float(width), float(height))
        program.setUniformValue("center", width / 2.0, height / 2.0)
        program.setUniformValue1f("scale", float(self.scale))
        program.setUniformValue1f("pixel", 1.0 / max(1.0, self.devicePixelRatioF()))
        program.setUniformValue1f("rainTime", (time.monotonic() - self._rain_start) % 64.0)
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
        self.frames += 1


__all__ = ["SpectrumGL", "gl_info"]
