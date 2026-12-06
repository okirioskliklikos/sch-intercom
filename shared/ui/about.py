"""Σελίδα «Πληροφορίες» (Client) και καρτέλα «Πληροφορίες» (Director), PySide6.

Mockup: eikonidia/plirofories/client-info-v2.png (απόφαση χρήστη 6/12/2026)· τα δεδομένα από
το ``shared/third_party.json`` (``shared.third_party``). Κάρτες:

1. όνομα εφαρμογής και έκδοση,
2. «Εικονίδια»: μία γραμμή ανά πηγή και δημιουργό, με το λογότυπο της πηγής· μόνο όταν η
   εφαρμογή χρησιμοποιεί εικονίδια τρίτων,
3. «Λογισμικό ανοιχτού κώδικα»: όνομα, άδεια, σύνδεσμος· «Κείμενα αδειών…» ανοίγει διάλογο
   με τα πλήρη κείμενα.

Το ``px`` δίνεται από την εφαρμογή (Client και Director έχουν δικές τους μετρήσεις).
"""
from __future__ import annotations

from collections.abc import Callable
import html

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFontDatabase, QGuiApplication, QPixmap
from PySide6.QtWidgets import (QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget,
                               QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from shared import third_party as tp
from shared.ui import icons, theme

ICONS_TITLE = "Εικονίδια"
SOFTWARE_TITLE = "Λογισμικό ανοιχτού κώδικα"
LICENSES_BUTTON = "Κείμενα αδειών…"
LICENSES_TITLE = "Κείμενα αδειών"
VERSION = "Έκδοση {version}"
COPY = "Αντιγραφή"
COPIED = "Αντιγράφηκε ✓"
CLOSE = "Κλείσιμο"


def link_html(url: str, text: str | None = None) -> str:
    """Σύνδεσμος σε χρώμα primary, υπογραμμισμένος (mockup)· ανοίγει στον browser."""
    label = html.escape(text or tp.link_text(url))
    return (f'<a href="{html.escape(url)}" style="color:{theme.PRIMARY}; '
            f'text-decoration: underline;">{label}</a>')


def _link(url: str, px: Callable[[float], int]) -> QWidget:
    """Σύνδεσμος + εικονίδιο «εξωτερικός σύνδεσμος» (14 px στο mockup)."""
    box = QWidget()
    row = QHBoxLayout(box)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(px(5))
    label = QLabel(link_html(url))
    label.setObjectName("aboutLink")
    label.setTextFormat(Qt.TextFormat.RichText)
    label.setOpenExternalLinks(True)
    label.setToolTip(url)
    label.setCursor(Qt.CursorShape.PointingHandCursor)
    mark = QLabel()
    mark.setPixmap(icons.pixmap("external", theme.PRIMARY, px(14), stroke_width=2.0))
    row.addWidget(label)
    row.addWidget(mark)
    box.link = label
    return box


def _card(title: str | None, px: Callable[[float], int]) -> tuple[QFrame, QVBoxLayout, QHBoxLayout]:
    card = QFrame()
    card.setObjectName("card")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(px(18), px(14), px(18), px(16))
    layout.setSpacing(px(12))
    head = QHBoxLayout()
    if title:
        label = QLabel(title)
        label.setObjectName("cardTitle")
        head.addWidget(label, 1)
        layout.addLayout(head)
    return card, layout, head


def source_logo(file: str, size: int, ratio: float = 2.0) -> QPixmap:
    source = QPixmap(str(tp.icon_path(file)))
    if source.isNull():
        return QPixmap()
    device = max(1, round(size * ratio))
    scaled = source.scaled(device, device, Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
    scaled.setDevicePixelRatio(ratio)
    return scaled


class AboutPanel(QWidget):
    """Οι κάρτες της σελίδας· ``app`` = ``third_party.CLIENT`` ή ``third_party.DIRECTOR``."""

    def __init__(self, app: str, px: Callable[[float], int], *, version: str = "",
                 dialog_hook: Callable[[QDialog], None] | None = None, parent=None):
        super().__init__(parent)
        self.setObjectName("aboutBody")
        self.app = app
        self.px = px
        self.dialog_hook = dialog_hook
        self.dialog: LicensesDialog | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, px(theme.SCROLL_GAP), 0)   # κενό πριν από την κύλιση
        layout.setSpacing(px(theme.CARD_SPACING))

        card, body, _ = _card(None, px)
        row = QHBoxLayout()
        row.setSpacing(px(14))
        logo = QLabel()
        logo.setPixmap(icons.app_pixmap(px(theme.ABOUT_APP_ICON)))
        names = QVBoxLayout()
        names.setSpacing(px(2))
        self.app_name = QLabel(tp.APP_NAMES[app])
        self.app_name.setObjectName("aboutApp")
        self.app_name.setStyleSheet("font-weight: 600;")
        self.version = QLabel()
        self.version.setObjectName("muted")
        names.addWidget(self.app_name)
        names.addWidget(self.version)
        row.addWidget(logo, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addLayout(names, 1)
        body.addLayout(row)
        self.app_card = card
        layout.addWidget(card)
        self.set_version(version)

        self.groups = tp.icon_groups(app)
        self.icons_card, body, _ = _card(ICONS_TITLE, px)
        self.icon_rows: list[dict] = []
        for group in self.groups:
            row = QHBoxLayout()
            row.setSpacing(px(14))
            logo = QLabel()
            size = px(theme.ABOUT_SOURCE_LOGO)
            logo.setFixedSize(size, size)
            if group["logo"]:
                logo.setPixmap(source_logo(group["logo"], size))
            texts = QVBoxLayout()
            texts.setSpacing(px(2))
            title = QLabel(group["title"])
            title.setStyleSheet("font-weight: 500;")
            detail = QLabel(group["detail"])
            detail.setObjectName("muted")
            detail.setWordWrap(True)
            texts.addWidget(title)
            texts.addWidget(detail)
            link = _link(group["source_url"], px)
            row.addWidget(logo, 0, Qt.AlignmentFlag.AlignVCenter)
            row.addLayout(texts, 1)
            row.addWidget(link, 0, Qt.AlignmentFlag.AlignVCenter)
            body.addLayout(row)
            self.icon_rows.append({"title": title.text(), "detail": detail.text(),
                                   "link": group["source_url"], "logo": group["logo"]})
        self.icons_card.setVisible(bool(self.groups))
        layout.addWidget(self.icons_card)

        self.software = tp.software(app)
        self.software_card, body, head = _card(SOFTWARE_TITLE, px)
        self.licenses_button = QPushButton(LICENSES_BUTTON)
        self.licenses_button.setObjectName("pillSmall")
        self.licenses_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.licenses_button.setIcon(icons.icon("document", theme.TEXT, size=px(theme.ICON)))
        self.licenses_button.setIconSize(QSize(px(theme.ICON), px(theme.ICON)))
        self.licenses_button.clicked.connect(self.open_licenses)
        head.addWidget(self.licenses_button, 0, Qt.AlignmentFlag.AlignRight)
        grid = QGridLayout()
        grid.setHorizontalSpacing(px(theme.ABOUT_COLUMN_GAP))
        grid.setVerticalSpacing(px(8))
        grid.setColumnStretch(2, 1)
        self.software_rows: list[dict] = []
        for index, entry in enumerate(self.software):
            name = QLabel(entry["name"])
            name.setObjectName("kvLabel")
            license_label = QLabel(entry["license"])
            license_label.setObjectName("kvValue")
            license_label.setStyleSheet("font-weight: 500;")
            grid.addWidget(name, index, 0)
            grid.addWidget(license_label, index, 1)
            grid.addWidget(_link(entry["url"], px), index, 2, Qt.AlignmentFlag.AlignRight)
            self.software_rows.append({"name": entry["name"], "license": entry["license"],
                                       "link": entry["url"]})
        body.addLayout(grid)
        layout.addWidget(self.software_card)
        layout.addStretch(1)

    def set_version(self, version: str) -> None:
        self.version.setText(VERSION.format(version=version or "—"))

    def open_licenses(self) -> "LicensesDialog":
        self.dialog = LicensesDialog(self.app, self.px, self)
        if self.dialog_hook is not None:
            self.dialog_hook(self.dialog)
        else:
            self.dialog.exec()
        return self.dialog

    def dump(self) -> dict:
        return {"app": self.app_name.text(), "version": self.version.text(),
                "icons": self.icon_rows if not self.icons_card.isHidden() else [],
                "software": self.software_rows}


class LicensesDialog(QDialog):
    """«Κείμενα αδειών»: λίστα αριστερά, πλήρες κείμενο δεξιά, «Αντιγραφή» και «Κλείσιμο»."""

    def __init__(self, app: str, px: Callable[[float], int], parent=None):
        super().__init__(parent)
        self.setObjectName("maintenanceDialog")
        self.setWindowTitle(LICENSES_TITLE)
        self.setWindowIcon(icons.app_icon())
        self.setModal(True)
        self.resize(px(theme.LICENSES_DIALOG_W), px(theme.LICENSES_DIALOG_H))
        self.entries = tp.license_entries(app)
        self.app = app
        layout = QVBoxLayout(self)
        layout.setContentsMargins(px(15), px(14), px(15), px(15))
        layout.setSpacing(px(11))
        title = QLabel(LICENSES_TITLE)
        title.setObjectName("cardTitle")
        layout.addWidget(title)
        row = QHBoxLayout()
        row.setSpacing(px(10))
        self.list = QListWidget()
        self.list.setObjectName("licenseList")
        self.list.setFixedWidth(px(theme.LICENSES_LIST_W))
        self.list.addItems([entry["name"] for entry in self.entries])
        self.text = QPlainTextEdit()
        self.text.setObjectName("licenseText")
        self.text.setReadOnly(True)
        # Τα κείμενα έχουν ήδη αλλαγές γραμμής (~72 χαρακτήρες): χωρίς αναδίπλωση.
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        mono.setPointSizeF(self.font().pointSizeF() * 0.9)
        self.text.setFont(mono)
        row.addWidget(self.list)
        row.addWidget(self.text, 1)
        layout.addLayout(row, 1)
        footer = QHBoxLayout()
        footer.addStretch(1)
        self.copy_button = QPushButton(COPY)
        self.copy_button.setObjectName("secondaryAction")
        self.copy_button.setIcon(icons.icon("copy", theme.TEXT, size=px(theme.ICON)))
        self.copy_button.setIconSize(QSize(px(theme.ICON), px(theme.ICON)))
        self.close_button = QPushButton(CLOSE)
        self.close_button.setObjectName("primaryAction")
        for button in (self.copy_button, self.close_button):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            footer.addWidget(button)
        self.copy_button.clicked.connect(self.copy)
        self.close_button.clicked.connect(self.accept)
        layout.addLayout(footer)
        self.list.currentRowChanged.connect(self.show_entry)
        if self.entries:
            self.list.setCurrentRow(0)

    def show_entry(self, index: int) -> None:
        if 0 <= index < len(self.entries):
            self.text.setPlainText(tp.license_text(self.entries[index], self.app))
            self.text.moveCursor(self.text.textCursor().MoveOperation.Start)
            self.copy_button.setText(COPY)

    def copy(self) -> None:
        QGuiApplication.clipboard().setText(self.text.toPlainText())
        self.copy_button.setText(COPIED)
