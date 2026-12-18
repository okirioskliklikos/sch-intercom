"""Καρτέλα «Μαθητές» της σελίδας «Μηνύματα» (docs/anafores.md §4, ui-style.md §15β).

Mockups minimata/v3–v5 (εγκρίθηκαν 18/12/2026): αριστερά η κάρτα «Τμήματα» (τμήμα, ο
εκπαιδευτικός του ή κόκκινο «χωρίς εκπαιδευτικό», πλήθος μαθητών), δεξιά οι μαθητές του
τμήματος (#, Επώνυμο, Όνομα, Αρ. μητρώου, ⋮ Επεξεργασία/Διαγραφή) με [εισαγωγή]
[Αναζήτηση μαθητή] [+ Νέος μαθητής]. Η αναζήτηση ψάχνει σε όλο το σχολείο. Χωρίς
μαθητές: κενή κατάσταση με τα κουμπιά εισαγωγής.
"""
from __future__ import annotations

from html import escape
from typing import Callable

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QScrollArea,
                               QSizePolicy, QVBoxLayout, QWidget)

from director import school_import as si
from director.messages_store import MessagesError, MessagesStore
from director.qt_gui import ElidedLabel, px
from director.qt_maintenance import _Busy, _button, _label, _line_edit
from director.qt_school_import import (ImportFlow, choice_edit, empty_buttons,
                                       import_button)
from director.qt_security import _menu_button, _menu_icon
from director.qt_teachers import ErrorDialog, _ErrorDialog, _field_box, _pair
from director.students import Student, Students, name_key, sort_sections, when_text
from director.teachers import Teachers, normalize_section
from shared.ui import icons, theme

NEW_TEXT = "Νέος μαθητής"
IMPORT_TIP = "Εισαγωγή μαθητών"
SEARCH_TEXT = "Αναζήτηση μαθητή"
EMPTY_TEXT = "Δεν υπάρχει κατάλογος μαθητών"
SECTIONS_TITLE = "Τμήματα"
NO_TEACHER = "χωρίς εκπαιδευτικό"
HEADERS = ("Επώνυμο", "Όνομα", "Αρ. μητρώου")
SEARCH_LIMIT = 200
NUMBER_WIDTH = 30
SECTION_WIDTH = 60


def students_word(count: int) -> str:
    return f"{count} μαθητής" if count == 1 else f"{count} μαθητές"


def short_name(surname: str, first_name: str) -> str:
    """«Αθανασίου Ε.» για τη λίστα τμημάτων."""
    initial = first_name.strip()[:1]
    return f"{surname} {initial}." if initial else surname


class StudentDialog(_ErrorDialog):
    """«Νέος μαθητής» ή «Επεξεργασία · Όνομα»: Επώνυμο, Όνομα, Τμήμα, Αριθμός μητρώου."""

    def __init__(self, students: Students, sections: list[str], student: Student | None = None,
                 *, section: str = "", parent=None):
        title = NEW_TEXT if student is None else f"Επεξεργασία · {student.full_name}"
        super().__init__(title, parent)
        self.body.addStrut(px(theme.TEACHER_DIALOG_WIDTH) - 2 * px(15))
        self.students = students
        self.student = student
        self.cancelled = False
        self.result_student: Student | None = None
        self.surname = _line_edit()
        self.first_name = _line_edit()
        self.section = choice_edit(sections, placeholder="π.χ. Α1", tooltip="Τμήματα",
                                   max_length=8)
        self.am = _line_edit()
        self.am.setMaxLength(20)
        if student is not None:
            self.surname.setText(student.surname)
            self.first_name.setText(student.first_name)
            self.section.setText(student.section)
            self.am.setText(student.am)
        else:
            self.section.setText(section)
        self.body.addLayout(_pair(_field_box("Επώνυμο", self.surname),
                                  _field_box("Όνομα", self.first_name)))
        self.body.addLayout(_pair(_field_box("Τμήμα", self.section),
                                  _field_box("Αριθμός μητρώου", self.am)))
        self.body.addWidget(self.error_label())
        self.cancel, self.ok = self.footer("Προσθήκη" if student is None else "Αποθήκευση")
        self.ok.clicked.connect(self.run)
        self.surname.setFocus()

    def reject(self) -> None:
        self.cancelled = True
        super().reject()

    def run(self) -> None:
        values = (self.surname.text(), self.first_name.text(),
                  normalize_section(self.section.text()), self.am.text())
        try:
            with _Busy():
                if self.student is None:
                    self.result_student = self.students.add(*values)
                else:
                    self.result_student = self.students.update(self.student.id, *values)
        except (MessagesError, OSError) as exc:
            self.fail(str(exc))
            return
        self.accept()


class DeleteStudentDialog(_ErrorDialog):
    def __init__(self, students: Students, student: Student, parent=None):
        super().__init__("Διαγραφή μαθητή", parent)
        self.students = students
        self.student = student
        text = _label(f"Να διαγραφεί ο μαθητής <b>{escape(student.full_name)}</b> "
                      f"({escape(student.section)});")
        text.setTextFormat(Qt.TextFormat.RichText)
        text.setWordWrap(True)
        self.body.addWidget(text)
        self.body.addWidget(_label("Οι απαντήσεις του σε παλιές Αναφορές μένουν.", "muted"))
        self.body.addWidget(self.error_label())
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
            self.students.delete(self.student.id)
        except (MessagesError, OSError) as exc:
            self.fail(str(exc))
            return
        self.accept()


class SectionRow(QFrame):
    """Γραμμή της κάρτας «Τμήματα»: pill, εκπαιδευτικός (ή κόκκινο), πλήθος."""

    def __init__(self, section: str, teacher: str, count: int, panel: "StudentsPanel"):
        super().__init__()
        self.setObjectName("sectionRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setProperty("selected", "false")
        self.section = section
        self.panel = panel
        self.setFixedHeight(px(34))
        row = QHBoxLayout(self)
        row.setContentsMargins(px(8), 0, px(8), 0)
        row.setSpacing(px(10))
        pill = _label(section, "sectionPill")
        pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pill.setMinimumWidth(px(46))
        pill.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        row.addWidget(pill)
        if teacher:
            self.teacher = ElidedLabel(teacher)
        else:
            self.teacher = _label(NO_TEACHER, "noTeacher")
        self.teacher.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.teacher, 1)
        self.count = _label(str(count), "muted")
        row.addWidget(self.count)

    def set_selected(self, selected: bool) -> None:
        self.setProperty("selected", "true" if selected else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, event) -> None:   # noqa: N802 (Qt)
        if event.button() == Qt.MouseButton.LeftButton:
            self.panel.select(self.section)
        super().mousePressEvent(event)


def _student_columns(layout: QHBoxLayout, number: QWidget, surname: QWidget, first: QWidget,
                     am: QWidget, section: QWidget, tail: QWidget) -> None:
    number.setFixedWidth(px(NUMBER_WIDTH))
    layout.addWidget(number)
    layout.addWidget(surname, 5)
    layout.addWidget(first, 4)
    am.setFixedWidth(px(theme.STUDENT_AM_WIDTH))
    layout.addWidget(am)
    section.setFixedWidth(px(SECTION_WIDTH))
    layout.addWidget(section)
    layout.addWidget(tail)


class StudentRow(QWidget):
    def __init__(self, number: int, student: Student, panel: "StudentsPanel",
                 *, show_section: bool):
        super().__init__()
        self.setObjectName("studentRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.student = student
        self.setFixedHeight(px(38))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(px(6), 0, px(6), 0)
        layout.setSpacing(px(10))
        self.number = _label(str(number), "muted")
        self.number.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.surname = ElidedLabel(student.surname)
        self.first_name = ElidedLabel(student.first_name)
        self.am = ElidedLabel(student.am or "—")
        section_box = QWidget()
        section_row = QHBoxLayout(section_box)
        section_row.setContentsMargins(0, 0, 0, 0)
        self.section = _label(student.section, "sectionPill")
        self.section.setAlignment(Qt.AlignmentFlag.AlignCenter)
        section_row.addWidget(self.section, 0, Qt.AlignmentFlag.AlignLeft)
        section_box.setVisible(show_section)
        sid = student.id
        self.actions = {
            "edit": QAction(_menu_icon("edit"), "Επεξεργασία…"),
            "delete": QAction(_menu_icon("trash", theme.LIVE), "Διαγραφή…"),
        }
        self.actions["edit"].triggered.connect(lambda: panel.edit(sid))
        self.actions["delete"].triggered.connect(lambda: panel.delete(sid))
        self.menu_button = _menu_button(f"Ενέργειες για {student.full_name}",
                                        [self.actions["edit"], None, self.actions["delete"]])
        _student_columns(layout, self.number, self.surname, self.first_name, self.am,
                         section_box, self.menu_button)


def _scroll_list() -> tuple[QScrollArea, QVBoxLayout]:
    inner = QWidget()
    inner.setObjectName("studentsBody")
    column = QVBoxLayout(inner)
    column.setContentsMargins(0, 0, px(theme.SCROLL_GAP), 0)
    column.setSpacing(px(1))
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(inner)
    return area, column


class StudentsPanel(QWidget):
    """Οι δύο κάρτες (Τμήματα, Μαθητές) ή η κενή κατάσταση."""

    def __init__(self, store: MessagesStore, show: Callable[[QDialog], int],
                 importer: ImportFlow, allowed: Callable[[], bool] = lambda: True,
                 parent=None):
        super().__init__(parent)
        self.store = store
        self.students = Students(store)
        self.teachers = Teachers(store)
        self.importer = importer
        self.show_dialog = show
        #: False όσο η σελίδα είναι κλειδωμένη (καμία ενέργεια από μενού που έμεινε ανοιχτό).
        self.allowed = allowed
        self.selected = ""
        self.section_rows: list[SectionRow] = []
        self.rows: list[StudentRow] = []
        self.last_dialog: QDialog | None = None
        self._all: list[Student] = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        # Κύρια όψη: δύο κάρτες.
        self.main = QWidget()
        main = QHBoxLayout(self.main)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(px(theme.CARD_SPACING))
        outer.addWidget(self.main, 1)
        self.sections_card = QFrame()
        self.sections_card.setObjectName("card")
        self.sections_card.setFixedWidth(px(theme.SECTIONS_CARD))
        box = QVBoxLayout(self.sections_card)
        box.setContentsMargins(px(10), px(14), px(10), px(12))
        box.setSpacing(px(6))
        head = QHBoxLayout()
        head.setContentsMargins(px(8), 0, px(8), px(4))
        head.addWidget(_label(SECTIONS_TITLE, "cardTitle"))
        head.addStretch(1)
        self.year = _label("", "muted")
        head.addWidget(self.year)
        box.addLayout(head)
        self.sections_area, self.sections_box = _scroll_list()
        self.sections_box.setContentsMargins(0, 0, 0, 0)
        self.sections_box.setSpacing(px(2))
        box.addWidget(self.sections_area, 1)
        main.addWidget(self.sections_card)
        # Κάρτα μαθητών.
        self.card = QFrame()
        self.card.setObjectName("card")
        card = QVBoxLayout(self.card)
        card.setContentsMargins(px(18), px(14), px(12), px(12))
        card.setSpacing(px(6))
        header = QHBoxLayout()
        header.setSpacing(px(10))
        self.title = _label("", "cardTitle")
        header.addWidget(self.title)
        header.addStretch(1)
        header.addSpacing(px(10))
        self.import_button = import_button(IMPORT_TIP,
                                           lambda: self.run_import(si.SOURCE_SCHAPPS),
                                           lambda: self.run_import(si.SOURCE_MYSCHOOL))
        header.addWidget(self.import_button)
        self.search = _line_edit()
        self.search.setPlaceholderText(SEARCH_TEXT)
        self.search.setAccessibleName(SEARCH_TEXT)
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icons.icon("search", theme.TEXT_MUTED, size=px(theme.ICON)),
                              QLineEdit.ActionPosition.LeadingPosition)
        self.search.setMinimumWidth(px(160))
        self.search.setMaximumWidth(px(theme.STUDENT_SEARCH_WIDTH))
        self.search.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.search.textChanged.connect(lambda _t: self.render_students())
        header.addWidget(self.search)
        self.new_button = _button(NEW_TEXT, "primaryAction", "plus", theme.WHITE)
        self.new_button.clicked.connect(self.new)
        header.addWidget(self.new_button)
        card.addLayout(header)
        self.subtitle = _label("", "muted")
        self.subtitle.setWordWrap(True)
        card.addWidget(self.subtitle)
        self.head_row = QWidget()
        heads = QHBoxLayout(self.head_row)
        heads.setContentsMargins(px(6), px(6), px(6 + theme.SCROLL_GAP), 0)
        heads.setSpacing(px(10))
        self.section_head = _label("Τμήμα", "tableHead")
        spacer = QWidget()
        spacer.setFixedWidth(px(26))
        _student_columns(heads, QWidget(), *[_label(t, "tableHead") for t in HEADERS],
                         self.section_head, spacer)
        card.addWidget(self.head_row)
        self.list_area, self.list_box = _scroll_list()
        card.addWidget(self.list_area, 1)
        self.no_match = _label("", "muted")
        self.no_match.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.no_match.hide()
        card.addWidget(self.no_match)
        main.addWidget(self.card, 1)
        # Κενή κατάσταση.
        self.empty = QFrame()
        self.empty.setObjectName("card")
        empty = QVBoxLayout(self.empty)
        empty.setSpacing(px(14))
        empty.addStretch(1)
        circle = QLabel()
        circle.setObjectName("lockCircle")
        circle.setFixedSize(px(52), px(52))
        circle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        circle.setPixmap(icons.pixmap("import", theme.PRIMARY, px(26)))
        empty.addWidget(circle, 0, Qt.AlignmentFlag.AlignHCenter)
        empty.addWidget(_label(EMPTY_TEXT, "cardTitle"), 0, Qt.AlignmentFlag.AlignHCenter)
        buttons = QHBoxLayout()
        buttons.setSpacing(px(12))
        buttons.addStretch(1)
        self.empty_buttons = empty_buttons(lambda: self.run_import(si.SOURCE_SCHAPPS),
                                           lambda: self.run_import(si.SOURCE_MYSCHOOL))
        manual = _button(NEW_TEXT, "secondaryAction", "plus")
        manual.clicked.connect(self.new)
        self.empty_buttons.append(manual)
        for button in self.empty_buttons:
            buttons.addWidget(button)
        buttons.addStretch(1)
        empty.addLayout(buttons)
        empty.addStretch(2)
        outer.addWidget(self.empty, 1)

    # --- εμφάνιση -------------------------------------------------------------------
    def _clear(self, layout: QVBoxLayout, widgets: list) -> None:
        for widget in widgets:
            layout.removeWidget(widget)
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
        widgets.clear()
        while layout.count():
            layout.takeAt(0)

    def sections(self) -> list[str]:
        holders = {t.section for t in self._teachers if t.section and t.active}
        return sort_sections({s.section for s in self._all} | holders)

    def refresh(self) -> None:
        try:
            self._all = self.students.all()
            self._teachers = self.teachers.all()
            meta = self.students.meta()
        except MessagesError:
            self._all, self._teachers, meta = [], [], {}
        has = bool(self._all)
        self.main.setVisible(has)
        self.empty.setVisible(not has)
        self.year.setText(str(meta.get("year", "")))
        counts: dict[str, int] = {}
        for student in self._all:
            counts[student.section] = counts.get(student.section, 0) + 1
        holder = {t.section: short_name(t.surname, t.first_name)
                  for t in self._teachers if t.section and t.active}
        self._clear(self.sections_box, self.section_rows)
        sections = self.sections()
        for section in sections:
            row = SectionRow(section, holder.get(section, ""), counts.get(section, 0), self)
            self.sections_box.addWidget(row)
            self.section_rows.append(row)
        self.sections_box.addStretch(1)
        if self.selected not in sections:
            self.selected = sections[0] if sections else ""
        for row in self.section_rows:
            row.set_selected(row.section == self.selected)
        source = {"sch-apps": "sch-apps", "myschool": "myschool"}.get(meta.get("source", ""))
        text = f"Σύνολο σχολείου: {students_word(len(self._all))}"
        when = when_text(meta.get("imported_at"))
        if source and when:
            text += f" · τελευταία εισαγωγή από {source}, {when}"
        self.subtitle.setText(text)
        self.render_students()

    def select(self, section: str) -> None:
        self.selected = section
        if self.search.text():
            self.search.clear()     # το textChanged ξαναζωγραφίζει
        for row in self.section_rows:
            row.set_selected(row.section == section)
        self.render_students()

    def render_students(self) -> None:
        query = name_key(self.search.text())
        if query:
            found = [s for s in self._all
                     if query in name_key(f"{s.surname} {s.first_name}")
                     or query in name_key(f"{s.first_name} {s.surname}")
                     or (s.am and s.am.startswith(query))]
            shown = found[:SEARCH_LIMIT]
            self.title.setText(f"Αναζήτηση · {students_word(len(found))}")
        else:
            shown = [s for s in self._all if s.section == self.selected]
            self.title.setText(f"{self.selected} · {students_word(len(shown))}"
                               if self.selected else students_word(0))
        self.section_head.setVisible(bool(query))
        self._clear(self.list_box, self.rows)
        for number, student in enumerate(shown, 1):
            row = StudentRow(number, student, self, show_section=bool(query))
            self.list_box.addWidget(row)
            self.rows.append(row)
        self.list_box.addStretch(1)
        self.no_match.setText("Δεν βρέθηκαν μαθητές" if query else "Το τμήμα δεν έχει μαθητές")
        self.no_match.setVisible(not shown)

    def row(self, surname: str, first_name: str | None = None) -> StudentRow:
        for row in self.rows:
            if row.student.surname == surname and (first_name is None
                                                   or row.student.first_name == first_name):
                return row
        raise KeyError(surname)

    def section_row(self, section: str) -> SectionRow:
        for row in self.section_rows:
            if row.section == section:
                return row
        raise KeyError(section)

    # --- ενέργειες -----------------------------------------------------------------
    def _run(self, dialog: QDialog) -> bool:
        self.last_dialog = dialog
        accepted = self.show_dialog(dialog) == QDialog.DialogCode.Accepted
        if accepted:
            self.refresh()
        return accepted

    def new(self) -> bool:
        if not self.allowed():
            return False
        return self._run(StudentDialog(self.students, self.sections(),
                                       section=self.selected, parent=self))

    def edit(self, student_id: str) -> bool:
        if not self.allowed():
            return False
        try:
            student = self.students.get(student_id)
        except MessagesError as exc:
            return self._error("Επεξεργασία", exc)
        dialog = StudentDialog(self.students, self.sections(), student, parent=self)
        accepted = self._run(dialog)
        if accepted and dialog.result_student is not None and not self.search.text():
            self.select(dialog.result_student.section)
        return accepted

    def delete(self, student_id: str) -> bool:
        if not self.allowed():
            return False
        try:
            student = self.students.get(student_id)
        except MessagesError as exc:
            return self._error("Διαγραφή", exc)
        return self._run(DeleteStudentDialog(self.students, student, self))

    def _error(self, title: str, exc: Exception) -> bool:
        self.refresh()
        self.last_dialog = ErrorDialog(title, str(exc), self)
        self.show_dialog(self.last_dialog)
        return False

    def run_import(self, kind: str) -> bool:
        if not self.allowed():
            return False
        done = self.importer.students(kind, self)
        self.last_dialog = self.importer.last_dialog
        self.refresh()
        return done


__all__ = ["StudentsPanel", "StudentDialog", "DeleteStudentDialog", "SectionRow",
           "StudentRow", "short_name"]
