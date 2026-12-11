"""Εικόνες Inno Setup από το κοινό εικονίδιο και theme (εγκεκριμένο mockup PR120)."""
from pathlib import Path
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QGuiApplication
from PySide6.QtSvg import QSvgRenderer
from shared.ui import theme


def write_assets(folder: Path) -> None:
    app = QGuiApplication.instance()
    if app is None:
        from shared.ui.offscreen import use_offscreen
        use_offscreen()
        app = QGuiApplication([])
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
    paths = {
        'box': '<path d="M8 18 24 10l16 8v18L24 44 8 36z" fill="#e8f1fb"/><path d="M8 18l16 8 16-8M24 26v18"/><circle cx="18" cy="31" r="6" fill="white"/><circle cx="18" cy="31" r="1.8" fill="#3b78c2"/>',
        'list': '<rect x="9" y="7" width="30" height="35" rx="3" fill="#e8f1fb"/><path d="M16 17l2.5 2.5L23 15M16 27l2.5 2.5L23 25M27 18h6M27 28h6M16 36h17"/>',
        'trash': '<path d="M10 14h28M19 14V10h10v4"/><path d="M13 14l2 27h18l2-27z" fill="#e8f1fb"/><path d="M21 20v15M27 20v15"/>',
        'progress': '<rect x="6" y="10" width="36" height="26" rx="2" fill="#e8f1fb"/><path d="M17 42h14M24 36v6"/><path d="M14 27h20" stroke-width="4" stroke="#bcd3ee"/><path d="M14 27h13" stroke-width="4"/>',
    }
    for name, body in paths.items():
        asset=QImage(48,48,QImage.Format.Format_RGB32);asset.fill(QColor('white'))
        painter=QPainter(asset)
        svg=('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48" fill="none" stroke="#3b78c2" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'+body+'</svg>').encode()
        renderer=QSvgRenderer(svg);renderer.render(painter);painter.end()
        if not asset.save(str(folder/f'manager-{name}.bmp'),'BMP'):raise OSError('Δεν δημιουργήθηκε εικονίδιο οδηγού')
    # Τα ίδια κυκλικά σύμβολα κατάστασης με τον εγκεκριμένο οδηγό Client/Manager.
    from PySide6.QtGui import QFont
    for name,color,glyph in (('ok','#107c10','✓'),('bad','#c42b1c','×'),('info','#0078d7','i')):
        asset=QImage(48,48,QImage.Format.Format_RGB32);asset.fill(QColor('white'))
        painter=QPainter(asset);painter.setRenderHint(QPainter.RenderHint.Antialiasing);painter.scale(3,3)
        painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor(color));painter.drawEllipse(QRectF(0,0,16,16))
        font=QFont('Georgia' if name=='info' else 'Segoe UI');font.setPixelSize(12);font.setBold(True);font.setItalic(name=='info')
        painter.setFont(font);painter.setPen(QColor('white'));painter.drawText(QRectF(0,0,16,16),Qt.AlignmentFlag.AlignCenter,glyph)
        painter.end();asset.save(str(folder/f'manager-status-{name}.bmp'),'BMP')
