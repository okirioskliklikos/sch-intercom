"""«Άκυρο» τέρμα δεξιά σε όλους τους διαλόγους Director και Client (κανόνας χρήστη 1/12/2026).

Δικοί μας διάλογοι: σειρά στο footer. Μηνύματα συστήματος (QMessageBox): το
``shared/ui/style.py`` επιβάλλει διάταξη Windows και στο Linux, όπου π.χ. το GNOME θα
έβαζε το «Άκυρο» αριστερά.
"""
from __future__ import annotations

import unittest

from shared.ui.offscreen import use_offscreen
use_offscreen()

try:
    from PySide6.QtWidgets import QApplication, QDialogButtonBox, QMessageBox, QPushButton, QStyle
    from director import qt_maintenance
    from director.qt_gui import create_application
    from client import qt_client
    from shared.ui import style as app_style_module
except ImportError as exc:  # pragma: no cover - εξαρτάται από το περιβάλλον
    QT_ERROR = str(exc)
else:
    QT_ERROR = None


def _x(button, dialog) -> int:
    return button.mapTo(dialog, button.rect().topLeft()).x()


@unittest.skipIf(QT_ERROR, f"PySide6 δεν είναι διαθέσιμο: {QT_ERROR}")
class CancelLastTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_application(base_pt=10)

    def flush(self):
        for _ in range(3):
            QApplication.processEvents()

    def check(self, dialog, cancel, accept):
        dialog.show()
        self.flush()
        try:
            self.assertGreater(_x(cancel, dialog), _x(accept, dialog))
        finally:
            dialog.close()

    def test_style_forces_windows_button_layout(self):
        # Το QApplication.style() είναι το style των QSS γύρω από το δικό μας proxy.
        ours = app_style_module._styles[-1]
        self.assertEqual(ours.baseStyle().name().lower(), "fusion")
        for style in (ours, QApplication.style()):
            self.assertEqual(style.styleHint(QStyle.StyleHint.SH_DialogButtonLayout),
                             QDialogButtonBox.ButtonLayout.WinLayout.value)

    def test_director_dialog_footer(self):
        dialog = qt_maintenance._Dialog("Δοκιμή")
        cancel, accept = dialog.footer("Δημιουργία")
        self.assertEqual(cancel.text(), "Άκυρο")
        self.check(dialog, cancel, accept)

    def test_client_dialog_footer(self):
        dialog = qt_client.ScaleDialog(100)
        self.check(dialog, dialog.cancel, dialog.accept_button)

    def test_message_box_cancel_last(self):
        for role in (QMessageBox.ButtonRole.DestructiveRole, QMessageBox.ButtonRole.AcceptRole):
            with self.subTest(role=role):
                box = QMessageBox(QMessageBox.Icon.Warning, "Δοκιμή", "Κείμενο",
                                  QMessageBox.StandardButton.Cancel)
                accept = box.addButton("Ενέργεια", role)
                cancel = box.button(QMessageBox.StandardButton.Cancel)
                self.check(box, cancel, accept)

    def test_client_setup_uses_same_style(self):
        before = len(app_style_module._styles)
        qt_client.setup_application(base_pt=10)
        try:
            self.assertEqual(len(app_style_module._styles), before + 1)
        finally:
            create_application(base_pt=10)


if __name__ == "__main__":
    unittest.main()
