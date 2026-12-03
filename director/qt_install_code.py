"""Κάρτα «Κωδικός εγκατάστασης» στο Ασφάλεια → Πιστοποιητικά (Δ 2/12/2026).

Mockup ``kodikos-egkatastasis`` (#certs, #certs-shown, #new, #certs-backup): κρυμμένος
κωδικός με μάτι και «Αντιγραφή», «Ισχύει από», «Χρησιμοποιήθηκε», κουμπί «Νέος κωδικός…»
με επιβεβαίωση. Στον Εφεδρικό λουκέτο «Αλλαγή μόνο στον Κύριο» αντί για κουμπί.

Mockup v3 (απόφαση χρήστη 3/12/2026): ο κωδικός μεγάλος, σε πλαίσιο στο κέντρο της κάρτας
(3 ομάδες των 4 με γκρι γραμμούλες ανάμεσα)· δεξιά του μάτι και «Αντιγραφή».
"""
from __future__ import annotations

from collections.abc import Callable
import time

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QToolButton,
                               QVBoxLayout, QWidget)

from director import maintenance as m
from director.qt_gui import px
from director.qt_maintenance import (COPY, KeyValues, _button, _Dialog, _label,
                                    set_copy_state)
from director.security import (CODE_MASKED, CODE_TITLE, TEXT_CODE_PRIMARY_ONLY,
                               TEXT_NEW_CODE, code_usage_text)
from shared.install_code import InstallCodeError
from shared.ui import icons, theme

NEW_CODE_TITLE = "Νέος κωδικός εγκατάστασης"
NEW_CODE_ACTION = "Νέος κωδικός"
NEW_CODE_TEXT = ("Ο τωρινός κωδικός παύει να ισχύει. Οι υπολογιστές που είναι ήδη "
                 "εγκατεστημένοι δεν επηρεάζονται.")
NEW_CODE_WARN = "Νέες εγκαταστάσεις θα χρειάζονται τον νέο κωδικό (και το /CODE= στα scripts)."


class NewCodeDialog(_Dialog):
    """Επιβεβαίωση νέου κωδικού (mockup ``#new``)· προεπιλογή «Άκυρο»."""

    def __init__(self, parent=None):
        super().__init__(NEW_CODE_TITLE, parent)
        text = _label(NEW_CODE_TEXT)
        text.setWordWrap(True)
        warn = _label(NEW_CODE_WARN, "warnText")
        warn.setWordWrap(True)
        self.body.addWidget(text)
        self.body.addWidget(warn)
        self.cancel, self.accept_button = self.footer(NEW_CODE_ACTION)
        self.accept_button.setIcon(icons.icon("key", theme.WHITE, size=px(theme.ICON)))
        self.accept_button.setIconSize(QSize(px(theme.ICON), px(theme.ICON)))
        self.cancel.setDefault(True)
        self.cancel.setFocus()
        self.accept_button.clicked.connect(self.accept)


class CodeDisplay(QFrame):
    """Ο κωδικός σε πλαίσιο: 3 ομάδες με γραμμούλες. ``text()`` δίνει όλο το κείμενο."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("installCodeBox")
        row = QHBoxLayout(self)
        row.setContentsMargins(px(20), px(6), px(20), px(6))
        row.setSpacing(px(10))
        row.addStretch(1)
        mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        self.groups: list[QLabel] = []
        for index in range(3):
            if index:
                sep = QFrame()
                sep.setObjectName("installCodeSep")
                sep.setFixedSize(px(14), px(3))
                row.addWidget(sep, 0, Qt.AlignmentFlag.AlignVCenter)
            group = _label("", "installCodeGroup")
            group.setFont(mono)
            group.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            row.addWidget(group, 0, Qt.AlignmentFlag.AlignVCenter)
            self.groups.append(group)
        row.addStretch(1)
        self._text = ""

    def text(self) -> str:
        return self._text

    def setText(self, text: str) -> None:   # noqa: N802 (ίδιο όνομα με το QLabel)
        self._text = text
        parts = (text.split("-") + ["", "", ""])[:3]
        masked = text == CODE_MASKED
        for group, part in zip(self.groups, parts):
            group.setText(part)
            group.setProperty("masked", "true" if masked else "false")
            group.style().unpolish(group)
            group.style().polish(group)


class InstallCodeCard(QFrame):
    """``codes``: `shared.install_code.InstallCodeStore` (info/regenerate)."""

    def __init__(self, codes, *, clock: Callable[[], float] = time.time,
                 dialog_hook: Callable[[QDialog], bool] | None = None, parent=None):
        super().__init__(parent)
        self.codes = codes
        self.clock = clock
        self.dialog_hook = dialog_hook
        self.info: dict | None = None
        self.primary = True
        # Ίδια κάρτα και πλάτος με την «Ταυτότητα Manager» (_card).
        self.setObjectName("card")
        self.setMaximumWidth(px(theme.IDENTITY_CARD_MAX))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(px(15), px(12), px(15), px(15))
        layout.setSpacing(px(10))
        layout.addWidget(_label(CODE_TITLE, "cardTitle"))
        self.code = CodeDisplay()
        self.reveal_button = QToolButton()
        self.reveal_button.setObjectName("rowMenu")
        self.reveal_button.setCheckable(True)
        self.reveal_button.setIconSize(QSize(px(theme.EYE_ICON), px(theme.EYE_ICON)))
        self.reveal_button.setFixedSize(px(theme.EYE_ICON + 8), px(theme.EYE_ICON + 8))
        self.reveal_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reveal_button.toggled.connect(self._show_code)
        self.copy_button = _button(COPY, "pill", "copy")
        self.copy_button.clicked.connect(self.copy_code)
        self.copy_button.setProperty("copyPill", True)
        # Γραμμή «Κωδικός» όπως οι υπόλοιπες· μάτι και «Αντιγραφή» δεξιά από το πλαίσιο
        # (σχόλια χρήστη 3/12/2026).
        code_row = QWidget()
        tools = QHBoxLayout(code_row)
        tools.setContentsMargins(0, 0, 0, 0)
        tools.setSpacing(px(12))
        # Το πλαίσιο πιάνει όλη τη δεύτερη στήλη ως το μάτι, ο κωδικός στο κέντρο του·
        # μάτι και «Αντιγραφή» στοιχισμένα δεξιά, όπως στην Ταυτότητα (σχόλια χρήστη 3/12/2026).
        # Η δεξιά άκρη του πλαισίου στην ίδια ευθεία με το τέλος του αποτυπώματος
        # στην «Ταυτότητα Manager» (σχόλιο χρήστη 3/12/2026): το δεξί περιθώριο το ρυθμίζει
        # το `CertificatesPanel.align_code_box` σε κάθε κλίμακα.
        holder = QWidget()
        holder_layout = QHBoxLayout(holder)
        holder_layout.setContentsMargins(0, 0, px(12), 0)
        holder_layout.addWidget(self.code)
        tools.setSpacing(0)
        tools.addWidget(holder, 1, Qt.AlignmentFlag.AlignVCenter)
        tools.addWidget(self.reveal_button, 0, Qt.AlignmentFlag.AlignVCenter)
        tools.addSpacing(px(12))
        self.copy_gap = tools.itemAt(tools.count() - 1).spacerItem()
        tools.addWidget(self.copy_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.rows = KeyValues()
        self.rows.add("code", "Κωδικός", code_row)
        self.rows.setAlignment(self.rows.labels["code"],
                               Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.rows.add("created", "Ισχύει από")
        self.rows.add("uses", "Χρησιμοποιήθηκε")
        layout.addLayout(self.rows)
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(px(6))
        actions.addStretch(1)
        self.new_button = _button(TEXT_NEW_CODE, "secondaryAction", "key")
        self.new_button.clicked.connect(self.new_code)
        actions.addWidget(self.new_button)
        # Εφεδρικός: λουκέτο και γκρι κείμενο στη θέση του κουμπιού (mockup #certs-backup).
        self.lock_note = QWidget()
        lock = QHBoxLayout(self.lock_note)
        lock.setContentsMargins(0, 0, 0, 0)
        lock.setSpacing(px(6))
        icon = QLabel()
        icon.setPixmap(icons.pixmap("lock", theme.TEXT_MUTED, px(theme.ICON), stroke_width=2.0))
        lock.addWidget(icon, 0, Qt.AlignmentFlag.AlignVCenter)
        self.lock_label = _label(TEXT_CODE_PRIMARY_ONLY, "lockNote")
        lock.addWidget(self.lock_label, 0, Qt.AlignmentFlag.AlignVCenter)
        self.lock_note.hide()
        actions.addWidget(self.lock_note)
        layout.addLayout(actions)
        self._copied_timer = QTimer(self)
        self._copied_timer.setSingleShot(True)
        self._copied_timer.timeout.connect(lambda: set_copy_state(self.copy_button))
        self._show_code(False)

    # ------------------------------------------------------------------ κατάσταση
    def set_primary(self, primary: bool) -> None:
        if primary == self.primary:
            return
        self.primary = primary
        self.new_button.setVisible(primary)
        self.lock_note.setVisible(not primary)

    def refresh(self) -> None:
        try:
            self.info = self.codes.info()
        except (OSError, InstallCodeError) as exc:
            self.info = None
            self.code.setText("")
            self.rows.set("created", f"Σφάλμα: {exc}", "err")
            self.rows.set("uses", "—")
            return
        self._show_code(self.reveal_button.isChecked())
        self.rows.set("created", m.date_text(self.info["created"]))
        self.rows.set("uses", code_usage_text(self.info, self.clock()))

    def _show_code(self, shown: bool) -> None:
        """Προεπιλογή κρυμμένος· η «Αντιγραφή» δίνει πάντα όλο τον κωδικό."""
        name = "eye-off" if shown else "eye"
        self.reveal_button.setIcon(icons.icon(name, theme.TEXT_MUTED, size=px(theme.EYE_ICON)))
        self.reveal_button.setToolTip("Απόκρυψη κωδικού" if shown else "Εμφάνιση κωδικού")
        self.reveal_button.setAccessibleName(self.reveal_button.toolTip())
        if self.info is None:
            self.code.setText(CODE_MASKED)
            return
        self.code.setText(self.info["code"] if shown else CODE_MASKED)

    def copy_code(self) -> None:
        if self.info is None:
            return
        QGuiApplication.clipboard().setText(self.info["code"])
        set_copy_state(self.copy_button, True)
        self._copied_timer.start(2000)

    def new_code(self) -> None:
        if not self.primary:
            return
        dialog = NewCodeDialog(self)
        accepted = (self.dialog_hook(dialog) if self.dialog_hook is not None
                    else dialog.exec() == QDialog.DialogCode.Accepted)
        if not accepted:
            return
        self.codes.regenerate()
        self.refresh()
