"""Ρόλοι εκπαιδευτικών στο Qt (docs/anafores.md §3α, ui-style.md §15β).

Mockup: project files roloi/v1 (εγκρίθηκε 19/12/2026).

- :func:`roles_cell`: η στήλη «Τμήμα · Ρόλοι» (pill τμήματος, ετικέτες ρόλων, «+N»).
- :class:`RoleFilter`: το φίλτρο «Όλοι οι ρόλοι ▾» της καρτέλας Εκπαιδευτικοί.
- :class:`RolesCard`: η κάρτα «Ρόλοι εκπαιδευτικών» στη Μηνύματα → Ρυθμίσεις.
- :class:`RolesDialog`: «Διαχείριση ρόλων…» (νέος, μετονομασία, διαγραφή).
"""
from __future__ import annotations

from html import escape
from typing import Callable

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import (QCheckBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from director.messages_store import MessagesError
from director.qt_gui import ElidedLabel, px
from director.qt_maintenance import _Dialog, _button, _label, _line_edit
from director.qt_security import ActionMenu, _menu_button, _menu_icon
from director.qt_text import FlowLayout
from director.teacher_roles import SECTION_HEAD, SECTION_HEADS, Role, TeacherRoles
from shared.ui import icons, theme

CARD_TITLE = "Ρόλοι εκπαιδευτικών"
MANAGE_TEXT = "Διαχείριση ρόλων…"
NEW_ROLE_TEXT = "Νέος ρόλος"
ALL_TEXT = "Όλοι οι ρόλοι"
ALL_ITEM = "Όλοι"
FIELD_ROLES = "Ρόλοι"
SECTION_HINT = "Υπεύθυνος τμήματος {}: από το πεδίο «Τμήμα»."
FROM_SECTION = "από το «Τμήμα» · {}"
DELETE_NOTE = "Η διαγραφή ρόλου τον αφαιρεί από τους εκπαιδευτικούς που τον έχουν."
NO_SECTION = "—"
#: Φίλτρο «Υπεύθυνοι τμήματος» (όσοι έχουν τμήμα).
FILTER_SECTION = "__section__"
#: Χαρακτήρες ρόλων που χωρούν στη στήλη πριν από το «+N» (mockup roloi v1).
CHIP_BUDGET = 22
CHIP_BUDGET_WITH_SECTION = 16
GRID_COLUMNS = 3


def count_text(count: int) -> str:
    return f"{count} εκπαιδευτικ{'ός' if count == 1 else 'οί'}"


def _pill(text: str, name: str) -> QLabel:
    label = _label(text, name)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return label


def visible_roles(names: list[str], budget: int) -> int:
    """Πόσοι ρόλοι φαίνονται πριν από το «+N» (πάντα τουλάχιστον ένας)."""
    shown, used = 0, 0
    for name in names:
        if shown and used + len(name) > budget:
            break
        shown += 1
        used += len(name) + 3
    return shown


def roles_cell(section: str, names: list[str], *, new: list[str] = ()) -> QWidget:
    """Pill τμήματος και ετικέτες ρόλων· όσοι δεν χωρούν γίνονται «+N» (tooltip).
    ``new``: ρόλοι που προστίθενται (πράσινοι «+ Ρόλος», στην προεπισκόπηση εισαγωγής)."""
    box = QWidget()
    row = QHBoxLayout(box)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(px(6))
    box.pills = []
    #: Το pill τμήματος ή η παύλα «—» (κρυφή όταν υπάρχουν ρόλοι).
    box.section = None
    if section:
        pill = _pill(section, "sectionPill")
        pill.setMinimumWidth(px(44))
        row.addWidget(pill, 0, Qt.AlignmentFlag.AlignVCenter)
        box.section = pill
    budget = CHIP_BUDGET_WITH_SECTION if section else CHIP_BUDGET
    shown = visible_roles(names, budget) if not new else len(names)
    for name in names[:shown]:
        pill = _pill(name, "rolePill")
        box.pills.append(pill)
        row.addWidget(pill, 0, Qt.AlignmentFlag.AlignVCenter)
    rest = names[shown:]
    box.more = None
    if rest:
        box.more = _pill(f"+{len(rest)}", "roleMore")
        box.more.setToolTip(", ".join(rest))
        row.addWidget(box.more, 0, Qt.AlignmentFlag.AlignVCenter)
    for name in new:
        pill = _pill(f"+ {name}", "roleNew")
        box.pills.append(pill)
        row.addWidget(pill, 0, Qt.AlignmentFlag.AlignVCenter)
    if not section:
        box.section = _label(NO_SECTION, "sectionNone")
        if names or new:
            box.section.setParent(box)
            box.section.hide()
        else:
            row.addWidget(box.section, 0, Qt.AlignmentFlag.AlignVCenter)
    row.addStretch(1)
    box.setToolTip(", ".join(([f"{SECTION_HEAD} {section}"] if section else []) + list(names)))
    return box


# --- φίλτρο ---------------------------------------------------------------------------
class RoleFilter(QPushButton):
    """«Όλοι οι ρόλοι ▾»: Όλοι, Υπεύθυνοι τμήματος, και κάθε ρόλος με το πλήθος του.
    Με επιλεγμένο ρόλο γίνεται μπλε και το ✕ καθαρίζει το φίλτρο."""

    def __init__(self, on_change: Callable[[str | None], None], parent=None):
        super().__init__(ALL_TEXT, parent)
        self.setObjectName("roleFilter")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(px(theme.ROLE_FILTER_WIDTH))
        self.setFixedHeight(px(theme.FIELD_HEIGHT))
        self.setAccessibleName("Φίλτρο ρόλων")
        self.on_change = on_change
        self.value: str | None = None
        self.names: dict[str, str] = {}
        self.menu = ActionMenu(self)
        self.actions_by_key: dict[str | None, QAction] = {}
        self.clear_action = None
        self.setMenu(self.menu)
        self._paint()

    def set_options(self, roles: list[Role], counts: dict[str, int], total: int,
                    heads: int) -> None:
        """Ξαναγεμίζει το μενού· ρόλος που σβήστηκε καθαρίζει το φίλτρο."""
        self.names = {role.id: role.name for role in roles}
        if self.value not in (None, FILTER_SECTION) and self.value not in self.names:
            self.value = None
        self.menu.clear()
        group = QActionGroup(self.menu)
        group.setExclusive(True)
        self.actions_by_key = {}

        def add(key: str | None, text: str, count: int) -> None:
            action = QAction(f"{text}\t{count}", self.menu)
            action.setCheckable(True)
            action.setChecked(key == self.value)
            action.setEnabled(count > 0 or key is None or key == self.value)
            action.triggered.connect(lambda _=False, key=key: self.choose(key))
            group.addAction(action)
            self.menu.addAction(action)
            self.actions_by_key[key] = action

        add(None, ALL_ITEM, total)
        add(FILTER_SECTION, SECTION_HEADS, heads)
        self.menu.addSeparator()
        for role in roles:
            add(role.id, role.name, counts.get(role.id, 0))
        self._paint()

    def choose(self, key: str | None) -> None:
        self.value = key
        self._paint()
        self.on_change(key)

    def label(self) -> str:
        if self.value is None:
            return ALL_TEXT
        if self.value == FILTER_SECTION:
            return SECTION_HEADS
        return self.names.get(self.value, ALL_TEXT)

    def _paint(self) -> None:
        on = self.value is not None
        self.setText(self.label())
        self.setIcon(icons.icon("filter", theme.PRIMARY if on else theme.TEXT,
                                size=px(theme.ICON), stroke_width=1.8))
        self.setIconSize(QSize(px(theme.ICON), px(theme.ICON)))
        self.setProperty("set", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)
        self.setToolTip("Καθαρισμός φίλτρου (✕)" if on else "")

    def mousePressEvent(self, event):   # noqa: N802 (Qt)
        # Με ενεργό φίλτρο, κλικ στο δεξί άκρο (✕) το καθαρίζει χωρίς να ανοίξει το μενού.
        if self.value is not None and event.position().x() >= self.width() - px(30):
            self.choose(None)
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, _event):   # noqa: N802 (Qt)
        # Πλαίσιο από το QSS· εικονίδιο, κείμενο και ▾/✕ σχεδιάζονται εδώ, ώστε να μένουν
        # αριστερά με σταθερό περιθώριο (το text-align του QPushButton αγνοεί το padding).
        from PySide6.QtGui import QPainter
        from PySide6.QtWidgets import QStyle, QStyleOptionButton
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ""
        option.icon = self.icon().__class__()
        option.features &= ~QStyleOptionButton.ButtonFeature.HasMenu
        painter = QPainter(self)
        self.style().drawControl(QStyle.ControlElement.CE_PushButton, option, painter, self)
        on = self.value is not None
        color = theme.PRIMARY if on else theme.TEXT
        icon_size = px(theme.ICON)
        left = px(12)
        painter.drawPixmap(left, (self.height() - icon_size) // 2,
                           icons.pixmap("filter", color, icon_size))
        end = px(16)
        painter.drawPixmap(self.width() - px(10) - end, (self.height() - end) // 2,
                           icons.pixmap("close" if on else "chevron_down",
                                        theme.PRIMARY if on else theme.TEXT_MUTED, end))
        from PySide6.QtGui import QColor
        painter.setPen(QColor(color))
        painter.setFont(self.font())
        text_left = left + icon_size + px(8)
        rect = self.rect().adjusted(text_left, 0, -(px(10) + end + px(8)), 0)
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight,
                                             rect.width())
        painter.drawText(rect, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                         text)
        painter.end()

    def sizeHint(self):   # noqa: N802 (Qt)
        hint = super().sizeHint()
        width = (px(12) + px(theme.ICON) + px(8) + self.fontMetrics().horizontalAdvance(
            self.text()) + px(8) + px(16) + px(10))
        return QSize(max(width, px(theme.ROLE_FILTER_WIDTH)), hint.height())


# --- διάλογος εκπαιδευτικού: κουτάκια ρόλων --------------------------------------------
class RoleChecks(QWidget):
    """Πλέγμα 3 στηλών με ένα κουτάκι ανά ρόλο (διάλογοι «Νέος» / «Επεξεργασία»)."""

    def __init__(self, roles: list[Role], selected=(), parent=None):
        super().__init__(parent)
        grid = QGridLayout(self)
        grid.setContentsMargins(0, px(2), 0, 0)
        grid.setHorizontalSpacing(px(18))
        grid.setVerticalSpacing(px(8))
        self.checks: dict[str, QCheckBox] = {}
        for index, role in enumerate(roles):
            check = QCheckBox(role.name)
            check.setAccessibleName(role.name)
            check.setChecked(role.id in selected)
            grid.addWidget(check, index // GRID_COLUMNS, index % GRID_COLUMNS)
            self.checks[role.id] = check
        for column in range(GRID_COLUMNS):
            grid.setColumnStretch(column, 1)

    def value(self) -> list[str]:
        return [key for key, check in self.checks.items() if check.isChecked()]


def section_hint(section: str) -> QLabel:
    label = _label(SECTION_HINT.format(section), "roleHint")
    label.setWordWrap(True)
    return label


# --- Ρυθμίσεις: κάρτα και διαχείριση -------------------------------------------------------
class RolesCard(QFrame):
    """Κάρτα «Ρόλοι εκπαιδευτικών»: όλοι οι ρόλοι ως ετικέτες και «Διαχείριση ρόλων…»."""

    def __init__(self, roles: TeacherRoles, on_manage: Callable[[], object], parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(px(15), px(12), px(15), px(15))
        layout.setSpacing(px(10))
        layout.addWidget(_label(CARD_TITLE, "cardTitle"))
        self.roles = roles
        self.chips_host = QWidget()
        self.chips = FlowLayout(self.chips_host, spacing=px(6))
        layout.addWidget(self.chips_host)
        row = QHBoxLayout()
        row.addStretch(1)
        self.manage_button = _button(MANAGE_TEXT, "secondaryAction", "edit", stroke=1.8)
        self.manage_button.clicked.connect(on_manage)
        row.addWidget(self.manage_button)
        layout.addSpacing(px(4))
        layout.addLayout(row)
        self.pills: list[QLabel] = []

    def refresh(self) -> None:
        for pill in self.pills:
            self.chips.removeWidget(pill)
            pill.setParent(None)
            pill.deleteLater()
        self.pills = []
        try:
            roles = self.roles.all()
        except MessagesError:
            roles = []
        for role in roles:
            pill = _pill(role.name, "rolePill")
            self.chips.addWidget(pill)
            self.pills.append(pill)
        self.chips_host.updateGeometry()


class _NameDialog(_Dialog):
    """«Μετονομασία ρόλου»."""

    def __init__(self, roles: TeacherRoles, role: Role, parent=None):
        super().__init__("Μετονομασία ρόλου", parent)
        self.roles = roles
        self.role = role
        self.name = _line_edit()
        self.name.setText(role.name)
        self.name.selectAll()
        self.field("Όνομα ρόλου", self.name)
        self.error = _label("", "warnText")
        self.error.setWordWrap(True)
        self.error.hide()
        self.body.addWidget(self.error)
        self.cancel, self.ok = self.footer("Αποθήκευση")
        self.ok.clicked.connect(self.run)
        self.name.returnPressed.connect(self.run)
        self.name.setFocus()

    def run(self) -> None:
        try:
            self.roles.rename(self.role.id, self.name.text())
        except (MessagesError, OSError) as exc:
            self.error.setText(str(exc))
            self.error.show()
            return
        self.accept()


class _DeleteDialog(_Dialog):
    """«Διαγραφή ρόλου»: λέει πόσοι εκπαιδευτικοί τον χάνουν."""

    def __init__(self, roles: TeacherRoles, role: Role, count: int, parent=None):
        super().__init__("Διαγραφή ρόλου", parent)
        self.roles = roles
        self.role = role
        text = _label(f"Να διαγραφεί ο ρόλος <b>{escape(role.name)}</b>;")
        text.setTextFormat(Qt.TextFormat.RichText)
        self.body.addWidget(text)
        note = ("Δεν τον έχει κανένας εκπαιδευτικός." if count == 0 else
                f"Αφαιρείται από {count} εκπαιδευτικ{'ό' if count == 1 else 'ούς'}.")
        self.note = _label(note, "muted")
        self.body.addWidget(self.note)
        self.error = _label("", "warnText")
        self.error.hide()
        self.body.addWidget(self.error)
        self.cancel, self.ok = self.footer("Διαγραφή")
        self.ok.setObjectName("dangerAction")
        self.ok.setIcon(icons.icon("trash", theme.WHITE, size=px(theme.ICON),
                                   stroke_width=theme.TRASH_ICON_STROKE))
        self.ok.setIconSize(QSize(px(theme.ICON), px(theme.ICON)))
        self.ok.style().unpolish(self.ok)
        self.ok.style().polish(self.ok)
        self.cancel.setDefault(True)
        self.cancel.setFocus()
        self.ok.clicked.connect(self.run)

    def run(self) -> None:
        try:
            self.roles.delete(self.role.id)
        except (MessagesError, OSError) as exc:
            self.error.setText(str(exc))
            self.error.show()
            return
        self.accept()


class RoleRow(QFrame):
    def __init__(self, role: Role, count: int, dialog: "RolesDialog"):
        super().__init__()
        self.setObjectName("roleRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.role = role
        self.setFixedHeight(px(36))
        row = QHBoxLayout(self)
        row.setContentsMargins(px(12), 0, px(6), 0)
        row.setSpacing(px(10))
        self.name = ElidedLabel(role.name)
        row.addWidget(self.name, 1)
        self.count = _label(count_text(count), "muted")
        row.addWidget(self.count)
        rid = role.id
        self.actions = {
            "rename": QAction(_menu_icon("edit"), "Μετονομασία…"),
            "delete": QAction(_menu_icon("trash", theme.LIVE), "Διαγραφή…"),
        }
        self.actions["rename"].triggered.connect(lambda: dialog.rename(rid))
        self.actions["delete"].triggered.connect(lambda: dialog.delete(rid))
        self.menu_button = _menu_button(f"Ενέργειες για {role.name}",
                                        [self.actions["rename"], None, self.actions["delete"]])
        row.addWidget(self.menu_button)


class RolesDialog(_Dialog):
    """«Ρόλοι εκπαιδευτικών»: ο Υπεύθυνος τμήματος (κλειδωμένος, από το «Τμήμα») και οι
    ρόλοι με το πλήθος τους και ⋮ (Μετονομασία…, Διαγραφή…)· «Νέος ρόλος» προσθέτει
    γραμμή με πεδίο στο τέλος της λίστας (Enter αποθηκεύει, Esc ακυρώνει)."""

    def __init__(self, roles: TeacherRoles, show: Callable[[QDialog], int],
                 heads: Callable[[], int], allowed: Callable[[], bool] = lambda: True,
                 parent=None):
        super().__init__(CARD_TITLE, parent)
        self.body.addStrut(px(theme.ROLES_DIALOG_WIDTH) - 2 * px(15))
        self.roles = roles
        self.show_dialog = show
        self.heads = heads
        self.allowed = allowed
        self.changed = False
        self.last_dialog: QDialog | None = None
        self.rows: list[RoleRow] = []
        self.list = QFrame()
        self.list.setObjectName("roleList")
        self.list_box = QVBoxLayout(self.list)
        self.list_box.setContentsMargins(0, 0, 0, 0)
        self.list_box.setSpacing(0)
        fixed = QFrame()
        fixed.setObjectName("roleRow")
        fixed.setFixedHeight(px(36))
        line = QHBoxLayout(fixed)
        line.setContentsMargins(px(12), 0, px(6), 0)
        line.setSpacing(px(8))
        lock = QLabel()
        lock.setPixmap(icons.pixmap("lock", theme.TEXT_MUTED, px(14)))
        line.addWidget(lock)
        line.addWidget(_label(SECTION_HEAD, "muted"), 1)
        self.heads_label = _label("", "muted")
        line.addWidget(self.heads_label)
        spacer = QWidget()
        spacer.setFixedWidth(px(26))
        line.addWidget(spacer)
        self.list_box.addWidget(fixed)
        self.rows_box = QVBoxLayout()
        self.rows_box.setSpacing(0)
        self.list_box.addLayout(self.rows_box)
        # Γραμμή «Νέος ρόλος» (κρυφή μέχρι το κουμπί).
        self.new_row = QFrame()
        self.new_row.setObjectName("roleRow")
        self.new_row.setFixedHeight(px(40))
        new_line = QHBoxLayout(self.new_row)
        new_line.setContentsMargins(px(10), 0, px(10), 0)
        self.new_name = _line_edit()
        self.new_name.setPlaceholderText("Όνομα νέου ρόλου")
        self.new_name.setMaxLength(60)
        self.new_name.returnPressed.connect(self.add)
        new_line.addWidget(self.new_name, 1)
        new_line.addWidget(_label("νέος", "muted"))
        self.new_row.hide()
        self.list_box.addWidget(self.new_row)
        self.body.addWidget(self.list)
        self.error = _label("", "warnText")
        self.error.setWordWrap(True)
        self.error.hide()
        self.body.addWidget(self.error)
        self.body.addWidget(_label(DELETE_NOTE, "muted"))
        row = QHBoxLayout()
        self.new_button = _button(NEW_ROLE_TEXT, "secondaryAction", "plus")
        self.new_button.clicked.connect(self.start_new)
        row.addWidget(self.new_button)
        row.addStretch(1)
        self.close_button = _button("Κλείσιμο", "primaryAction")
        self.close_button.clicked.connect(self.accept)
        row.addWidget(self.close_button)
        self.body.addSpacing(px(4))
        self.body.addLayout(row)
        self.refresh()

    def refresh(self) -> None:
        for row in self.rows:
            self.rows_box.removeWidget(row)
            row.hide()
            row.setParent(None)
            row.deleteLater()
        self.rows = []
        try:
            roles = self.roles.all()
            counts = self.roles.counts()
            heads = self.heads()
        except MessagesError:
            roles, counts, heads = [], {}, 0
        self.heads_label.setText(FROM_SECTION.format(heads))
        for role in roles:
            row = RoleRow(role, counts.get(role.id, 0), self)
            self.rows_box.addWidget(row)
            self.rows.append(row)

    def row(self, name: str) -> RoleRow:
        for row in self.rows:
            if row.role.name == name:
                return row
        raise KeyError(name)

    def _fail(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()

    def start_new(self) -> None:
        if not self.allowed():
            return
        self.error.hide()
        self.new_name.clear()
        self.new_row.show()
        self.new_name.setFocus()

    def add(self) -> bool:
        if not self.allowed():
            return False
        name = self.new_name.text().strip()
        if not name:
            self.new_row.hide()
            return False
        try:
            self.roles.add(name)
        except (MessagesError, OSError) as exc:
            self._fail(str(exc))
            return False
        self.error.hide()
        self.new_name.clear()
        self.new_row.hide()
        self.changed = True
        self.refresh()
        return True

    def keyPressEvent(self, event):   # noqa: N802 (Qt)
        # Esc στη γραμμή «Νέος ρόλος» την κλείνει· αλλιώς κλείνει ο διάλογος.
        if event.key() == Qt.Key.Key_Escape and self.new_row.isVisible():
            self.new_name.clear()
            self.new_row.hide()
            self.error.hide()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.new_row.isVisible():
            event.accept()      # το Enter του πεδίου δεν κλείνει τον διάλογο
            return
        super().keyPressEvent(event)

    def _role(self, role_id: str) -> Role | None:
        return next((r for r in self.roles.all() if r.id == role_id), None)

    def rename(self, role_id: str) -> bool:
        role = self._role(role_id)
        if role is None or not self.allowed():
            return False
        dialog = _NameDialog(self.roles, role, self)
        self.last_dialog = dialog
        if self.show_dialog(dialog) != QDialog.DialogCode.Accepted:
            return False
        self.changed = True
        self.refresh()
        return True

    def delete(self, role_id: str) -> bool:
        role = self._role(role_id)
        if role is None or not self.allowed():
            return False
        dialog = _DeleteDialog(self.roles, role, self.roles.counts().get(role_id, 0), self)
        self.last_dialog = dialog
        if self.show_dialog(dialog) != QDialog.DialogCode.Accepted:
            return False
        self.changed = True
        self.refresh()
        return True


__all__ = ["roles_cell", "RoleFilter", "RoleChecks", "RolesCard", "RolesDialog",
           "section_hint", "FILTER_SECTION", "visible_roles", "count_text"]
