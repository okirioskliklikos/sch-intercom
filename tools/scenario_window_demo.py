"""Στιγμιότυπα του παραθύρου σεναρίου στον Client (σύγκριση με τα mockups ``senaria/client/v3``).

    python -m tools.scenario_window_demo --out /tmp/scenario-shots [--image θρανίο.png] [--width 1366]

Βγάζει c-run.png, c-ann.png, c-end.png, c-stopped.png (offscreen, χωρίς ήχο).
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import tempfile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _demo_image(folder: Path) -> Path:
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter
    image = QImage(400, 260, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(229, 231, 235))
        painter.drawEllipse(QRectF(30, 236, 340, 20))
        painter.setBrush(QColor(183, 121, 61))
        painter.drawRoundedRect(QRectF(40, 58, 320, 22), 5, 5)
        painter.setBrush(QColor(154, 99, 49))
        painter.drawRect(QRectF(62, 82, 16, 160))
        painter.drawRect(QRectF(322, 82, 16, 160))
        painter.setBrush(QColor(242, 201, 160))
        painter.drawEllipse(QRectF(144, 116, 48, 48))
        painter.setBrush(QColor(29, 90, 153))
        painter.drawPie(QRectF(130, 164, 102, 144), 0, 180 * 16)
    finally:
        painter.end()
    out = folder / "θρανίο.png"
    image.save(str(out), "PNG")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--image", type=Path)
    parser.add_argument("--width", type=int, default=1366, help="πλάτος «οθόνης»")
    args = parser.parse_args()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if os.environ["QT_QPA_PLATFORM"] == "offscreen":
        from shared.ui.offscreen import use_offscreen
        use_offscreen()
    from PySide6.QtWidgets import QApplication
    from client import popup as pp
    from client.qt_client import setup_application
    from client.qt_popup import AnnouncementPopup
    from client.qt_scenario import ScenarioWindow
    setup_application()
    args.out.mkdir(parents=True, exist_ok=True)
    image = args.image or _demo_image(Path(tempfile.mkdtemp()))
    text = {"type": "text", "text": "Σεισμός! Μπείτε κάτω από τα θρανία", "area": [0, 0, 0, 2],
            "halign": "center", "valign": "middle", "size": 250, "hide": None}
    picture = {"type": "image", "file": "x", "area": [1, 0, 2, 1], "size": 90,
               "halign": "center", "valign": "middle", "hide": None}
    spectrum = {"type": "spectrum", "area": [1, 2, 2, 2], "size": 80, "halign": "center",
                "valign": "middle", "hide": None}
    end = {"type": "text", "text": "Η άσκηση σεισμού ολοκληρώθηκε. Οι μαθητές επιστρέφουν στις "
           "αίθουσες.", "area": [2, 0, 2, 2], "halign": "center", "valign": "bottom",
           "size": 160, "hide": None}

    width = round(args.width * 0.75)

    class Window(ScenarioWindow):
        def _fit_to_screen(self):           # «οθόνη» --width, όχι η offscreen
            self.setFixedSize(width, round(width * 9 / 16))

    def window():
        return Window(fade=False, levels=lambda: [0.3 + 0.5 * abs(((i * 7) % 11) / 11 - .5)
                                                  for i in range(18)])

    def shot(widget, name):
        QApplication.processEvents()
        widget.grab().save(str(args.out / f"{name}.png"))
        print(args.out / f"{name}.png")

    run = window()
    run.on_started("r", "Άσκηση σεισμού", 5)
    run.on_phase(2, 5, "Έναρξη")
    for key, step, path in ((1, text, None), (2, picture, image), (3, spectrum, None)):
        run.on_show(key, step, path, True)
    shot(run, "c-run")
    presence = pp.Presence()
    presence.set_active(True)
    popup = AnnouncementPopup(pp.Taps(), pp.AnimationChoice(), presence, gl=lambda: None)
    run.embed_announcement(popup)
    popup.begin(None)
    popup._ripples = [(pp.CIRCLE / 2 + 60, .07), (pp.CIRCLE / 2 + 40, .2),
                      (pp.CIRCLE / 2 + 18, .33)]
    shot(run, "c-ann")
    popup.timer.stop()
    done = window()
    done.on_started("r", "Άσκηση σεισμού", 5)
    done.on_show(9, end, None, True)
    done.on_finished(False)
    shot(done, "c-end")
    stopped = window()
    stopped.on_started("r", "Άσκηση σεισμού", 5)
    stopped.on_show(1, text, None, True)
    stopped.on_finished(True)
    shot(stopped, "c-stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
