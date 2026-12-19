"""Διάλογοι εισαγωγής μαθητών και εκπαιδευτικών (sch-apps .data / myschool CSV).

Mockups minimata/v3–v5 (εγκρίθηκαν 18/12/2026), ui-style.md §15β. Η ροή:

1. αρχείο (+ κωδικός και σχολικό έτος για το .data) → :class:`SchAppsDialog` /
   :class:`CsvDialog` (ο CSV δείχνει ποιες στήλες κρατιούνται)·
2. προεπισκόπηση με checkbox ανά αλλαγή και ανά ομάδα (ένα κλικ τσεκάρει / ξετσεκάρει
   όλη την ομάδα, απόφαση χρήστη 18/12/2026) → :class:`StudentPreviewDialog` /
   :class:`TeacherPreviewDialog`·
3. για νέους εκπαιδευτικούς, λίστα «όνομα χρήστη + αρχικός κωδικός» μία φορά, με
   αντιγραφή και εκτύπωση → :class:`AccountsDialog`.

Η λογική είναι στο :mod:`director.school_import` (χωρίς Qt).
"""
from __future__ import annotations

from datetime import date
from html import escape
from pathlib import Path
import re
from typing import Callable

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QGuiApplication, QTextDocument
from PySide6.QtWidgets import (QCheckBox, QCompleter, QDialog, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QScrollArea, QSizePolicy,
                               QToolButton, QVBoxLayout, QWidget)

from director import school_import as si
from director.messages_store import MessagesError, MessagesStore
from director.qt_gui import px
from director.qt_maintenance import _Busy, _Dialog, _button, _eye_action, _label, _line_edit
from director.qt_security import ActionMenu, _MenuStyle, _menu_icon
from director.students import Students
from director.teachers import Teachers
from director.qt_teacher_roles import roles_cell
from director.teacher_roles import TeacherRoles
from shared.ui import icons, theme

TEXT_FROM_SCHAPPS = "Από sch-apps (.data)…"
TEXT_FROM_MYSCHOOL = "Από myschool (CSV)…"
TEXT_READ_ONLY = "Το αρχείο μόνο διαβάζεται."
TEXT_CONTINUE = "Συνέχεια"
TEXT_BROWSE = "Αναζήτηση…"
TEXT_KEPT = "Κρατιούνται μόνο οι {} μπλε στήλες. Οι υπόλοιπες δεν αποθηκεύονται."
TEXT_CODES_ONCE = ("Οι κωδικοί δεν θα ξαναεμφανιστούν. Ο εκπαιδευτικός τον αλλάζει στην πρώτη "
                   "σύνδεση.")
TEXT_NO_CHANGES = "Δεν υπάρχουν αλλαγές."
#: Πλάτος της στήλης ρόλων στην προεπισκόπηση εισαγωγής εκπαιδευτικών.
PREVIEW_ROLES_WIDTH = 360
YEAR_RE = re.compile(r"^\d{4}-\d{4}$")
MAX_PILLS_ROW = 6
MAX_WARNINGS = 4
STUDENTS = "students"
TEACHERS = "teachers"


def current_school_year(today: date | None = None) -> str:
    """Σχολικό έτος 1/9–31/8: τον Δεκέμβριο 2026 → «2026-2027»."""
    today = today or date.today()
    start = today.year if today.month >= 9 else today.year - 1
    return f"{start}-{start + 1}"


def choice_edit(options: list[str], *, placeholder: str = "", tooltip: str = "",
                max_length: int = 0) -> QLineEdit:
    """Πεδίο κειμένου με προτάσεις και βελάκι που τις δείχνει όλες (όπως το «Τμήμα»)."""
    edit = _line_edit()
    if placeholder:
        edit.setPlaceholderText(placeholder)
    if max_length:
        edit.setMaxLength(max_length)
    completer = QCompleter(options, edit)
    completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    edit.setCompleter(completer)
    if options:
        show_all = edit.addAction(icons.icon("chevron_down", theme.TEXT_MUTED,
                                             size=px(theme.ICON)),
                                  QLineEdit.ActionPosition.TrailingPosition)
        show_all.setToolTip(tooltip)
        show_all.triggered.connect(lambda: (completer.setCompletionPrefix(""),
                                            completer.complete()))
    return edit


def import_button(tooltip: str, on_schapps: Callable[[], object],
                  on_csv: Callable[[], object]) -> QToolButton:
    """Κουμπί μόνο με εικονίδιο (τετράγωνο, ύψος πεδίου), κείμενο στο tooltip, με μενού
    «Από sch-apps (.data)…» / «Από myschool (CSV)…» (απόφαση χρήστη 18/12/2026)."""
    button = QToolButton()
    button.setObjectName("importButton")
    button.setIcon(icons.icon("import", theme.TEXT, size=px(theme.ICON), stroke_width=2.0))
    button.setIconSize(QSize(px(theme.ICON), px(theme.ICON)))
    side = px(theme.FIELD_HEIGHT)
    button.setFixedSize(side, side)
    button.setToolTip(tooltip)
    button.setAccessibleName(tooltip)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    menu = ActionMenu(button)
    style = _MenuStyle(button.style().name())
    style.setParent(menu)
    menu.setStyle(style)
    schapps = QAction(_menu_icon("import"), TEXT_FROM_SCHAPPS, menu)
    csv_action = QAction(_menu_icon("document"), TEXT_FROM_MYSCHOOL, menu)
    schapps.triggered.connect(on_schapps)
    csv_action.triggered.connect(on_csv)
    menu.addAction(schapps)
    menu.addAction(csv_action)
    button.setMenu(menu)
    button.schapps_action = schapps
    button.csv_action = csv_action
    return button


def empty_buttons(on_schapps, on_csv) -> list:
    """Κενή κατάσταση: «Από sch-apps (.data)…» (κύριο) και «Από myschool (CSV)…»."""
    first = _button(TEXT_FROM_SCHAPPS, "primaryAction", "import", theme.WHITE)
    first.clicked.connect(on_schapps)
    second = _button(TEXT_FROM_MYSCHOOL, "secondaryAction", "document")
    second.clicked.connect(on_csv)
    return [first, second]


def _pill(text: str, name: str = "sectionPill") -> QLabel:
    label = _label(text, name)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return label


def _section_pill(section: str | None) -> QLabel:
    if section:
        return _pill(section)
    label = _label("—", "sectionNone")
    label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return label


def _choose_file(parent: QWidget, title: str, current: str, pattern: str) -> str | None:
    folder = str(Path(current).parent) if current else str(Path.home())
    path, _ = QFileDialog.getOpenFileName(parent, title, folder, pattern)
    return path or None


class _FileDialog(_Dialog):
    """Κοινά μέρη: πεδίο αρχείου με «Αναζήτηση…», κείμενο λάθους, «Συνέχεια»."""

    def __init__(self, title: str, pattern: str, *, path: str = "",
                 choose_path: Callable[[QWidget, str], str | None] | None = None, parent=None):
        super().__init__(title, parent)
        self.pattern = pattern
        self.choose_path = choose_path or (lambda w, cur: _choose_file(w, title, cur, pattern))
        self.cancelled = False
        self.source: si.Source | None = None
        self.path = _line_edit()
        self.path.setText(path)
        browse = _button(TEXT_BROWSE, "pill", "folder", stroke=1.8)
        browse.clicked.connect(self.browse)
        self.browse_button = browse

    def error_label(self) -> QLabel:
        self.error = _label("", "warnText")
        self.error.setWordWrap(True)
        self.error.hide()
        return self.error

    def fail(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()

    def browse(self) -> None:
        chosen = self.choose_path(self, self.path.text())
        if chosen:
            self.path.setText(str(chosen))
            self.chosen()

    def chosen(self) -> None:
        """Μετά την επιλογή αρχείου (ο CSV το διαβάζει αμέσως)."""

    def reject(self) -> None:
        self.cancelled = True
        super().reject()


class SchAppsDialog(_FileDialog):
    """«Εισαγωγή από sch-apps»: αρχείο, κωδικός αρχείου, σχολικό έτος (μόνο ανάγνωση)."""

    def __init__(self, *, path: str = "", year: str = "", choose_path=None, parent=None):
        super().__init__("Εισαγωγή από sch-apps", "sch-apps (*.data);;Όλα τα αρχεία (*)",
                         path=path, choose_path=choose_path, parent=parent)
        self.body.addStrut(px(theme.TEACHER_DIALOG_WIDTH) - 2 * px(15))
        self.field("Αρχείο .data", self.path, self.browse_button)
        self.password = _line_edit(password=True)
        _eye_action(self.password)
        self.field("Κωδικός αρχείου", self.password)
        year = year or current_school_year()
        options = [year] + [current_school_year(date(int(year[:4]) - 1, 10, 1))]
        self.year = choice_edit(options, tooltip="Σχολικά έτη", max_length=9)
        self.year.setText(year)
        self.year.setFixedWidth(px(270))
        row = QHBoxLayout()
        row.addWidget(self.year)
        row.addStretch(1)
        box = QVBoxLayout()
        box.setSpacing(px(4))
        box.addWidget(_label("Σχολικό έτος", "fieldLabel"))
        box.addLayout(row)
        self.body.addLayout(box)
        self.body.addWidget(_label(TEXT_READ_ONLY, "muted"))
        self.body.addWidget(self.error_label())
        self.cancel, self.ok = self.footer(TEXT_CONTINUE)
        self.ok.clicked.connect(self.run)
        self.password.returnPressed.connect(self.run)
        self.file: si.SchAppsFile | None = None
        self._opened = ""
        self.password.setFocus() if path else self.path.setFocus()

    def _set_years(self, years: list[str]) -> None:
        completer = QCompleter(years, self.year)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.year.setCompleter(completer)

    def run(self) -> None:
        path = self.path.text().strip()
        year = self.year.text().strip()
        if not path:
            self.fail("Διαλέξτε το αρχείο .data.")
            return
        if not YEAR_RE.match(year):
            self.fail("Γράψτε το σχολικό έτος, π.χ. 2026-2027.")
            return
        if self.file is None or path != self._opened or self.password.text():
            # Πρώτο άνοιγμα, άλλο αρχείο ή νέος κωδικός: αποκρυπτογράφηση.
            # Αλλιώς ξαναχρησιμοποιείται το ήδη ανοιγμένο αρχείο (π.χ. μετά
            # από διόρθωση του σχολικού έτους, χωρίς να ξαναζητηθεί κωδικός).
            try:
                with _Busy():
                    self.file = si.open_schapps(path, self.password.text())
            except si.ImportProblem as exc:
                self.file = None
                self._opened = ""
                self.fail(str(exc))
                if isinstance(exc, si.WrongFilePassword):
                    self.password.selectAll()
                    self.password.setFocus()
                return
            self._opened = path
        self.password.clear()   # ο κωδικός δεν χρειάζεται πια (τα δεδομένα είναι στη μνήμη)
        self._set_years(self.file.years)
        if year not in self.file.years:
            self.fail(f"Το αρχείο δεν έχει το σχολικό έτος {year}. Έχει: "
                      + ", ".join(self.file.years) + ".")
            self.year.setText(self.file.default_year)
            return
        self.source = self.file.source(year)
        self.accept()


class CsvDialog(_FileDialog):
    """«Εισαγωγή από myschool (CSV)»: αρχείο, στήλες που βρέθηκαν (μπλε = κρατιούνται)."""

    def __init__(self, target: str, *, path: str = "", choose_path=None, parent=None):
        title = ("Εισαγωγή από myschool (CSV)" if target == STUDENTS
                 else "Εισαγωγή εκπαιδευτικών από myschool (CSV)")
        super().__init__(title, "CSV (*.csv);;Όλα τα αρχεία (*)", path=path,
                         choose_path=choose_path, parent=parent)
        self.body.addStrut(px(theme.TEACHER_DIALOG_WIDTH) - 2 * px(15))
        self.target = target
        self.field("Αρχείο CSV", self.path, self.browse_button)
        self.path.editingFinished.connect(self.chosen)
        self.columns_box = QWidget()
        columns = QVBoxLayout(self.columns_box)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(px(6))
        columns.addWidget(_label("Στήλες που βρέθηκαν", "fieldLabel"))
        self.pills = QVBoxLayout()
        self.pills.setSpacing(px(6))
        columns.addLayout(self.pills)
        self.kept_note = _label("", "muted")
        self.kept_note.setWordWrap(True)
        columns.addWidget(self.kept_note)
        self.columns_box.hide()
        self.body.addWidget(self.columns_box)
        self.summary = _label("", "muted")
        self.summary.hide()
        self.body.addWidget(self.summary)
        self.body.addWidget(self.error_label())
        self.cancel, self.ok = self.footer(TEXT_CONTINUE)
        self.ok.clicked.connect(self.run)
        self.ok.setEnabled(False)
        self._loaded = ""
        if path:
            self.chosen()

    def _clear_pills(self) -> None:
        while self.pills.count():
            item = self.pills.takeAt(0)
            row = item.layout()
            if row is not None:
                while row.count():
                    widget = row.takeAt(0).widget()
                    if widget is not None:
                        widget.deleteLater()

    def chosen(self) -> None:
        path = self.path.text().strip()
        if not path or path == self._loaded:
            return
        self._loaded = path
        self.error.hide()
        self.source = None
        self.ok.setEnabled(False)
        self._clear_pills()
        self.columns_box.hide()
        self.summary.hide()
        try:
            with _Busy():
                self.source = (si.read_students_csv(path) if self.target == STUDENTS
                               else si.read_teachers_csv(path))
        except si.ImportProblem as exc:
            self.fail(str(exc))
            return
        self.show_source(self.source)
        self.ok.setEnabled(True)

    def show_source(self, source: si.Source) -> None:
        kept = [name for name, keep in source.columns if keep]
        dropped = [name for name, keep in source.columns if not keep]
        names = [(n, True) for n in kept] + [(n, False) for n in dropped]
        shown, extra = names[:2 * MAX_PILLS_ROW - 1], len(names) - (2 * MAX_PILLS_ROW - 1)
        if extra == 1:
            shown, extra = names, 0
        pills = [_pill(name, "columnKept" if keep else "columnDropped") for name, keep in shown]
        if extra > 0:
            pills.append(_pill(f"+{extra}", "columnDropped"))
        for start in range(0, len(pills), MAX_PILLS_ROW):
            row = QHBoxLayout()
            row.setSpacing(px(6))
            for pill in pills[start:start + MAX_PILLS_ROW]:
                row.addWidget(pill)
            row.addStretch(1)
            self.pills.addLayout(row)
        self.kept_note.setText(TEXT_KEPT.format(len(kept)))
        self.columns_box.show()
        if self.target == STUDENTS:
            text = f"{len(source.students)} μαθητές σε {len(source.sections)} τμήματα"
        else:
            text = f"{len(source.teachers)} εκπαιδευτικοί"
            if any(t.section is not None for t in source.teachers):
                text += f" · {source.teachers_with_section} με τμήμα"
        if source.year:
            text += f" · {source.year}"
        self.summary.setText(text)
        self.summary.show()

    def run(self) -> None:
        self.chosen()
        if self.source is not None:
            self.accept()


# --- προεπισκόπηση ------------------------------------------------------------------
class _Group:
    """Ομάδα αλλαγών με checkbox στην επικεφαλίδα: τσεκάρει/ξετσεκάρει όλη την ομάδα."""

    def __init__(self, title: str, count: int, grid: QGridLayout, row: int, on_change,
                 *, checkable: bool = True):
        self.items: list[tuple[QCheckBox, object]] = []
        self.on_change = on_change
        header = QWidget()
        line = QHBoxLayout(header)
        line.setContentsMargins(0, px(6), 0, 0)
        line.setSpacing(px(8))
        self.check = None
        if checkable:
            self.check = QCheckBox()
            self.check.setObjectName("groupCheck")
            self.check.setAccessibleName(f"Όλοι: {title}")
            self.check.setToolTip("Όλοι / κανένας")
            self.check.setChecked(True)
            self.check.clicked.connect(self.toggle_all)
            line.addWidget(self.check)
        line.addWidget(_label(title, "groupTitle"))
        line.addWidget(_label(f"({count})", "muted"))
        line.addStretch(1)
        grid.addWidget(header, row, 0, 1, 4)

    def add(self, check: QCheckBox, value) -> None:
        check.setChecked(True)
        check.toggled.connect(lambda _on: self.sync())
        self.items.append((check, value))

    def toggle_all(self) -> None:
        wanted = not all(c.isChecked() for c, _ in self.items)
        for check, _ in self.items:
            check.blockSignals(True)
            check.setChecked(wanted)
            check.blockSignals(False)
        self.sync()

    def sync(self) -> None:
        if self.check is not None:
            on = sum(c.isChecked() for c, _ in self.items)
            state = (Qt.CheckState.Checked if on == len(self.items)
                     else Qt.CheckState.Unchecked if on == 0
                     else Qt.CheckState.PartiallyChecked)
            self.check.setCheckState(state)
        self.on_change()

    def chosen(self) -> list:
        return [value for check, value in self.items if check.isChecked()]


class _PreviewDialog(_Dialog):
    """Πλέγμα ομάδων σε περιοχή κύλισης, «Χωρίς αλλαγή: N», προειδοποιήσεις, «Εισαγωγή (N)»."""

    def __init__(self, title: str, parent=None):
        super().__init__(title, parent)
        self.body.addStrut(px(theme.IMPORT_DIALOG_WIDTH) - 2 * px(15))
        self.cancelled = False
        self.groups: dict[str, _Group] = {}
        self.inner = QWidget()
        self.inner.setObjectName("previewBody")
        self.grid = QGridLayout(self.inner)
        self.grid.setContentsMargins(0, 0, px(theme.SCROLL_GAP), 0)
        self.grid.setHorizontalSpacing(px(14))
        self.grid.setVerticalSpacing(px(8))
        self.grid.setColumnStretch(3, 1)
        self.rows = 0
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidget(self.inner)
        self.body.addWidget(self.scroll)

    def group(self, key: str, title: str, count: int, *, checkable: bool = True) -> _Group:
        group = _Group(title, count, self.grid, self.rows, self.update_count,
                       checkable=checkable)
        self.rows += 1
        self.groups[key] = group
        return group

    def item(self, group: _Group | None, value, name: str, *cells: QWidget) -> None:
        if group is not None:
            check = QCheckBox(name)
            check.setAccessibleName(name)
            group.add(check, value)
            self.grid.addWidget(check, self.rows, 0)
        else:
            label = _label(name, "muted")
            label.setContentsMargins(px(23), 0, 0, 0)
            self.grid.addWidget(label, self.rows, 0)
        for column, cell in enumerate(cells, 1):
            self.grid.addWidget(cell, self.rows, column)
        self.rows += 1

    def finish(self, unchanged_text: str, warnings: list[str], empty: bool) -> None:
        if empty:
            self.grid.addWidget(_label(TEXT_NO_CHANGES), self.rows, 0, 1, 4)
            self.rows += 1
        self.grid.setRowStretch(self.rows, 1)
        self.unchanged = _label(unchanged_text, "muted")
        self.body.addWidget(self.unchanged)
        self.warnings = None
        if warnings:
            shown = warnings[:MAX_WARNINGS]
            text = "\n".join(f"• {w}" for w in shown)
            if len(warnings) > MAX_WARNINGS:
                text += f"\n• και {len(warnings) - MAX_WARNINGS} ακόμη"
            self.warnings = _label(text, "warnText")
            self.warnings.setWordWrap(True)
            self.warnings.setToolTip("\n".join(warnings))
            self.body.addWidget(self.warnings)
        self.error = _label("", "warnText")
        self.error.setWordWrap(True)
        self.error.hide()
        self.body.addWidget(self.error)
        self.cancel, self.ok = self.footer("Εισαγωγή")
        self.ok.clicked.connect(self.run)
        self.inner.adjustSize()
        height = self.inner.sizeHint().height()
        self.scroll.setFixedHeight(min(height + px(4), px(theme.IMPORT_PREVIEW_MAX)))
        self.update_count()

    def selected_count(self) -> int:
        return sum(len(g.chosen()) for g in self.groups.values() if g.check is not None)

    def update_count(self) -> None:
        if hasattr(self, "ok"):
            self.ok.setText(f"Εισαγωγή ({self.selected_count()})")

    def fail(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()

    def reject(self) -> None:
        self.cancelled = True
        super().reject()

    def run(self) -> None:   # pragma: no cover - υλοποιείται στις υποκλάσεις
        raise NotImplementedError


def _arrow(old: str, new: str) -> QWidget:
    box = QWidget()
    row = QHBoxLayout(box)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(px(8))
    row.addWidget(_section_pill(old))
    arrow = QLabel()
    arrow.setPixmap(icons.pixmap("chevron_right", theme.TEXT_MUTED, px(14)))
    row.addWidget(arrow)
    row.addWidget(_section_pill(new))
    row.addStretch(1)
    return box


class StudentPreviewDialog(_PreviewDialog):
    """«Εισαγωγή μαθητών · 2026-2027»: νέοι, αλλαγή τμήματος, «Δεν υπάρχουν πια»
    (τσεκαρισμένοι = διαγράφονται· ξετσεκαρισμένοι μένουν, απόφαση χρήστη 18/12/2026)."""

    def __init__(self, store: MessagesStore, source: si.Source, parent=None):
        year = f" · {source.year}" if source.year else ""
        super().__init__(f"Εισαγωγή μαθητών{year}", parent)
        self.store = store
        self.source = source
        self.plan = si.plan_students(Students(store).all(), source.students)
        plan = self.plan
        if plan.new:
            group = self.group("new", "Νέοι μαθητές", len(plan.new))
            for item in plan.new:
                self.item(group, item, item.full_name, _section_pill(item.section))
        if plan.moved:
            group = self.group("moved", "Αλλαγή τμήματος", len(plan.moved))
            for student, section in plan.moved:
                self.item(group, (student, section), student.full_name,
                          _arrow(student.section, section))
        if plan.missing:
            group = self.group("missing", "Δεν υπάρχουν πια", len(plan.missing))
            for student in plan.missing:
                self.item(group, student, student.full_name, _section_pill(student.section),
                          _label("αφαιρείται", "muted"))
        word = "μαθητής" if plan.unchanged == 1 else "μαθητές"
        self.finish(f"Χωρίς αλλαγή: {plan.unchanged} {word}", source.warnings, plan.empty)

    def chosen(self, key: str) -> list:
        group = self.groups.get(key)
        return group.chosen() if group else []

    def run(self) -> None:
        try:
            with _Busy():
                self.changed = si.apply_students(self.store, self.source, self.chosen("new"),
                                                 self.chosen("moved"), self.chosen("missing"))
        except (MessagesError, OSError) as exc:
            self.fail(f"Δεν έγινε η εισαγωγή: {exc}")
            return
        self.accept()


class TeacherPreviewDialog(_PreviewDialog):
    """«Εισαγωγή από sch-apps · 2026-2027»: νέοι (με όνομα χρήστη), αλλαγή τμήματος,
    «Δεν υπάρχουν στο …» (μένουν όπως είναι)."""

    def __init__(self, store: MessagesStore, source: si.Source, *,
                 iterations: int | None = None, parent=None):
        origin = "sch-apps" if source.kind == si.SOURCE_SCHAPPS else "myschool"
        year = f" · {source.year}" if source.year else ""
        super().__init__(f"Εισαγωγή από {origin}{year}", parent)
        self.store = store
        self.source = source
        self.iterations = iterations
        self.accounts: list[si.NewAccount] = []
        teachers = Teachers(store)
        records = store.load().get("teachers") or []
        roles = TeacherRoles(store).all()
        names = {role.id: role.name for role in roles}
        self.plan = si.plan_teachers(teachers.all(), records, source.teachers,
                                     [role.id for role in roles])
        plan = self.plan
        self.usernames = si.plan_usernames(teachers.usernames(), plan.new)
        if plan.new:
            group = self.group("new", "Νέοι εκπαιδευτικοί", len(plan.new))
            for item, username in zip(plan.new, self.usernames):
                self.item(group, item, item.full_name, _label(username, "muted"),
                          roles_cell(item.section or "",
                                     [names[r] for r in plan.new_roles.get(id(item), [])
                                      if r in names], width=px(PREVIEW_ROLES_WIDTH)))
        if plan.changed:
            group = self.group("changed", "Αλλαγή τμήματος", len(plan.changed))
            for teacher, item in plan.changed:
                self.item(group, (teacher, item), teacher.full_name,
                          _arrow(teacher.section, item.section or ""))
        if plan.roles:
            # Η εισαγωγή μόνο προσθέτει ρόλους (mockup roloi v1).
            group = self.group("roles", "Νέοι ρόλοι", len(plan.roles))
            for teacher, added in plan.roles:
                self.item(group, (teacher, added), teacher.full_name,
                          roles_cell("", [names[r] for r in teacher.roles if r in names],
                                     new=[names[r] for r in added if r in names],
                                     width=px(PREVIEW_ROLES_WIDTH)))
        if plan.missing:
            self.group("missing", f"Δεν υπάρχουν στο {origin}", len(plan.missing),
                       checkable=False)
            for teacher in plan.missing:
                self.item(None, teacher, teacher.full_name, _label("μένει όπως είναι", "muted"))
        word = "εκπαιδευτικός" if plan.unchanged == 1 else "εκπαιδευτικοί"
        self.finish(f"Χωρίς αλλαγή: {plan.unchanged} {word}", source.warnings, plan.empty)

    def run(self) -> None:
        new = self.groups["new"].chosen() if "new" in self.groups else []
        changed = self.groups["changed"].chosen() if "changed" in self.groups else []
        roles = self.groups["roles"].chosen() if "roles" in self.groups else []
        try:
            with _Busy():
                self.accounts = si.apply_teachers(self.store, self.plan, new, changed, roles,
                                                  usernames=self.usernames,
                                                  iterations=self.iterations)
                if self.source.kind == si.SOURCE_SCHAPPS:
                    si.remember_schapps(self.store, self.source.path)
        except (MessagesError, OSError) as exc:
            self.fail(f"Δεν έγινε η εισαγωγή: {exc}")
            return
        self.accept()


def print_accounts(parent: QWidget, html: str) -> bool:
    """«Εκτύπωση…»: διάλογος εκτυπωτή του συστήματος (και «Αποθήκευση ως PDF»)."""
    from PySide6.QtPrintSupport import QPrintDialog, QPrinter
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    dialog = QPrintDialog(printer, parent)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return False
    document = QTextDocument()
    document.setHtml(html)
    document.print_(printer)
    return True


def accounts_html(accounts: list[si.NewAccount]) -> str:
    rows = "".join(f"<tr><td>{escape(a.full_name)}</td><td>{escape(a.username)}</td>"
                   f"<td style='font-family:monospace'>{escape(a.code)}</td></tr>"
                   for a in accounts)
    return ("<h3>Νέοι λογαριασμοί εκπαιδευτικών</h3>"
            "<table border='1' cellspacing='0' cellpadding='6' width='100%'>"
            "<tr><th align='left'>Εκπαιδευτικός</th><th align='left'>Όνομα χρήστη</th>"
            f"<th align='left'>Κωδικός</th></tr>{rows}</table>"
            f"<p>{escape(TEXT_CODES_ONCE)}</p>")


class AccountsDialog(_Dialog):
    """«Νέοι λογαριασμοί»: όνομα χρήστη και αρχικός κωδικός, μόνο μία φορά."""

    def __init__(self, accounts: list[si.NewAccount], *,
                 printer: Callable[[QWidget, str], bool] | None = None, parent=None):
        super().__init__("Νέοι λογαριασμοί", parent)
        self.body.addStrut(px(theme.IMPORT_DIALOG_WIDTH) - 2 * px(15))
        self.accounts = accounts
        self.printer = printer or print_accounts
        self.cancelled = False
        table = QFrame()
        table.setObjectName("accountsTable")
        grid = QGridLayout(table)
        grid.setContentsMargins(px(12), px(8), px(12), px(8))
        grid.setHorizontalSpacing(px(14))
        grid.setVerticalSpacing(px(10))
        for column, text in enumerate(("Εκπαιδευτικός", "Όνομα χρήστη", "Κωδικός")):
            grid.addWidget(_label(text, "tableHead"), 0, column)
        self.code_labels = []
        for row, account in enumerate(accounts, 1):
            grid.addWidget(_label(account.full_name), row, 0)
            grid.addWidget(_label(account.username), row, 1)
            code = _label(account.code, "codeText")
            code.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(code, row, 2)
            self.code_labels.append(code)
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 2)
        grid.setColumnStretch(2, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(table)
        table.adjustSize()
        scroll.setFixedHeight(min(table.sizeHint().height() + px(4),
                                  px(theme.IMPORT_PREVIEW_MAX)))
        self.body.addWidget(scroll)
        note = _label(TEXT_CODES_ONCE, "warnText")
        note.setWordWrap(True)
        self.body.addWidget(note)
        row = QHBoxLayout()
        row.addStretch(1)
        self.copy = _button("Αντιγραφή", "secondaryAction", "copy", stroke=1.8)
        self.copy.clicked.connect(self.copy_text)
        self.print_button = _button("Εκτύπωση…", "secondaryAction", "print", stroke=1.8)
        self.print_button.clicked.connect(lambda: self.printer(self, accounts_html(accounts)))
        self.ok = _button("Κλείσιμο", "primaryAction")
        self.ok.clicked.connect(self.accept)
        for button in (self.copy, self.print_button, self.ok):
            row.addWidget(button)
        self.body.addSpacing(px(4))
        self.body.addLayout(row)

    def copy_text(self) -> None:
        QGuiApplication.clipboard().setText(si.accounts_text(self.accounts))
        self.copy.setText("Αντιγράφηκε")

    def reject(self) -> None:
        self.cancelled = True
        super().reject()

    def done(self, result: int) -> None:
        # Οι κωδικοί δεν μένουν στη μνήμη του διαλόγου μετά το κλείσιμο.
        for label in self.code_labels:
            label.clear()
        self.accounts = []
        super().done(result)


# --- ροή --------------------------------------------------------------------------
class ImportFlow:
    """Η σειρά διαλόγων μιας εισαγωγής. ``show`` είναι ο ίδιος μηχανισμός με τους άλλους
    διαλόγους της σελίδας (``exec`` ή το hook των δοκιμών)."""

    def __init__(self, store: MessagesStore, show: Callable[[QDialog], int], *,
                 allowed: Callable[[], bool] = lambda: True,
                 choose_path: Callable[[QWidget, str], str | None] | None = None,
                 printer: Callable[[QWidget, str], bool] | None = None,
                 iterations: int | None = None):
        self.store = store
        self.show = show
        self.allowed = allowed
        self.choose_path = choose_path
        self.printer = printer
        self.iterations = iterations
        self.last_dialog: QDialog | None = None
        self.accounts: list[si.NewAccount] = []

    def _run(self, dialog: QDialog) -> bool:
        self.last_dialog = dialog
        if not self.allowed():
            return False
        accepted = self.show(dialog) == QDialog.DialogCode.Accepted
        return accepted and not getattr(dialog, "cancelled", False) and self.allowed()

    def _source(self, target: str, kind: str, parent: QWidget) -> si.Source | None:
        if kind == si.SOURCE_SCHAPPS:
            try:
                path = si.schapps_path(self.store)
            except MessagesError:
                path = ""
            dialog = SchAppsDialog(path=path, choose_path=self.choose_path, parent=parent)
        else:
            dialog = CsvDialog(target, choose_path=self.choose_path, parent=parent)
        if not self._run(dialog):
            return None
        return dialog.source

    def students(self, kind: str, parent: QWidget) -> bool:
        if not self.allowed():
            return False
        source = self._source(STUDENTS, kind, parent)
        if source is None:
            return False
        return self._run(StudentPreviewDialog(self.store, source, parent))

    def teachers(self, kind: str, parent: QWidget) -> bool:
        if not self.allowed():
            return False
        source = self._source(TEACHERS, kind, parent)
        if source is None:
            return False
        preview = TeacherPreviewDialog(self.store, source, iterations=self.iterations,
                                       parent=parent)
        if not self._run(preview):
            return False
        self.accounts = list(preview.accounts)
        if preview.accounts:
            self._run(AccountsDialog(preview.accounts, printer=self.printer, parent=parent))
        return True


__all__ = ["ImportFlow", "SchAppsDialog", "CsvDialog", "StudentPreviewDialog",
           "TeacherPreviewDialog", "AccountsDialog", "import_button", "empty_buttons",
           "choice_edit", "current_school_year", "STUDENTS", "TEACHERS"]
