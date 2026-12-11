"""Εικόνες Inno Setup από το κοινό εικονίδιο και theme (εγκεκριμένο mockup PR120)."""
from pathlib import Path
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter
from PySide6.QtSvg import QSvgRenderer
from shared.ui import theme


def write_assets(folder: Path) -> None:
    folder = Path(folder)
    image = QImage(164, 314, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    gradient = QLinearGradient(0, 0, 164, 314)
    gradient.setColorAt(0, QColor(theme.PRIMARY)); gradient.setColorAt(1, QColor(theme.APP_ICON))
    painter.fillRect(image.rect(), gradient)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(255,255,255,36))
    painter.drawRoundedRect(QRectF(36,111,92,92),20,20)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    from PySide6.QtGui import QPen
    for radius,alpha in ((9,255),(21,217),(33,153)):
        painter.setPen(QPen(QColor(255,255,255,alpha),3))
        painter.drawEllipse(QRectF(82-radius,157-radius,radius*2,radius*2))
    painter.end()
    if not image.save(str(folder/'manager-wizard.bmp'), 'BMP'):
        raise OSError('Δεν δημιουργήθηκε η εικόνα του οδηγού')
    # Κοινό εικονίδιο πακέτου στην κεφαλίδα. Η μεγάλη εικόνα Τέλος είναι τα κύματα.
    small=QImage(48,48,QImage.Format.Format_RGB32);small.fill(QColor('white'))
    painter=QPainter(small)
    renderer=QSvgRenderer(str(theme.APP_ICON_SVG));renderer.render(painter,QRectF(4,4,40,40));painter.end()
    small.save(str(folder/'manager-small.bmp'),'BMP')
