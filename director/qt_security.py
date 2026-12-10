"""Σελίδες «Ασφάλεια» και «Αίθουσες» του Manager σε PySide6 (docs/ui-style.md §6).

Μόνο εμφάνιση και σύνδεση σημάτων· η λογική είναι στο `director/security.py`.
Ασφάλεια: tab «Αιτήσεις» (αλλαγές και αυτόματες εγκρίσεις) σε όλο το πλάτος και tab
«Πιστοποιητικά» με την ταυτότητα του Manager (`director/qt_maintenance.py`, §7).
Αίθουσες: οι εγγεγραμμένοι υπολογιστές, μία κάρτα ανά αίθουσα, όσες χωρούν ανά γραμμή
(απόφαση χρήστη 3/12/2026: οι υπολογιστές φεύγουν από την Ασφάλεια).
"""
from __future__ import annotations

import time
from collections.abc import Callable
from shared.room_names import room_title, short_room

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QFrame, QGraphicsDropShadowEffect, QProxyStyle, QStyle, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QMenu,
                               QMessageBox, QPushButton, QScrollArea, QSizePolicy,
                               QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from director.qt_gui import ElidedLabel, StatusDot, _repolish, fit_tab_text, px
from director.security import (KIND_CHANGE, NEW_IDENTITY, TAG_AUTO, TAG_CHANGE, TEXT_OK,
                               TEXT_OK_ALL, new_identity_action, requests_text,
                               TEXT_CHANGES_PRIMARY_ONLY, TEXT_PRIMARY_ONLY,
                               ComputerView, Decision, RequestView, RoleStatus, RoomView,
                               SecurityModel, computers_text)
from director.notices import address_label, duplicate_tooltip
from director.qt_maintenance import _Dialog, _line_edit
from shared.ui import icons, theme

PAGE_TITLE = "Ασφάλεια"
TAB_REQUESTS = "Αιτήσεις"
ROOMS_TITLE = "Αίθουσες"
TAB_CERTIFICATES = "Πιστοποιητικά"
#: Πόσο μένει τονισμένη η κάρτα μετά από κλικ στις Καταγραφές.
FOCUS_MS = 4000
NO_REQUESTS = "Δεν υπάρχουν αιτήσεις"
NO_COMPUTERS = "Δεν υπάρχουν εγγεγραμμένοι υπολογιστές"
ORDER_BUTTON = "Σειρά αιθουσών"
#: Πόσο μένει ορατό το αποτέλεσμα ενός αιτήματος που έκλεισε.
RESULT_SECONDS = 15.0


class _AllOrNothingLabel(ElidedLabel):
    """Όλο το κείμενο ή τίποτα (ποτέ «Αλλ…»)."""

    def _elide(self) -> None:
        fits = self.fontMetrics().horizontalAdvance(self.full_text) <= self.contentsRect().width()
        text = self.full_text if fits else ""
        if text != self.text():
            self.setText(text)


def _lock_note(text: str, name: str = "lockNote") -> QWidget:
    """Λουκέτο και γκρι κείμενο (Εφεδρικός: «Μόνο στον Κύριο» κ.λπ.)."""
    note = QWidget()
    row = QHBoxLayout(note)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(px(6))
    icon = QLabel()
    # Στην κεφαλίδα μικρό, όπως το κείμενο· στην κενή κάρτα 18px (απόφαση χρήστη 23/11/2026).
    size = px(theme.ICON) if name == "closedNote" else px(theme.LOCK_NOTE_ICON)
    icon.setPixmap(icons.pixmap("lock", theme.TEXT_MUTED, size, stroke_width=2.0))
    row.addWidget(icon, 0, Qt.AlignmentFlag.AlignVCenter)
    if name == "lockNote":
        # Στην κεφαλίδα δεν φαρδαίνει τη στήλη: αν δεν χωρά, μένει μόνο το λουκέτο
        # (το κείμενο στο tooltip).
        label = _AllOrNothingLabel(text)
        label.setObjectName(name)
        note.setToolTip(text)
    else:
        label = _label(text, name)
    row.addWidget(label, 1 if name == "lockNote" else 0, Qt.AlignmentFlag.AlignVCenter)
    note.label = label
    return note


def _menu_icon(name: str, color: str = theme.TEXT_MUTED):
    """Εικονίδιο στοιχείου μενού: γραμμικό 16px όπως τα κουμπιά (ui-style.md §6)."""
    return icons.icon(name, color, size=px(theme.MENU_ICON), stroke_width=1.8)


class _MenuStyle(QProxyStyle):
    """Μεγαλύτερα εικονίδια στα μενού ⋮ (το QSS icon-size δεν ισχύει για QMenu)."""

    def pixelMetric(self, metric, option=None, widget=None):
        if metric == QStyle.PixelMetric.PM_SmallIconSize:
            return px(theme.MENU_ICON)
        return super().pixelMetric(metric, option, widget)


class ActionMenu(QMenu):
    """Μενού ⋮ με ήπια εξωτερική σκιά (απόφαση χρήστη 22/11/2026).

    Η σκιά σχεδιάζεται από την εφαρμογή (διάφανο παράθυρο + QGraphicsDropShadowEffect
    μέσα στο περιθώριο MENU_SHADOW), ώστε να είναι ίδια σε Windows και Linux/Wayland·
    η σκιά του λειτουργικού απενεργοποιείται για να μη φαίνονται δύο.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("actionMenu")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(px(theme.MENU_SHADOW) * 2)
        shadow.setOffset(0, px(2))
        color = QColor(theme.TEXT)
        color.setAlpha(60)
        shadow.setColor(color)
        self.setGraphicsEffect(shadow)


def _menu_button(accessible: str, actions: list[QAction | None]) -> QToolButton:
    """Μικρό τετράγωνο κουμπί με εικονίδιο ⋮ και μενού (None = διαχωριστικό)."""
    button = QToolButton()
    button.setObjectName("rowMenu")
    button.setIcon(icons.icon("more", theme.TEXT_MUTED, size=px(16), stroke_width=3.0))
    button.setIconSize(QSize(px(16), px(16)))
    button.setFixedSize(px(26), px(26))
    button.setAccessibleName(accessible)
    button.setToolTip("Ενέργειες")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    menu = ActionMenu(button)
    style = _MenuStyle(QApplication.style().name())
    style.setParent(menu)
    menu.setStyle(style)
    for action in actions:
        if action is None:
            menu.addSeparator()
        else:
            action.setParent(menu)
            menu.addAction(action)
    button.setMenu(menu)
    return button


def _label(text: str, name: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName(name)
    return label


class RequestRow(QFrame):
    """Κάρτα του tab «Αιτήσεις» (ui-style.md §6, §10), δύο γραμμές σε όλο το πλάτος.

    Αλλαγή: ετικέτα «Αλλαγή», παλιό σε γκρι «→ νέο» έντονο, δεξιά «πριν …»· από κάτω
    «ID · λήγει …» και Έγκριση/Απόρριψη. Αυτόματη έγκριση: πράσινη ετικέτα «Εγκρίθηκε
    αυτόματα», ο υπολογιστής έντονα, δεξιά «IP · πριν …»· από κάτω πώς εγκρίθηκε με το
    όνομα Windows και «Εντάξει» δεξιά.
    """

    def __init__(self, request: RequestView, on_approve: Callable[[str], None],
                 on_deny: Callable[[str], None], on_dismiss: Callable[[str], None] | None = None,
                 parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.request = request
        self.change = request.kind == KIND_CHANGE
        self.final = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(px(14), px(10), px(14), px(11))
        layout.setSpacing(px(6))
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(px(10))
        self.result = _label("", "result")
        self.result.hide()
        self.meta = _label("", "small")
        # «πριν …» πάνω δεξιά στην κάρτα (σχόλιο χρήστη 3/12/2026).
        self.ago = _label("", "small")
        rid = request.request_id
        icon_size = QSize(px(theme.ICON), px(theme.ICON))
        # Δύο γραμμές σε όλο το πλάτος (mockup aithouses/v1 #requests): πάνω ετικέτα,
        # υπολογιστής και δεξιά «IP · πριν …»· κάτω λεπτομέρειες και δεξιά τα κουμπιά.
        self.actions = QWidget()
        actions = QHBoxLayout(self.actions)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(px(8))
        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 0, 0)
        bottom.setSpacing(px(10))
        if request.auto:
            self.tag = _label(TAG_AUTO, "requestTag")
            self.tag.setProperty("tone", "ok")
            self.title = ElidedLabel(request.title)
            self.title.setObjectName("requestTitle")
            top.addWidget(self.tag, 0, Qt.AlignmentFlag.AlignVCenter)
            top.addWidget(self.title, 1)
            top.addWidget(self.ago, 0, Qt.AlignmentFlag.AlignVCenter)
            layout.addLayout(top)
            self.reason = QLabel(request.reason())
            self.reason.setObjectName("requestReason")
            self.reason.setTextFormat(Qt.TextFormat.RichText)
            self.reason.setWordWrap(True)
            self.ok = QPushButton(TEXT_OK)
            self.ok.setObjectName("secondaryAction")
            self.ok.setCursor(Qt.CursorShape.PointingHandCursor)
            self.ok.clicked.connect(lambda: on_dismiss(rid) if on_dismiss else None)
            self.meta.hide()   # αυτόματη έγκριση: όλα στην πάνω γραμμή
            actions.addWidget(self.ok)
            bottom.addWidget(self.reason, 1, Qt.AlignmentFlag.AlignVCenter)
            bottom.addWidget(self.actions, 0, Qt.AlignmentFlag.AlignVCenter)
            layout.addLayout(bottom)
            return
        self.title = ElidedLabel(request.old_title)
        self.title.setObjectName("requestOld")
        self.tag = _label(TAG_CHANGE, "requestTag")
        arrow = QLabel("→")
        arrow.setObjectName("requestArrow")
        self.new_title = ElidedLabel(request.title)
        self.new_title.setObjectName("requestTitle")
        top.addWidget(self.tag, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addWidget(self.title)
        top.addWidget(arrow)
        top.addWidget(self.new_title, 1)
        top.addWidget(self.ago, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addWidget(self.result, 0, Qt.AlignmentFlag.AlignRight)
        layout.addLayout(top)
        self.meta.setWordWrap(True)
        self.approve = QPushButton("Έγκριση")
        self.approve.setObjectName("approve")
        self.approve.setIcon(icons.icon("check", theme.WHITE, disabled_color=theme.TEXT_MUTED,
                                        size=px(theme.ICON),
                                        stroke_width=theme.ACTION_ICON_STROKE))
        self.deny = QPushButton("Απόρριψη")
        self.deny.setObjectName("deny")
        self.deny.setIcon(icons.icon("trash", theme.LIVE, size=px(theme.ICON),
                                     stroke_width=theme.TRASH_ICON_STROKE))
        for button in (self.approve, self.deny):
            button.setIconSize(icon_size)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        actions.addWidget(self.approve)
        actions.addWidget(self.deny)
        bottom.addWidget(self.meta, 1, Qt.AlignmentFlag.AlignVCenter)
        bottom.addWidget(self.actions, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(bottom)
        self.approve.clicked.connect(lambda: on_approve(rid))
        self.deny.clicked.connect(lambda: on_deny(rid))

    def set_meta(self, now: float) -> None:
        text = self.request.meta(now)
        if text != self.meta.text():
            self.meta.setText(text)
        ago = self.request.ago(now)
        if ago != self.ago.text():
            self.ago.setText(ago)

    def show_decision(self, decision: Decision) -> None:
        self.result.setText(decision.text)
        self.result.setToolTip(decision.hint)
        self.ago.hide()   # το αποτέλεσμα παίρνει τη θέση του χρόνου
        _repolish(self.result, ok="true" if decision.ok else "false")
        self.result.show()
        if decision.final:
            self.final = True
            self.actions.hide()
            _repolish(self.title, final="true")


def _content(request: RequestView) -> tuple:
    return (request.kind, request.room, request.name, request.old_room, request.old_name,
            request.created, request.via, request.hostname, request.ip,
            request.origin_room, request.origin_name)


class ComputerRow(QWidget):
    """Υπολογιστής με εσοχή: κουκκίδα, όνομα, κατάσταση, μενού «⋮» τέρμα δεξιά."""

    def __init__(self, computer: ComputerView, page: "RoomsPage", parent=None):
        super().__init__(parent)
        self.setObjectName("computerRow")
        # Χωρίς αυτό ένα απλό QWidget δεν ζωγραφίζει φόντο από το QSS (τονισμός).
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.computer = computer
        layout = QHBoxLayout(self)
        layout.setContentsMargins(px(theme.COMPUTER_INDENT), 0, 0, 0)
        layout.setSpacing(px(9))
        self.setMinimumHeight(px(30))
        self.dot = StatusDot(theme.ROOM_DOT_OFFLINE)
        self.name = ElidedLabel(computer.name)
        self.name.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.state = _label("", "small")
        self.state.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        cid = computer.client_id
        self.actions = {
            "room": QAction(_menu_icon("move"), "Αλλαγή αίθουσας…"),
            "rename": QAction(_menu_icon("edit"), "Μετονομασία…"),
            "revoke": QAction(_menu_icon("trash", theme.LIVE), "Ανάκληση…"),
        }
        self.actions["room"].triggered.connect(lambda: page.change_room(cid))
        self.actions["rename"].triggered.connect(lambda: page.rename(cid))
        self.actions["revoke"].triggered.connect(lambda: page.revoke(cid))
        self.menu_button = _menu_button(
            f"Ενέργειες για {computer.name}",
            [self.actions["room"], self.actions["rename"], None, self.actions["revoke"]])
        self._page = page
        #: 5C3: «Νέα ταυτότητα στο <IP>…», μία ανά IP, μόνο σε διπλή ταυτότητα.
        self.identity_actions: dict[str, QAction] = {}
        self._identity_separator: QAction | None = None
        layout.addWidget(self.dot)
        # Το όνομα παίρνει τον επιπλέον χώρο· η κατάσταση στοιχίζεται δεξιά, δίπλα στο ⋮
        # (απόφαση χρήστη 22/11/2026)· το όνομα κόβεται με «…» μόνο όταν δεν χωρά.
        # Δ: κλώνος / νέα ταυτότητα· γκρι «κλώνος · DESKTOP-7F3K2» δίπλα στο όνομα.
        name_box = QHBoxLayout()
        name_box.setContentsMargins(0, 0, 0, 0)
        name_box.setSpacing(px(8))
        name_box.addWidget(self.name)
        self.clone = ElidedLabel(computer.clone_text)
        self.clone.setObjectName("cloneNote")
        self.clone.setVisible(bool(computer.clone_text))
        name_box.addWidget(self.clone, 1)
        layout.addLayout(name_box, 1)
        # 4.3C2: «⚠ Σε 2 υπολογιστές» με κόκκινο όταν η ταυτότητα χρησιμοποιείται διπλά.
        self.alert = QLabel()
        self.alert.setPixmap(icons.pixmap("alert", theme.LIVE, px(16), stroke_width=2.0))
        self.alert.setStyleSheet("background: transparent;")
        self.alert.hide()
        state_box = QHBoxLayout()
        state_box.setContentsMargins(0, 0, 0, 0)
        state_box.setSpacing(px(5))
        state_box.addWidget(self.alert, 0, Qt.AlignmentFlag.AlignVCenter)
        state_box.addWidget(self.state)
        layout.addLayout(state_box)
        layout.addWidget(self.menu_button)
        self._duplicate: tuple[tuple[str, str], ...] = ()

    def update_state(self, computer: ComputerView, now: float) -> None:
        self.computer = computer
        self.dot.set_color(theme.ROOM_DOT_ONLINE if computer.online else theme.ROOM_DOT_OFFLINE)
        text = computer.state(now)
        if self.state.text() != text:
            self.state.setText(text)
        hosts = computer.duplicate_hosts
        key = tuple((ip, hosts.get(ip, "")) for ip in computer.duplicate)
        if key != self._duplicate:
            self._duplicate = key
            duplicate = bool(computer.duplicate)
            self.alert.setVisible(duplicate)
            self.state.setStyleSheet(
                f"color: {theme.LIVE}; font-weight: 500;" if duplicate else "")
            tip = duplicate_tooltip(computer.duplicate, hosts) if duplicate else ""
            for widget in (self.state, self.alert):
                widget.setToolTip(tip)
            self._set_identity_actions(computer.duplicate, hosts)

    def _set_identity_actions(self, addresses: tuple[str, ...],
                              hosts: dict[str, str] | None = None) -> None:
        """Στο ⋮, ανάμεσα σε διαχωριστικά πάνω από την «Ανάκληση…»: «Νέα ταυτότητα στο <IP>…»
        για κάθε IP της διπλής ταυτότητας."""
        menu = self.menu_button.menu()
        for action in self.identity_actions.values():
            menu.removeAction(action)
            action.deleteLater()
        self.identity_actions = {}
        if self._identity_separator is not None:
            menu.removeAction(self._identity_separator)
            self._identity_separator = None
        if not addresses:
            return
        revoke = self.actions["revoke"]
        cid = self.computer.client_id
        for ip in addresses:
            action = QAction(_menu_icon("new_identity"),
                             new_identity_action(ip, (hosts or {}).get(ip, "")), menu)
            action.triggered.connect(lambda _checked=False, ip=ip: self._page.new_identity(cid, ip))
            menu.insertAction(revoke, action)
            self.identity_actions[ip] = action
        self._identity_separator = menu.insertSeparator(revoke)


class RoomHeader(QWidget):
    def __init__(self, room: RoomView, page: "RoomsPage | None" = None, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(px(9))
        self.setMinimumHeight(px(30))
        self.dot = StatusDot(theme.ROOM_DOT_OFFLINE)
        # Σύντομη αίθουσα της τρέχουσας χρονιάς (π.χ. «Γ1»)· το πλήρες όνομα στο tooltip.
        self.name = ElidedLabel(short_room(room.room), tooltip=room.room)
        self.name.setObjectName("roomTitle")
        # ✓ «ενημερωμένη»: ≥1 online υπολογιστής έχει την τρέχουσα έκδοση πακέτου.
        self.updated = QLabel()
        self.updated.setPixmap(icons.pixmap("check", theme.CONNECTED, px(18), stroke_width=2.8))
        self.updated.setVisible(False)
        # 4/12/2026: χωρίς «N υπολογιστές»· το ✓ δεξιά, αμέσως πριν από το ⋮.
        layout.addWidget(self.dot)
        layout.addWidget(self.name)
        layout.addStretch(1)
        layout.addWidget(self.updated)
        # Μενού αίθουσας: μετονομασία για όλους τους υπολογιστές της μαζί.
        name = room.room
        self.actions = {"rename_room": QAction(_menu_icon("edit"), "Μετονομασία αίθουσας…")}
        if page is not None:
            self.actions["rename_room"].triggered.connect(lambda: page.rename_room(name))
        self.menu_button = _menu_button(f"Ενέργειες για την αίθουσα {short_room(name)}",
                                        [self.actions["rename_room"]])
        layout.addWidget(self.menu_button)

    def update_state(self, room: RoomView, now: float) -> None:
        self.dot.set_color(theme.ROOM_DOT_ONLINE if room.online else theme.ROOM_DOT_OFFLINE)
        # Για την αίθουσα μετρά ο πιο πρόσφατος υπολογιστής της.
        self.setToolTip("Online" if room.online else f"Τελευταία σύνδεση: {room.state(now)}")
        self.updated.setVisible(room.updated)
        self.updated.setToolTip(updated_tooltip(room) if room.updated else "")


def updated_tooltip(room: RoomView) -> str:
    return f"Ενημερωμένη: {room.version} ({', '.join(room.updated_by)})"


class RoomCard(QFrame):
    """Κάρτα αίθουσας: κεφαλίδα (κουκκίδα, όνομα, «N υπολογιστές») και οι υπολογιστές."""

    def __init__(self, room: RoomView, page: "RoomsPage", parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(px(14), px(8), px(10), px(8))
        layout.setSpacing(0)
        self.header = RoomHeader(room, page)
        layout.addWidget(self.header)
        self.rows: dict[str, ComputerRow] = {}
        for computer in room.computers:
            row = ComputerRow(computer, page)
            self.rows[computer.client_id] = row
            layout.addWidget(row)


# --- 5C3: διάλογοι «Νέα ταυτότητα» και ανάκληση με κλώνους ---------------------------------
def _dialog_text(text: str, *, name: str | None = None) -> QLabel:
    label = QLabel(text)
    if name:
        label.setObjectName(name)
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.RichText)
    return label


def _esc(text: str) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class NewIdentityDialog(_Dialog):
    """«Νέα ταυτότητα στο <IP>» (mockup ``#mgr-confirm``): προσυμπληρωμένα πεδία,
    προεπιλογή «Άκυρο»."""

    def __init__(self, computer: ComputerView, ip: str, parent=None):
        hosts = computer.duplicate_hosts
        super().__init__(f"{NEW_IDENTITY} στο {address_label(ip, hosts.get(ip, ''))}", parent)
        body = self.body
        body.addWidget(_dialog_text(
            f"Ο υπολογιστής στη διεύθυνση <b>{address_label(ip, hosts.get(ip, ''), html=True)}"
            f"</b>, που τώρα συνδέεται ως "
            f"<b>{_esc(room_title(computer.room, computer.name))}</b>, θα αποσυνδεθεί, θα "
            "πάρει νέα ταυτότητα με αυτά τα στοιχεία:"))
        row = QHBoxLayout()
        row.setSpacing(px(12))
        self.room = _line_edit()
        self.room.setText(computer.room)
        self.room.setMaxLength(64)
        self.name = _line_edit()
        self.name.setText(computer.name)
        self.name.setMaxLength(64)
        for label, edit in (("Αίθουσα", self.room), ("Υπολογιστής", self.name)):
            column = QVBoxLayout()
            column.setSpacing(px(4))
            caption = QLabel(label)
            caption.setObjectName("fieldLabel")
            column.addWidget(caption)
            column.addWidget(edit)
            row.addLayout(column, 1)
        body.addLayout(row)
        body.addWidget(_dialog_text(
            "Η εντολή πηγαίνει από την ήδη πιστοποιημένη σύνδεση, οπότε η νέα ταυτότητα "
            "<b>εγκρίνεται αυτόματα</b>."))
        others = [other for other in computer.duplicate if other != ip]
        if others:
            body.addWidget(_dialog_text(
                f"Ο άλλος υπολογιστής "
                f"({_esc(', '.join(address_label(o, hosts.get(o, '')) for o in others))}) "
                "συνεχίζει κανονικά.",
                name="small"))
        self.error = _dialog_text("", name="warnText")
        self.error.hide()
        body.addWidget(self.error)
        self.cancel, self.accept_button = self.footer(NEW_IDENTITY)
        self.accept_button.setIcon(icons.icon("new_identity", theme.WHITE, size=px(theme.ICON)))
        self.accept_button.setIconSize(QSize(px(theme.ICON), px(theme.ICON)))
        self.cancel.setDefault(True)
        self.cancel.setFocus()
        self.accept_button.clicked.connect(self._accept)

    def _accept(self) -> None:
        from shared.change_request import ChangeRequestError, clean
        try:
            clean(self.room.text(), self.name.text())
        except ChangeRequestError as exc:
            self.error.setText(_esc(str(exc)))
            self.error.show()
            return
        self.accept()

    def values(self) -> tuple[str, str]:
        return self.room.text().strip(), self.name.text().strip()


class RevokeDialog(_Dialog):
    """Ανάκληση μόνο αυτού του υπολογιστή (mockup ``kodikos-egkatastasis/aitiseis #revoke``).

    Checkbox «Νέος κωδικός εγκατάστασης» τσεκαρισμένο από προεπιλογή· πλάτος 680 px.
    """

    def __init__(self, computer: ComputerView, parent=None):
        title = room_title(computer.room, computer.name)
        super().__init__(f"Ανάκληση {title}", parent)
        body = self.body
        body.addStrut(px(theme.REVOKE_DIALOG_WIDTH) - 2 * px(15))
        host = f" ({_esc(computer.hostname)})" if computer.hostname else ""
        body.addWidget(_dialog_text(
            f"Ο υπολογιστής <b>{_esc(title)}</b>{host} θα αποσυνδεθεί και δεν θα δέχεται "
            "πλέον ανακοινώσεις. Ανακαλείται μόνο αυτός ο υπολογιστής."))
        body.addWidget(_dialog_text(
            "Για να ξαναμπεί, γράψτε τον κωδικό εγκατάστασης στο παράθυρο του Client εκείνου "
            "του υπολογιστή. Θα πάρει νέα ταυτότητα και θα εγκριθεί αυτόματα."))
        self.new_code = QCheckBox()
        self.new_code.setChecked(True)
        label = _dialog_text("Νέος κωδικός εγκατάστασης")
        note = _dialog_text("Οι άλλοι εγγεγραμμένοι υπολογιστές δεν επηρεάζονται.",
                            name="small")
        row = QHBoxLayout()
        row.setSpacing(px(8))
        row.addWidget(self.new_code, 0, Qt.AlignmentFlag.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(px(2))
        texts.addWidget(label)
        texts.addWidget(note)
        row.addLayout(texts, 1)
        body.addLayout(row)
        label.mousePressEvent = lambda _event: self.new_code.toggle()
        self.cancel, self.accept_button = self.footer("Ανάκληση")
        self.accept_button.setObjectName("dangerAction")
        self.accept_button.setIcon(icons.icon("trash", theme.WHITE, size=px(theme.ICON),
                                              stroke_width=theme.TRASH_ICON_STROKE))
        self.accept_button.setIconSize(QSize(px(theme.ICON), px(theme.ICON)))
        self.accept_button.style().unpolish(self.accept_button)
        self.accept_button.style().polish(self.accept_button)
        self.cancel.setDefault(True)
        self.cancel.setFocus()
        self.accept_button.clicked.connect(self.accept)


class _ScrollPage(QWidget):
    """Κοινά των σελίδων «Ασφάλεια» και «Αίθουσες»: τονισμός από τις Καταγραφές,
    κείμενα για δοκιμές."""

    scroll: QScrollArea

    def _focus(self, widget: QWidget) -> None:
        self._set_focused(widget, True)
        # Δεμένα στη γραμμή: ακυρώνονται αν κλείσει το παράθυρο (αλλιώς σφάλμα «already
        # deleted» στο κλείσιμο, Windows 3/12/2026).
        QTimer.singleShot(0, widget, lambda: self.scroll.ensureWidgetVisible(widget, 0, px(40)))
        QTimer.singleShot(FOCUS_MS, widget, lambda: self._set_focused(widget, False))

    @staticmethod
    def _set_focused(widget: QWidget, focused: bool) -> None:
        try:
            widget.setProperty("focused", "true" if focused else "false")
            widget.style().unpolish(widget)
            widget.style().polish(widget)
        except RuntimeError:        # η κάρτα έφυγε στο μεταξύ (Εντάξει, ανανέωση)
            pass

    @staticmethod
    def _make_scroll(body: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        return scroll

    def visible_texts(self) -> list[str]:
        """Όλα τα κείμενα της σελίδας (για δοκιμές: ο κωδικός δεν εμφανίζεται ποτέ)."""
        texts = []
        for widget in self.findChildren(QWidget):
            for getter in ("text", "toolTip", "placeholderText"):
                value = getattr(widget, getter, None)
                if callable(value):
                    try:
                        texts.append(str(value()))
                    except TypeError:
                        pass
        return texts


class SecurityPage(_ScrollPage):
    """Σελίδα «Ασφάλεια». `refresh()` καλείται από το παράθυρο όσο είναι ορατή.

    Tab «Αιτήσεις» σε όλο το πλάτος (οι υπολογιστές είναι στη σελίδα «Αίθουσες»,
    απόφαση χρήστη 3/12/2026) και tab «Πιστοποιητικά».
    """

    def __init__(self, model: SecurityModel, *, clock: Callable[[], float] = time.time,
                 identity: Callable[[], object] | None = None,
                 role_card: QWidget | None = None,
                 dialog_hook: Callable[[QDialog], bool] | None = None, parent=None,
                 **_rooms_options):
        super().__init__(parent)
        # Κύριος/Εφεδρικός (set_role): στον Εφεδρικό κλειστές εγγραφές.
        self.role: RoleStatus | None = None
        self.locked = False
        self.closed_reason: str | None = None
        self.role_card = role_card
        #: Καλείται σε αλλαγή tab (το παράθυρο κρύβει τότε το κουμπί της κόκκινης μπάρας).
        self.tab_changed: Callable[[], None] | None = None
        #: Δ: κάρτα «Κωδικός εγκατάστασης» (Πιστοποιητικά)· ανανεώνεται μετά από ανάκληση
        #: με νέο κωδικό.
        self.code_card = None
        self.code_changed: Callable[[], None] | None = None
        self.model = model
        self.clock = clock
        self.request_rows: dict[str, RequestRow] = {}
        self.finished: dict[str, float] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(px(theme.CARD_SPACING))

        tabs = QHBoxLayout()
        tabs.setSpacing(px(6))
        self.tab_requests = QPushButton(TAB_REQUESTS)
        self.tab_certificates = QPushButton(TAB_CERTIFICATES)
        for tab in (self.tab_requests, self.tab_certificates):
            tab.setObjectName("tab")
            tab.setCheckable(True)
            fit_tab_text(tab)
            tabs.addWidget(tab)
        tabs.addStretch(1)
        self.tab_requests.setChecked(True)
        self.tab_requests.clicked.connect(lambda: self.show_tab(TAB_REQUESTS))
        self.tab_certificates.clicked.connect(lambda: self.show_tab(TAB_CERTIFICATES))
        self.certificates = None
        if identity is None:
            self.tab_certificates.setEnabled(False)
            self.tab_certificates.setToolTip("Δεν είναι διαθέσιμο")
        for tab in (self.tab_requests, self.tab_certificates):
            if tab.isEnabled():
                tab.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addLayout(tabs)

        body = QWidget()
        body.setObjectName("securityBody")
        body_layout = QVBoxLayout(body)
        # Κενό ανάμεσα στις κάρτες και τη γραμμή κύλισης (απόφαση χρήστη 22/11/2026).
        body_layout.setContentsMargins(0, 0, px(theme.SCROLL_GAP), 0)
        self._build_requests_section()
        body_layout.addWidget(self.requests_section)
        self.scroll = self._make_scroll(body)
        # Tab «Πιστοποιητικά»: μόνο η ταυτότητα του Manager (ui-style.md §7).
        self.tab_pages = QStackedWidget()
        self.tab_pages.addWidget(self.scroll)
        if identity is not None:
            from director.qt_maintenance import CertificatesPanel
            extra = role_card
            codes = getattr(model.enrollment, "codes", None)
            if codes is not None:
                from director.qt_install_code import InstallCodeCard
                self.code_card = InstallCodeCard(codes, clock=clock, dialog_hook=dialog_hook)
                self.code_changed = self.code_card.refresh
                # Ταυτότητα, κωδικός εγκατάστασης, ρόλος (mockup kodikos-egkatastasis #certs).
                extra = QWidget()
                stack = QVBoxLayout(extra)
                stack.setContentsMargins(0, 0, 0, 0)
                stack.setSpacing(px(theme.CARD_SPACING))
                stack.addWidget(self.code_card)
                if role_card is not None:
                    stack.addWidget(role_card)
            self.certificates = CertificatesPanel(identity, extra=extra)
            self.tab_pages.addWidget(self.certificates)
        layout.addWidget(self.tab_pages, 1)

    def focus_request(self, ref: str) -> bool:
        """Από τις Καταγραφές: τονίζει την κάρτα ``ref`` στις «Αιτήσεις», αν υπάρχει ακόμη."""
        self.show_tab(TAB_REQUESTS)
        widget = self.request_rows.get(ref)
        if widget is None:
            return False
        self._focus(widget)
        return True

    def show_tab(self, name: str) -> None:
        certificates = name == TAB_CERTIFICATES and self.certificates is not None
        self.tab_requests.setChecked(not certificates)
        self.tab_certificates.setChecked(certificates)
        self.tab_pages.setCurrentIndex(1 if certificates else 0)
        if certificates:
            self.certificates.refresh()
            if self.code_card is not None:
                self.code_card.refresh()
        else:
            self.refresh()
        if self.tab_changed is not None:
            self.tab_changed()

    @property
    def current_tab(self) -> str:
        return TAB_CERTIFICATES if self.tab_pages.currentIndex() == 1 else TAB_REQUESTS

    # --- κατασκευή ---------------------------------------------------------
    def _build_requests_section(self) -> None:
        self.requests_section = QWidget()
        layout = QVBoxLayout(self.requests_section)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(px(theme.REQUEST_CARD_SPACING))
        # Χωρίς τίτλο (το tab λέει «Αιτήσεις»): δεξιά πλήθος, λουκέτο, «Εντάξει σε όλες»
        # (mockup aithouses/v1 #requests).
        head = QWidget()
        row = QHBoxLayout(head)
        row.setContentsMargins(px(2), 0, px(2), 0)
        row.setSpacing(px(10))
        row.addStretch(1)
        self.requests_lock = _lock_note(TEXT_PRIMARY_ONLY)
        self.requests_lock.hide()
        row.addWidget(self.requests_lock, 0, Qt.AlignmentFlag.AlignVCenter)
        self.request_count = _label("", "sectionCount")
        row.addWidget(self.request_count, 0, Qt.AlignmentFlag.AlignVCenter)
        # Δ: «Εντάξει σε όλες» για τις κάρτες «Εγκρίθηκε αυτόματα» (απόφαση 2/12/2026).
        self.dismiss_all_button = QPushButton(TEXT_OK_ALL)
        self.dismiss_all_button.setObjectName("pillSmall")
        self.dismiss_all_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dismiss_all_button.clicked.connect(self.dismiss_all)
        self.dismiss_all_button.hide()
        row.addWidget(self.dismiss_all_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.requests_head = head
        layout.addWidget(head)
        # Εφεδρικός (ή χωρίς εξυπηρέτηση): μία κάρτα με λουκέτο αντί για αιτήματα.
        self.closed_card = QFrame()
        self.closed_card.setObjectName("card")
        closed = QHBoxLayout(self.closed_card)
        closed.setContentsMargins(px(14), px(14), px(14), px(14))
        self.closed_note = _lock_note("", "closedNote")
        closed.addStretch(1)
        closed.addWidget(self.closed_note)
        closed.addStretch(1)
        self.closed_card.hide()
        layout.addWidget(self.closed_card)
        # Οι εγγραφές είναι πάντα ανοιχτές· κείμενο μόνο αν η θύρα δεν άνοιξε.
        self.port_notice = _label("", "result")
        self.port_notice.setWordWrap(True)
        self.port_notice.hide()
        layout.addWidget(self.port_notice)
        self.no_requests = QFrame()
        self.no_requests.setObjectName("card")
        empty = QHBoxLayout(self.no_requests)
        empty.setContentsMargins(px(14), px(14), px(14), px(14))
        empty.addWidget(_label(NO_REQUESTS, "muted"), 0, Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.no_requests)
        self.requests_box = QWidget()
        self.requests_layout = QVBoxLayout(self.requests_box)
        self.requests_layout.setContentsMargins(0, 0, 0, 0)
        self.requests_layout.setSpacing(px(theme.REQUEST_CARD_SPACING))
        layout.addWidget(self.requests_box)
        layout.addStretch(1)

    # --- ενέργειες ---------------------------------------------------------
    def approve(self, request_id: str) -> None:
        row = self.request_rows.get(request_id)
        if row is None or row.final:
            return
        decision = self.model.approve_change(request_id)
        row.show_decision(decision)
        if decision.final:
            self.finished[request_id] = self.clock()
        self.refresh()

    def deny(self, request_id: str) -> None:
        row = self.request_rows.get(request_id)
        if row is None or row.final:
            return
        decision = self.model.deny_change(request_id)
        row.show_decision(decision)
        self.finished[request_id] = self.clock()
        self.refresh()

    def dismiss(self, record_id: str) -> None:
        """«Εντάξει» σε κάρτα «Εγκρίθηκε αυτόματα»: φεύγει αμέσως."""
        self.model.dismiss(record_id)
        self.refresh()

    def dismiss_all(self) -> None:
        self.model.dismiss_all()
        self.refresh()

    # --- Κύριος / Εφεδρικός -------------------------------------------------
    def set_role(self, status: RoleStatus) -> None:
        """Από το παράθυρο σε κάθε ανανέωση ρόλου (φθηνό αν δεν άλλαξε κάτι)."""
        self.role = status
        if self.role_card is not None:
            self.role_card.update_status(status)
        if self.code_card is not None:
            self.code_card.set_primary(status.primary)
        locked = not status.primary
        closed = status.enrollment_closed
        if (locked, closed) == (self.locked, self.closed_reason):
            return
        self.locked, self.closed_reason = locked, closed
        self.requests_lock.setVisible(locked)
        self.closed_note.label.setText(closed or "")
        self.closed_card.setVisible(closed is not None)
        self.requests_box.setVisible(closed is None)
        self.request_count.setVisible(closed is None)
        if closed is not None:
            self.no_requests.hide()
            self.port_notice.hide()
        self.refresh()

    # --- ανανέωση ----------------------------------------------------------
    def refresh(self) -> None:
        if self.current_tab == TAB_CERTIFICATES:
            return  # η ταυτότητα διαβάζεται όταν ανοίγει το tab, όχι κάθε δευτερόλεπτο
        now = self.clock()
        if self.closed_reason is None:
            notice = self.model.port_notice()
            self.port_notice.setText(notice or "")
            self.port_notice.setVisible(bool(notice))
        self._refresh_requests(now)

    def _refresh_requests(self, now: float) -> None:
        requests = self.model.requests()
        self.request_count.setText(requests_text(len(requests)))
        self.dismiss_all_button.setVisible(
            self.closed_reason is None and sum(r.auto for r in requests) > 1)
        wanted = [r.request_id for r in requests]
        # Τα αιτήματα που απαντήθηκαν μένουν λίγο ορατά με το αποτέλεσμα.
        for rid, at in list(self.finished.items()):
            if now - at > RESULT_SECONDS or rid not in self.request_rows:
                del self.finished[rid]
        keep = wanted + [rid for rid in self.request_rows
                         if rid in self.finished and rid not in wanted]
        views = {r.request_id: r for r in requests}
        # 5C2: νέο αίτημα αλλαγής του ίδιου υπολογιστή (άλλες τιμές) → νέα κάρτα.
        replaced = [rid for rid, row in self.request_rows.items()
                    if not row.final and rid in views and _content(views[rid]) != _content(row.request)]
        for rid in replaced:
            self.request_rows.pop(rid).deleteLater()
        for rid, row in self.request_rows.items():
            if rid in views and not row.final:
                row.request = views[rid]   # π.χ. online/εκτός σύνδεσης στη γραμμή ID
        if keep != list(self.request_rows):
            old = self.request_rows
            self.request_rows = {}
            while self.requests_layout.count():
                self.requests_layout.takeAt(0)
            for rid in keep:
                row = old.pop(rid, None) or RequestRow(views[rid], self.approve, self.deny,
                                                       self.dismiss)
                self.requests_layout.addWidget(row)
                self.request_rows[rid] = row
            for row in old.values():
                row.deleteLater()
        for row in self.request_rows.values():
            row.set_meta(now)
        self.no_requests.setVisible(not self.request_rows and self.closed_reason is None)


class RoomsPage(_ScrollPage):
    """Σελίδα «Αίθουσες»: οι εγγεγραμμένοι υπολογιστές, μία κάρτα ανά αίθουσα, όσες
    χωρούν ανά γραμμή (απόφαση χρήστη 3/12/2026, mockup aithouses/v1).

    Οι διάλογοι είναι αντικαταστάσιμοι (`ask_text`, `confirm`, `warn`, `dialog_hook`)
    για δοκιμές χωρίς χρήστη.
    """

    def __init__(self, model: SecurityModel, *, clock: Callable[[], float] = time.time,
                 ask_text: Callable[[str, str, str], str | None] | None = None,
                 confirm: Callable[[str, str, str], bool] | None = None,
                 warn: Callable[[str], None] | None = None,
                 dialog_hook: Callable[[QDialog], bool] | None = None, parent=None,
                 room_order_store=None, **_security_options):
        super().__init__(parent)
        self.model = model
        self.clock = clock
        self.locked = False
        self.ask_text = ask_text or self._ask_text
        self.confirm = confirm or self._confirm
        self.warn = warn or self._warn
        #: 5C3: στις δοκιμές αντί για exec() των διαλόγων (όπως στη «Συντήρηση»).
        self.dialog_hook = dialog_hook
        #: Ανανέωση της κάρτας «Κωδικός εγκατάστασης» μετά από ανάκληση με νέο κωδικό.
        self.code_changed: Callable[[], None] | None = None
        #: (παλιό, νέο) μετά από μετονομασία/συγχώνευση αίθουσας: τα σενάρια ακολουθούν
        #: (director.scenarios.ScenarioStore.rename_room).
        self.room_renamed: Callable[[str, str], object] | None = None
        self.computer_rows: dict[str, ComputerRow] = {}
        self.room_headers: dict[str, RoomHeader] = {}
        self.room_cards: dict[str, RoomCard] = {}
        self._rooms_key: tuple | None = None
        self.room_columns = 0
        self._room_order: tuple | None = None
        self._relayout_pending = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(px(theme.CARD_SPACING))
        # Δεξιά «N υπολογιστές · M αίθουσες · K online» και, στον Εφεδρικό, λουκέτο.
        head = QWidget()
        row = QHBoxLayout(head)
        row.setContentsMargins(px(2), 0, px(2 + theme.SCROLL_GAP + theme.SCROLLBAR), 0)
        row.setSpacing(px(10))
        row.addStretch(1)
        self.computers_lock = _lock_note(TEXT_CHANGES_PRIMARY_ONLY)
        self.computers_lock.hide()
        self.totals = _label("", "sectionCount")
        row.addWidget(self.totals, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.computers_lock, 0, Qt.AlignmentFlag.AlignVCenter)
        # «Σειρά αιθουσών» δεξιά από τα σύνολα (mockup seira-aithouson v1)· όχι στον Εφεδρικό.
        self.order_button = QPushButton(ORDER_BUTTON)
        self.order_button.setObjectName("pill")
        self.order_button.setIcon(icons.icon("sort", theme.TEXT, size=px(theme.ICON),
                                             stroke_width=1.8))
        self.order_button.setIconSize(QSize(px(theme.ICON), px(theme.ICON)))
        self.order_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.order_button.clicked.connect(self.open_order)
        self.order_button.hide()
        row.addWidget(self.order_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.computers_head = head
        layout.addWidget(head)
        body = QWidget()
        body.setObjectName("roomsBody")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, px(theme.SCROLL_GAP), 0)
        body_layout.setSpacing(px(theme.CARD_SPACING))
        self.no_computers = QFrame()
        self.no_computers.setObjectName("card")
        empty = QHBoxLayout(self.no_computers)
        empty.setContentsMargins(px(14), px(14), px(14), px(14))
        empty.addWidget(_label(NO_COMPUTERS, "muted"), 0, Qt.AlignmentFlag.AlignCenter)
        body_layout.addWidget(self.no_computers)
        grid = QWidget()
        grid.setObjectName("roomsGrid")
        self.room_grid = QGridLayout(grid)
        self.room_grid.setContentsMargins(0, 0, 0, 0)
        self.room_grid.setSpacing(px(theme.CARD_SPACING))
        body_layout.addWidget(grid)
        body_layout.addStretch(1)
        self.scroll = self._make_scroll(body)
        layout.addWidget(self.scroll, 1)
        from director.qt_room_order import RoomOrderView
        self.order_view = RoomOrderView(self.model.rooms, store=room_order_store,
                                        on_close=self.close_order)
        self.order_view.hide()
        layout.addWidget(self.order_view, 1)

    # --- σειρά αιθουσών -----------------------------------------------------
    @property
    def ordering(self) -> bool:
        return not self.order_view.isHidden()

    def open_order(self) -> None:
        """Λειτουργία σειράς: οι κάρτες γίνονται γραμμές σε μία στήλη."""
        if self.locked or self.ordering:
            return
        self.order_view.open()
        self.computers_head.hide()
        self.scroll.hide()
        self.order_view.show()

    def close_order(self, saved: bool = False) -> None:
        self.order_view.hide()
        self.computers_head.show()
        self.scroll.show()
        self.refresh()

    def focus_computer(self, client_id: str) -> bool:
        """Από τις Καταγραφές: τονίζει τον υπολογιστή στην κάρτα της αίθουσάς του."""
        if self.ordering:
            # Η σειρά δεν έχει αποθηκευτεί· μένει ανοιχτή, ο τονισμός δεν γίνεται.
            return False
        self.refresh()
        widget = self.computer_rows.get(client_id)
        if widget is None:
            return False
        self._focus(widget)
        return True

    # --- διάταξη ------------------------------------------------------------
    def _available_width(self) -> int:
        return max(0, self.width() - px(theme.SCROLLBAR) - px(theme.SCROLL_GAP) - px(6))

    def _room_card_minimum(self) -> int:
        widths = [card.minimumSizeHint().width() for card in self.room_cards.values()]
        return max([px(theme.ROOM_CARD_MIN), *widths])

    def _place_room_cards(self, width: int) -> None:
        """Κάρτες αιθουσών σε γραμμές (σειρά αιθουσών), όσες χωρούν με ελάχιστο ROOM_CARD_MIN."""
        spacing = self.room_grid.horizontalSpacing()
        columns = max(1, (width + spacing) // (self._room_card_minimum() + spacing))
        order = (columns, tuple(self.room_cards))   # ήδη στη σειρά αιθουσών (model.rooms)
        if order == self._room_order:
            return
        self._room_order = order
        self.room_columns = columns
        for card in self.room_cards.values():
            self.room_grid.removeWidget(card)
        for index, card in enumerate(self.room_cards.values()):
            self.room_grid.addWidget(card, index // columns, index % columns,
                                     Qt.AlignmentFlag.AlignTop)
        for column in range(max(columns, self.room_grid.columnCount())):
            self.room_grid.setColumnStretch(column, 1 if column < columns else 0)

    def _relayout(self) -> None:
        self._place_room_cards(self._available_width())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # Στον επόμενο κύκλο γεγονότων, όχι μέσα στο setGeometry του layout
        # (ίδιο πρόβλημα με την Κεντρική: αλλαγή θέσεων grid κατά το resize).
        if not self._relayout_pending:
            self._relayout_pending = True
            # Με το self ως context: ακυρώνεται αν η σελίδα καταστραφεί πριν τρέξει.
            QTimer.singleShot(0, self, self._run_relayout)

    def _run_relayout(self) -> None:
        self._relayout_pending = False
        self._relayout()

    # --- ενέργειες ---------------------------------------------------------
    def _computer(self, client_id: str) -> ComputerView | None:
        row = self.computer_rows.get(client_id)
        return None if row is None else row.computer

    def change_room(self, client_id: str) -> None:
        computer = self._computer(client_id)
        if computer is None:
            return
        room = self.ask_text("Αλλαγή αίθουσας", f"Νέα αίθουσα για «{computer.name}»:",
                             computer.room)
        if room is None or room.strip() == computer.room:
            return
        self._apply(lambda: self.model.change_room(client_id, room))

    def rename(self, client_id: str) -> None:
        computer = self._computer(client_id)
        if computer is None:
            return
        name = self.ask_text("Μετονομασία", f"Νέο όνομα για «{computer.name}» ({short_room(computer.room)}):",
                             computer.name)
        if name is None or name.strip() == computer.name:
            return
        self._apply(lambda: self.model.rename(client_id, name))

    def rename_room(self, room: str) -> None:
        """Νέο όνομα για όλους τους υπολογιστές της αίθουσας. Αν υπάρχει ήδη αίθουσα
        με αυτό το όνομα, ζητείται επιβεβαίωση και οι υπολογιστές μεταφέρονται εκεί."""
        rooms = {view.room: view for view in self.model.rooms()}
        current = rooms.get(room)
        if current is None:
            return
        new = self.ask_text("Μετονομασία αίθουσας",
                            f"Νέο όνομα για την αίθουσα «{room}» "
                            f"({computers_text(len(current.computers))}):", room)
        if new is None or new.strip() == room:
            return
        new = new.strip()
        if new in rooms:
            question = (f"Η αίθουσα «{new}» υπάρχει ήδη.\n\n"
                        f"Να μεταφερθούν εκεί και οι {computers_text(len(current.computers))} "
                        f"της «{room}»; Οι δύο αίθουσες γίνονται μία.")
            if not self.confirm("Συγχώνευση αιθουσών", question, "Συγχώνευση"):
                return

        def apply() -> None:
            for computer in current.computers:
                self.model.change_room(computer.client_id, new)
            # Η αίθουσα κρατά τη θέση της στη σειρά (συγχώνευση: τη θέση της αίθουσας-στόχου).
            store = self.order_view.store
            if store is not None:
                store.rename(room, new)
            if self.room_renamed is not None:
                self.room_renamed(room, new)
        self._apply(apply)

    def revoke(self, client_id: str) -> None:
        """Ανάκληση μόνο αυτού του υπολογιστή· προαιρετικά και νέος κωδικός εγκατάστασης."""
        computer = self._computer(client_id)
        if computer is None:
            return
        dialog = RevokeDialog(computer, self)
        if not self._show(dialog):
            return
        new_code = dialog.new_code.isChecked()
        self._apply(lambda: self.model.revoke(client_id, new_code=new_code))
        if new_code and self.code_changed is not None:
            self.code_changed()

    def new_identity(self, client_id: str, ip: str) -> None:
        """5C3: «Νέα ταυτότητα στο <IP>…» από το ⋮ (μόνο σε διπλή ταυτότητα)."""
        computer = self._computer(client_id)
        if computer is None:
            return
        dialog = NewIdentityDialog(computer, ip, self)
        if not self._show(dialog):
            return
        room, name = dialog.values()
        self._apply(lambda: self.model.new_identity(client_id, ip, room, name))

    def _show(self, dialog) -> bool:
        if self.dialog_hook is not None:
            return bool(self.dialog_hook(dialog))
        return dialog.exec() == QDialog.DialogCode.Accepted

    def _apply(self, action: Callable[[], object]) -> None:
        try:
            action()
        except ValueError as exc:
            self.warn(str(exc))
        self.refresh()

    # --- διάλογοι ----------------------------------------------------------
    def _ask_text(self, title: str, label: str, value: str) -> str | None:
        text, ok = QInputDialog.getText(self, title, label, QLineEdit.EchoMode.Normal, value)
        return text if ok else None

    def _confirm(self, title: str, text: str, action: str) -> bool:
        box = QMessageBox(QMessageBox.Icon.Warning, title, text,
                          QMessageBox.StandardButton.Cancel, self)
        accept = box.addButton(action, QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        return box.clickedButton() is accept

    def _warn(self, text: str) -> None:
        QMessageBox.warning(self, ROOMS_TITLE, text)

    # --- Κύριος / Εφεδρικός -------------------------------------------------
    def set_role(self, status: RoleStatus) -> None:
        locked = not status.primary
        if locked == self.locked:
            return
        self.locked = locked
        self.computers_lock.setVisible(locked)
        if locked and self.ordering:
            self.close_order(False)
        self._apply_lock()

    def _apply_lock(self) -> None:
        """Στον Εφεδρικό κανένα μενού ⋮ σε υπολογιστές και αίθουσες (απόφαση 23/11/2026)."""
        for widget in [*self.computer_rows.values(), *self.room_headers.values()]:
            widget.menu_button.setVisible(not self.locked)

    # --- ανανέωση ----------------------------------------------------------
    def refresh(self) -> None:
        now = self.clock()
        rooms = self.model.rooms()
        key = tuple((room.room, tuple((c.client_id, c.name, c.clone_text)
                                      for c in room.computers))
                    for room in rooms)
        if key != self._rooms_key:
            self._rooms_key = key
            for card in self.room_cards.values():
                self.room_grid.removeWidget(card)
                card.hide()     # αλλιώς φαίνεται μέχρι το deleteLater (αλλαγή σειράς)
                card.deleteLater()
            self.room_cards, self.room_headers, self.computer_rows = {}, {}, {}
            for room in rooms:
                card = RoomCard(room, self)
                self.room_cards[room.room] = card
                self.room_headers[room.room] = card.header
                self.computer_rows.update(card.rows)
            self._room_order = None
            self._apply_lock()
        for room in rooms:
            self.room_headers[room.room].update_state(room, now)
            for computer in room.computers:
                self.computer_rows[computer.client_id].update_state(computer, now)
        self.totals.setText(self.model.totals(rooms) if rooms else "")
        self.no_computers.setVisible(not rooms)
        self.order_button.setVisible(bool(rooms) and not self.locked)
        if self.ordering:
            self.order_view.refresh()
        self._relayout()
