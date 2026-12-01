"""Κοινό στυλ Qt του Director και του Client.

Fusion (ίδια σχεδίαση σε Windows/Linux) και διάταξη κουμπιών διαλόγων τύπου Windows σε
όλα τα συστήματα: «Άκυρο» τέρμα δεξιά (κανόνας χρήστη 1/12/2026, ui-style.md §6). Ισχύει
για QMessageBox/QInputDialog· οι δικοί μας διάλογοι βάζουν το «Άκυρο» τελευταίο στο footer.
"""
from __future__ import annotations

from PySide6.QtWidgets import QDialogButtonBox, QProxyStyle, QStyle, QStyleFactory


class AppStyle(QProxyStyle):
    def styleHint(self, hint, option=None, widget=None, returnData=None):  # noqa: N802 (Qt)
        if hint == QStyle.StyleHint.SH_DialogButtonLayout:
            return QDialogButtonBox.ButtonLayout.WinLayout.value
        return super().styleHint(hint, option, widget, returnData)


_styles: list[AppStyle] = []   # αναφορά Python: αλλιώς χάνεται η επικάλυψη του styleHint


def app_style() -> AppStyle:
    style = AppStyle(QStyleFactory.create("Fusion"))
    _styles.append(style)
    return style


__all__ = ["AppStyle", "app_style"]
