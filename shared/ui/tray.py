"""Κοινή σχεδίαση εικονιδίων περιοχής ειδοποιήσεων Manager και Client."""

import os
import sys

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from shared.ui import theme

TRAY_SIZES = (16, 20, 24, 32, 40, 48, 64)
TRAY_RING_WIDTH = 1.3


def taskbar_is_dark() -> bool:
    """Διαβάζει το θέμα της γραμμής εργασιών, με σκούρα μπάρα στο Linux."""
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows"
                                r"\CurrentVersion\Themes\Personalize") as key:
                return winreg.QueryValueEx(key, "SystemUsesLightTheme")[0] == 0
        except OSError:
            return True     # Windows 10 πριν από το φωτεινό θέμα: σκούρα γραμμή
    if sys.platform.startswith("linux"):
        return True
    app = QApplication.instance()
    if app is None:
        return False
    scheme = app.styleHints().colorScheme()
    if scheme != Qt.ColorScheme.Unknown:
        return scheme == Qt.ColorScheme.Dark
    return app.palette().window().color().lightness() < 128


def tray_svg(color: str) -> str:
    """Τα κύματα του εικονιδίου εφαρμογής (§3) μονόχρωμα, χωρίς φόντο, ίδια ένταση."""
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="2.8 2.8 18.4 18.4">'
            f'<circle cx="12" cy="12" r="2.4" fill="{color}"/>'
            f'<circle cx="12" cy="12" r="5.2" fill="none" stroke="{color}" stroke-width="{TRAY_RING_WIDTH}"/>'
            f'<circle cx="12" cy="12" r="8.2" fill="none" stroke="{color}" stroke-width="{TRAY_RING_WIDTH}"/>'
            '</svg>')


def tray_pixmap(size: int, color: str, dot_color: str | None, *,
                outlined: bool = False) -> QPixmap:
    """Μονόχρωμα κύματα στο 85% κάτω αριστερά (μαύρα, λευκά σε σκούρα γραμμή) και
    κουκκίδα πάνω δεξιά με διάφανο κενό γύρω της (ui-style.md §10). Σε παύση η κουκκίδα είναι κούφια."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    side = size * theme.TRAY_APP_SCALE
    QSvgRenderer(QByteArray(tray_svg(color).encode())).render(
        painter, QRectF(0, size - side, side, side))
    if dot_color is not None:
        radius = size * theme.TRAY_DOT
        ring = max(1.0, size * theme.TRAY_DOT_RING)
        outer = radius + ring
        center = QPointF(size - outer, outer)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        painter.setBrush(QColor(0, 0, 0))
        painter.drawEllipse(center, outer, outer)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        if outlined:
            width = max(1.5, TRAY_RING_WIDTH * side / 18.4)
            pen = painter.pen()
            pen.setStyle(Qt.PenStyle.SolidLine)
            pen.setColor(QColor(dot_color))
            pen.setWidthF(width)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            radius -= width / 2
        else:
            painter.setBrush(QColor(dot_color))
        painter.drawEllipse(center, radius, radius)
    painter.end()
    return pm


def menu_dot_icon(dot_color: str) -> QIcon:
    """Κουκκίδα κατάστασης δίπλα στο «αίθουσα · PC» του μενού tray (απόφαση χρήστη 4/12/2026).
    Ίδιο χρώμα και στη γκρι (ανενεργή) γραμμή: η εικόνα μπαίνει και για τη Disabled μορφή."""
    result = QIcon()
    for size in (16, 20, 24, 32, 48):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(dot_color))
        radius = size * theme.MENU_DOT
        painter.drawEllipse(QPointF(size / 2, size / 2), radius, radius)
        painter.end()
        for mode in (QIcon.Mode.Normal, QIcon.Mode.Disabled):
            result.addPixmap(pm, mode)
    return result


def tray_icon(color: str, dot_color: str | None, *, outlined: bool = False) -> QIcon:
    result = QIcon()
    for size in TRAY_SIZES:
        result.addPixmap(tray_pixmap(size, color, dot_color, outlined=outlined))
    return result
