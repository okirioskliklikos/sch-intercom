"""Καρτέλα «Εκπαιδευτικοί» της σελίδας «Μηνύματα» (docs/anafores.md §3, §7).

Mockups: project files minimata/v1, v2 και v5 (εγκρίθηκαν 18/12/2026), ui-style.md §15β.
Πίνακας χωρίς γραμμές με Εκπαιδευτικός, Όνομα χρήστη, Τμήμα · Ρόλοι (pill και ετικέτες),
φίλτρο ρόλων (:mod:`director.qt_teacher_roles`), Τελευταία σύνδεση
και ⋮ ανά γραμμή (Επεξεργασία…, Νέος κωδικός…, Απενεργοποίηση/Ενεργοποίηση, Διαγραφή…).
Εισαγωγή από sch-apps (.data) ή myschool (CSV) με το κουμπί-εικονίδιο αριστερά του
«Νέος εκπαιδευτικός» (:mod:`director.qt_school_import`), κόκκινη ένδειξη «Τμήμα χωρίς
εκπαιδευτικό» για τμήματα με μαθητές χωρίς ενεργό εκπαιδευτικό.
"""
from __future__ import annotations

from datetime import datetime
from html import escape
from typing import Callable

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QCompleter, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QSizePolicy, QVBoxLayout, QWidget)

from director.messages_store import MessagesError
from director.qt_gui import ElidedLabel, px
from director.qt_maintenance import _Busy, _Dialog, _button, _label, _line_edit
from director.qt_security import _menu_button, _menu_icon
from director.qt_teacher_roles import (FIELD_ROLES, FILTER_SECTION, RoleChecks, RoleFilter,
                                       roles_cell, section_hint)
from director.teacher_roles import TeacherRoles
from director.teachers import (Teacher, Teachers, code_problem, last_login_text,
                               normalize_section, random_code, suggest_username)
from shared.ui import icons, theme

TITLE = "Εκπαιδευτικοί"
IMPORT_TIP = "Εισαγωγή εκπαιδευτικών"
NO_TEACHER_TEXT = "Τμήμα χωρίς εκπαιδευτικό: {}"
NEW_TEXT = "Νέος εκπαιδευτικός"
EMPTY_TEXT = "Δεν υπάρχουν εκπαιδευτικοί"
OFF_TAG = "Απενεργοποιημένος"
HEADERS = ("Εκπαιδευτικός", "Όνομα χρήστη", "Τμήμα · Ρόλοι", "Τελευταία είσοδος")
RANDOM_TEXT = "Νέος τυχαίος"
FIRST_LOGIN_NOTE = "Ο εκπαιδευτικός ορίζει δικό του κωδικό στην πρώτη σύνδεση."
NEXT_LOGIN_NOTE = "Ο εκπαιδευτικός ορίζει δικό του κωδικό στην επόμενη σύνδεση."
NO_SECTION = "—"

#: Πλάτη στηλών (px του mockup, κλιμακούμενα)· όνομα και σύνδεση μοιράζονται τα υπόλοιπα.
#: Η στήλη «Τμήμα · Ρόλοι» ήρθε με τους ρόλους (mockup roloi v1).
USERNAME_WIDTH = 150
SECTION_WIDTH = 235
NAME_STRETCH = 9
LOGIN_STRETCH = 10


def _random_button(edit):
    button = _button(RANDOM_TEXT, "secondaryAction", "restart", stroke=1.8)
    button.clicked.connect(lambda: edit.setText(random_code()))
    return button


def _note(text: str) -> QLabel:
    label = _label(text, "muted")
    label.setWordWrap(True)
    return label


def _pair(left: QWidget, right: QWidget) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setSpacing(px(14))
    row.addWidget(left, 1)
    row.addWidget(right, 1)
    return row


def _field_box(label: str, widget: QWidget) -> QWidget:
    box = QWidget()
    column = QVBoxLayout(box)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(px(4))
    column.addWidget(_label(label, "fieldLabel"))
    column.addWidget(widget)
    return box


class _ErrorDialog(_Dialog):
    def error_label(self) -> QLabel:
        self.error = _label("", "warnText")
        self.error.setWordWrap(True)
        self.error.hide()
        return self.error

    def fail(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()


class TeacherDialog(_ErrorDialog):
    """«Νέος εκπαιδευτικός» (με αρχικό κωδικό) ή «Επεξεργασία · Όνομα»."""

    def __init__(self, teachers: Teachers, teacher: Teacher | None = None, *,
                 confirm: Callable[[QDialog], int] | None = None, parent=None):
        title = NEW_TEXT if teacher is None else f"Επεξεργασία · {teacher.full_name}"
        super().__init__(title, parent)
        self.body.addStrut(px(theme.TEACHER_DIALOG_WIDTH) - 2 * px(15))
        self.teachers = teachers
        self.teacher = teacher
        self.confirm = confirm
        self.result_teacher: Teacher | None = None
        self.cancelled = False
        self.surname = _line_edit()
        self.first_name = _line_edit()
        self.username = _line_edit()
        # Ελεύθερο κείμενο με προτάσεις από τα τμήματα που υπάρχουν· η λίστα τμημάτων
        # έρχεται με την καρτέλα «Μαθητές».
        self.section = _line_edit()
        self.section.setPlaceholderText("χωρίς τμήμα")
        self.section.setMaxLength(8)
        completer = QCompleter(teachers.sections(), self.section)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.section.setCompleter(completer)
        if completer.model().rowCount():
            show_all = self.section.addAction(
                icons.icon("chevron_down", theme.TEXT_MUTED, size=px(theme.ICON)),
                QLineEdit.ActionPosition.TrailingPosition)
            show_all.setToolTip("Τμήματα")
            show_all.triggered.connect(lambda: (completer.setCompletionPrefix(""),
                                                completer.complete()))
        self.body.addLayout(_pair(_field_box("Επώνυμο", self.surname),
                                  _field_box("Όνομα", self.first_name)))
        self.body.addLayout(_pair(_field_box("Όνομα χρήστη", self.username),
                                  _field_box("Τμήμα", self.section)))
        # Ρόλοι (mockup roloi v1): κουτάκια· ο Υπεύθυνος τμήματος βγαίνει από το «Τμήμα».
        try:
            all_roles = TeacherRoles(teachers.store).all()
        except MessagesError:
            all_roles = []
        self.roles = RoleChecks(all_roles, teacher.roles if teacher else ())
        self.body.addWidget(_field_box(FIELD_ROLES, self.roles))
        self.section_hint = section_hint("")
        self.body.addWidget(self.section_hint)
        self.section.textChanged.connect(self._hint)
        self.code = None
        if teacher is None:
            self.code = _line_edit()
            self.code.setText(random_code())
            self.code.setMaxLength(8)
            self.field("Αρχικός κωδικός", self.code, _random_button(self.code))
            self.body.addWidget(_note(FIRST_LOGIN_NOTE))
            # Το όνομα χρήστη ακολουθεί το ονοματεπώνυμο μέχρι να το αλλάξει ο χρήστης.
            self._auto_username = True
            self.surname.textEdited.connect(self._suggest)
            self.first_name.textEdited.connect(self._suggest)
            self.username.textEdited.connect(self._manual_username)
        else:
            self._auto_username = False
            self.surname.setText(teacher.surname)
            self.first_name.setText(teacher.first_name)
            self.username.setText(teacher.username)
            self.section.setText(teacher.section)
            if not teacher.active:
                self.section.setEnabled(False)
                self.body.addWidget(_note("Ο λογαριασμός είναι απενεργοποιημένος: "
                                          "χωρίς τμήμα μέχρι να ενεργοποιηθεί."))
        self._hint()
        self.body.addWidget(self.error_label())
        self.cancel, self.ok = self.footer("Δημιουργία" if teacher is None else "Αποθήκευση")
        self.ok.clicked.connect(self.run)
        self.surname.setFocus()

    def reject(self) -> None:
        self.cancelled = True      # π.χ. κλείδωμα της σελίδας όσο ήταν ανοιχτή η ερώτηση
        super().reject()

    def _hint(self, _text: str = "") -> None:
        from director.qt_teacher_roles import SECTION_HINT
        section = normalize_section(self.section.text()) if self.section.isEnabled() else ""
        self.section_hint.setText(SECTION_HINT.format(section))
        self.section_hint.setVisible(bool(section))

    def _suggest(self, _text: str = "") -> None:
        if self._auto_username:
            self.username.setText(suggest_username(self.first_name.text(), self.surname.text(),
                                                   self.teachers.usernames()))

    def _manual_username(self, _text: str) -> None:
        self._auto_username = False

    def run(self) -> None:
        surname, first = self.surname.text(), self.first_name.text()
        username = self.username.text().strip().lower()
        section = normalize_section(self.section.text())
        own_id = self.teacher.id if self.teacher else None
        problem = self.teachers.problem(surname, first, username, section, except_id=own_id)
        if problem is None and self.code is not None:
            problem = code_problem(self.code.text())
        if problem:
            self.fail(problem)
            return
        holder = self.teachers.section_holder(section, own_id)
        if holder is not None and self.confirm is not None:
            question = SectionTakenDialog(section, holder, self)
            self.last_confirm = question
            if self.confirm(question) != QDialog.DialogCode.Accepted or self.cancelled:
                return      # «Άκυρο» ή η σελίδα κλείδωσε όσο ήταν ανοιχτή η ερώτηση
        try:
            with _Busy():
                if self.teacher is None:
                    self.result_teacher = self.teachers.add(surname, first, username, section,
                                                            self.code.text(),
                                                            roles=self.roles.value())
                else:
                    self.result_teacher = self.teachers.update(own_id, surname, first,
                                                               username, section,
                                                               roles=self.roles.value())
        except (MessagesError, OSError) as exc:
            self.fail(str(exc))
            return
        self.accept()


class SectionTakenDialog(_Dialog):
    """Ένας εκπαιδευτικός ανά τμήμα: επιβεβαίωση πριν περάσει το τμήμα σε άλλον."""

    def __init__(self, section: str, holder: Teacher, parent=None):
        super().__init__(f"Τμήμα {section}", parent)
        text = _label(f"Το τμήμα <b>{escape(section)}</b> το έχει ήδη ο λογαριασμός "
                      f"<b>{escape(holder.full_name)}</b>. Αν συνεχίσετε, εκείνος ο λογαριασμός "
                      "θα μείνει χωρίς τμήμα.")
        text.setWordWrap(True)
        text.setTextFormat(Qt.TextFormat.RichText)
        self.body.addWidget(text)
        self.cancel, self.ok = self.footer("Αλλαγή τμήματος")
        self.ok.clicked.connect(self.accept)
        self.cancel.setDefault(True)


class CodeDialog(_ErrorDialog):
    """«Νέος κωδικός · Όνομα»: νέος αρχικός κωδικός, αλλαγή στην επόμενη σύνδεση."""

    def __init__(self, teachers: Teachers, teacher: Teacher, parent=None):
        super().__init__(f"Νέος κωδικός · {teacher.full_name}", parent)
        self.body.addStrut(px(theme.TEACHER_DIALOG_WIDTH) - 2 * px(15))
        self.teachers = teachers
        self.teacher = teacher
        self.code = _line_edit()
        self.code.setText(random_code())
        self.code.setMaxLength(8)
        self.field("Νέος αρχικός κωδικός", self.code, _random_button(self.code))
        self.body.addWidget(_note(NEXT_LOGIN_NOTE))
        self.body.addWidget(self.error_label())
        self.cancel, self.ok = self.footer("Αλλαγή κωδικού")
        self.ok.clicked.connect(self.run)

    def run(self) -> None:
        problem = code_problem(self.code.text())
        if problem:
            self.fail(problem)
            return
        try:
            with _Busy():
                self.teachers.set_code(self.teacher.id, self.code.text())
        except (MessagesError, OSError) as exc:
            self.fail(str(exc))
            return
        self.accept()


class DeleteDialog(_ErrorDialog):
    def __init__(self, teachers: Teachers, teacher: Teacher, parent=None):
        super().__init__(f"Διαγραφή · {teacher.full_name}", parent)
        self.teachers = teachers
        self.teacher = teacher
        text = _label(f"Ο λογαριασμός <b>{escape(teacher.full_name)}</b> "
                      f"({escape(teacher.username)}) σβήνεται οριστικά και δεν μπορεί πια να "
                      "συνδεθεί. Αν θα χρειαστεί ξανά, προτιμήστε την απενεργοποίηση.")
        text.setWordWrap(True)
        text.setTextFormat(Qt.TextFormat.RichText)
        self.body.addWidget(text)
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
            self.teachers.delete(self.teacher.id)
        except (MessagesError, OSError) as exc:
            self.fail(str(exc))
            return
        self.accept()


class ErrorDialog(_Dialog):
    """Αποτυχία ενέργειας χωρίς δικό της διάλογο (π.χ. αποθήκευση στην απενεργοποίηση)."""

    def __init__(self, title: str, text: str, parent=None):
        super().__init__(title, parent)
        message = _label(f"Δεν έγινε η αλλαγή: {text}", "warnText")
        message.setWordWrap(True)
        self.body.addWidget(message)
        self.message = message
        row = QHBoxLayout()
        row.addStretch(1)
        self.ok = _button("Εντάξει", "primaryAction")
        self.ok.clicked.connect(self.accept)
        row.addWidget(self.ok)
        self.body.addSpacing(px(4))
        self.body.addLayout(row)


def _columns(layout: QHBoxLayout, name: QWidget, username: QWidget, section: QWidget,
             login: QWidget, tail: QWidget) -> None:
    layout.addWidget(name, NAME_STRETCH)
    username.setFixedWidth(px(USERNAME_WIDTH))
    layout.addWidget(username)
    section.setFixedWidth(px(SECTION_WIDTH))
    layout.addWidget(section)
    layout.addWidget(login, LOGIN_STRETCH)
    layout.addWidget(tail)


class TeacherRow(QWidget):
    def __init__(self, teacher: Teacher, panel: "TeachersPanel", now: datetime,
                 role_names: dict[str, str] | None = None):
        super().__init__()
        self.setObjectName("teacherRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setProperty("off", "false" if teacher.active else "true")
        self.teacher = teacher
        self.setFixedHeight(px(41))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(px(10), 0, px(6), 0)
        layout.setSpacing(px(10))
        name_box = QWidget()
        name_row = QHBoxLayout(name_box)
        name_row.setContentsMargins(0, 0, 0, 0)
        name_row.setSpacing(px(8))
        self.name = ElidedLabel(teacher.full_name)
        self.name.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        name_row.addWidget(self.name)
        self.tag = None
        if not teacher.active:
            self.tag = _label(OFF_TAG, "offTag")
            self.tag.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            name_row.addWidget(self.tag, 0, Qt.AlignmentFlag.AlignVCenter)
        info = panel.accounts.lock_info(teacher.username) if panel.accounts else None
        if info:
            locked = _label("Κλειδωμένος 15΄","warnText")
            room, pc, at = info
            from datetime import timedelta
            locked.setToolTip(f"5 λάθος κωδικοί · {at:%H:%M} από {room} · {pc} / Ξεκλειδώνει {at+timedelta(minutes=15):%H:%M} ή με «Νέος κωδικός…»")
            name_row.addWidget(locked)
        name_row.addStretch(1)
        self.username = ElidedLabel(teacher.username)
        names = role_names or {}
        self.role_names = [names[r] for r in teacher.roles if r in names]
        section_box = roles_cell(teacher.section, self.role_names)
        self.roles_box = section_box
        self.section = section_box.section
        online = panel.accounts.online(teacher.id) if panel.accounts else []
        self.login = ElidedLabel("● τώρα · " + " · ".join(online[0]) if online else last_login_text(teacher.last_login, now))
        if online:
            self.login.setStyleSheet("color:"+theme.CONNECTED)
        tid = teacher.id
        self.actions = {
            "edit": QAction(_menu_icon("edit"), "Επεξεργασία…"),
            "code": QAction(_menu_icon("key"), "Νέος κωδικός…"),
            "active": QAction(_menu_icon("pc_revoked") if teacher.active
                              else _menu_icon("check_circle"),
                              "Απενεργοποίηση" if teacher.active else "Ενεργοποίηση"),
            "delete": QAction(_menu_icon("trash", theme.LIVE), "Διαγραφή…"),
        }
        self.actions["edit"].triggered.connect(lambda: panel.edit(tid))
        self.actions["code"].triggered.connect(lambda: panel.new_code(tid))
        self.actions["active"].triggered.connect(lambda: panel.toggle_active(tid))
        self.actions["delete"].triggered.connect(lambda: panel.delete(tid))
        menu = [self.actions["edit"], self.actions["code"]]
        if online:
            action = QAction(_menu_icon("exit"), "Έξοδος τώρα")
            action.triggered.connect(lambda: panel.kick(tid))
            self.actions["kick"] = action
            menu.append(action)
        self.menu_button = _menu_button(f"Ενέργειες για {teacher.full_name}",
                                        menu + [self.actions["active"], None,self.actions["delete"]])
        _columns(layout, name_box, self.username, section_box, self.login, self.menu_button)


class TeachersPanel(QWidget):
    """Κάρτα με τον πίνακα (ή την κενή κατάσταση) και τα κουμπιά."""

    def __init__(self, teachers: Teachers, show: Callable[[QDialog], int],
                 now: Callable[[], datetime] = datetime.now,
                 allowed: Callable[[], bool] = lambda: True, importer=None, parent=None, accounts=None):
        super().__init__(parent)
        self.teachers = teachers
        self.accounts = accounts
        self.roles = TeacherRoles(teachers.store)
        #: :class:`director.qt_school_import.ImportFlow` (None = χωρίς εισαγωγή).
        self.importer = importer
        #: False όσο η σελίδα είναι κλειδωμένη: καμία ενέργεια (π.χ. από μενού ⋮ που
        #: έμεινε ανοιχτό ή καθυστερημένο κλικ) δεν ανοίγει διάλογο ούτε αλλάζει δεδομένα.
        self.allowed = allowed
        self.show_dialog = show
        self.now = now
        self.rows: list[TeacherRow] = []
        self.last_dialog: QDialog | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, px(theme.SCROLL_GAP), 0)
        self.card = QFrame()
        self.card.setObjectName("card")
        outer.addWidget(self.card, 1)
        box = QVBoxLayout(self.card)
        box.setContentsMargins(px(18), px(14), px(18), px(16))
        box.setSpacing(px(6))
        # Κεφαλίδα: τίτλος, «+ Νέος εκπαιδευτικός».
        self.header = QWidget()
        head = QHBoxLayout(self.header)
        head.setContentsMargins(0, 0, 0, px(4))
        self.title = _label(TITLE, "cardTitle")
        head.addWidget(self.title)
        head.addStretch(1)
        # Φίλτρο ρόλων (mockup roloi v1): Όλοι, Υπεύθυνοι τμήματος, κάθε ρόλος.
        self.role_filter = RoleFilter(lambda _key: self.refresh() if self.allowed() else None)
        head.addWidget(self.role_filter)
        self.import_button = None
        if importer is not None:
            from director.qt_school_import import import_button
            self.import_button = import_button(IMPORT_TIP, lambda: self.run_import("sch-apps"),
                                               lambda: self.run_import("myschool"))
            head.addWidget(self.import_button)
        self.new_button = _button(NEW_TEXT, "primaryAction", "plus", theme.WHITE)
        self.new_button.clicked.connect(self.new)
        head.addWidget(self.new_button)
        box.addWidget(self.header)
        # «⚠ Τμήμα χωρίς εκπαιδευτικό: Ε2» (τμήματα με μαθητές, χωρίς ενεργό εκπαιδευτικό).
        self.warning = QWidget()
        warn = QHBoxLayout(self.warning)
        warn.setContentsMargins(0, 0, 0, px(4))
        warn.setSpacing(px(6))
        warn_icon = QLabel()
        warn_icon.setPixmap(icons.pixmap("alert", theme.LIVE, px(theme.ICON)))
        warn.addWidget(warn_icon)
        self.warning_text = _label("", "warnText")
        warn.addWidget(self.warning_text, 1)
        self.warning.hide()
        box.addWidget(self.warning)
        # Επικεφαλίδες στηλών.
        self.head_row = QWidget()
        heads = QHBoxLayout(self.head_row)
        heads.setContentsMargins(px(10), 0, px(6), 0)
        heads.setSpacing(px(10))
        labels = [_label(text, "tableHead") for text in HEADERS]
        spacer = QWidget()
        spacer.setFixedWidth(px(26))
        _columns(heads, *labels, spacer)
        box.addWidget(self.head_row)
        self.list_box = QVBoxLayout()
        self.list_box.setSpacing(px(1))
        box.addLayout(self.list_box)
        box.addStretch(1)
        # Κενή κατάσταση.
        self.empty = QFrame()
        self.empty.setObjectName("card")
        # Στενό παράθυρο: η κάρτα ακολουθεί το πλάτος της περιοχής κύλισης.
        self.empty.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        empty = QVBoxLayout(self.empty)
        empty.setSpacing(px(14))
        empty.addStretch(1)
        circle = QLabel()
        circle.setObjectName("lockCircle")
        circle.setFixedSize(px(52), px(52))
        circle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        circle.setPixmap(icons.pixmap("import" if importer is not None else "new_identity",
                                      theme.PRIMARY, px(26)))
        empty.addWidget(circle, 0, Qt.AlignmentFlag.AlignHCenter)
        self.empty_text = _label(EMPTY_TEXT, "cardTitle")
        empty.addWidget(self.empty_text, 0, Qt.AlignmentFlag.AlignHCenter)
        self.empty_button = _button(NEW_TEXT, "secondaryAction", "plus")
        self.empty_button.clicked.connect(self.new)
        buttons = QHBoxLayout()
        buttons.setSpacing(px(12))
        buttons.addStretch(1)
        self.empty_import = []
        if importer is not None:
            from director.qt_school_import import empty_buttons
            self.empty_import = empty_buttons(lambda: self.run_import("sch-apps"),
                                              lambda: self.run_import("myschool"))
            for button in self.empty_import:
                buttons.addWidget(button)
        buttons.addWidget(self.empty_button)
        buttons.addStretch(1)
        empty.addLayout(buttons)
        empty.addStretch(2)
        outer.addWidget(self.empty, 1)
        self._normal_width = self.empty.minimumSizeHint().width()
        self._compact = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < self._normal_width
        if compact != self._compact:
            self._compact = compact
            for button in [*self.empty_import, self.empty_button]:
                button.setStyleSheet(f"padding: 0 {px(2)}px;" if compact else "")

    # --- εμφάνιση -------------------------------------------------------------------
    def refresh(self) -> None:
        for row in self.rows:
            self.list_box.removeWidget(row)
            row.hide()
            row.setParent(None)
            row.deleteLater()
        self.rows = []
        try:
            teachers = self.teachers.all()
            roles = self.roles.all()
            counts = self.roles.counts()
        except MessagesError:
            teachers, roles, counts = [], [], {}
        names = {role.id: role.name for role in roles}
        active = [t for t in teachers if t.active]
        self.role_filter.set_options(roles, counts, len(teachers),
                                     sum(1 for t in active if t.section))
        shown = self.filtered(teachers)
        now = self.now()
        for teacher in shown:
            row = TeacherRow(teacher, self, now, names)
            self.list_box.addWidget(row)
            self.rows.append(row)
        has = bool(teachers)
        if self.role_filter.value is None:
            self.title.setText(f"{TITLE} ({len(teachers)})")
        else:
            self.title.setText(f"{TITLE} ({len(shown)} από {len(teachers)})")
        try:
            missing = self.teachers.sections_without_teacher() if has else []
        except MessagesError:
            missing = []
        self.warning_text.setText(NO_TEACHER_TEXT.format(", ".join(missing)))
        self.warning.setVisible(bool(missing))
        self.card.setVisible(has)
        self.layout().setContentsMargins(0, 0, px(theme.SCROLL_GAP) if has else 0, 0)
        self.header.setVisible(has)
        self.head_row.setVisible(has)
        self.empty.setVisible(not has)

    def filtered(self, teachers: list[Teacher]) -> list[Teacher]:
        """Με το φίλτρο ρόλου: μόνο οι ενεργοί που τον έχουν (ή έχουν τμήμα)."""
        key = self.role_filter.value
        if key is None:
            return teachers
        if key == FILTER_SECTION:
            return [t for t in teachers if t.active and t.section]
        return [t for t in teachers if t.active and key in t.roles]

    def set_filter(self, key: str | None) -> None:
        self.role_filter.choose(key)

    def row(self, username: str) -> TeacherRow:
        for row in self.rows:
            if row.teacher.username == username:
                return row
        raise KeyError(username)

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
        return self._run(TeacherDialog(self.teachers, confirm=self.show_dialog, parent=self))

    def edit(self, teacher_id: str) -> bool:
        if not self.allowed():
            return False
        return self._run(TeacherDialog(self.teachers, self.teachers.get(teacher_id),
                                       confirm=self.show_dialog, parent=self))

    def new_code(self, teacher_id: str) -> bool:
        if not self.allowed():
            return False
        teacher = self.teachers.get(teacher_id)
        done = self._run(CodeDialog(self.teachers, teacher, self))
        if done and self.accounts:
            self.accounts.work.submit(self.accounts.unlock, teacher.username, notify=True)
            self.accounts.work.submit(self.accounts.kick, teacher_id,"password")
            self.refresh()
        return done

    def kick(self,teacher_id):
        if self.allowed() and self.accounts:
            self.accounts.work.submit(self.accounts.kick, teacher_id)
            self.refresh()

    def delete(self, teacher_id: str) -> bool:
        if not self.allowed():
            return False
        return self._run(DeleteDialog(self.teachers, self.teachers.get(teacher_id), self))

    def run_import(self, kind: str) -> bool:
        """Εισαγωγή από sch-apps ή myschool (προεπισκόπηση, μετά λίστα αρχικών κωδικών)."""
        if not self.allowed() or self.importer is None:
            return False
        done = self.importer.teachers(kind, self)
        self.last_dialog = self.importer.last_dialog
        self.refresh()
        return done

    def toggle_active(self, teacher_id: str) -> bool:
        """Απενεργοποίηση/Ενεργοποίηση από το ⋮· αν δεν αποθηκευτεί, μήνυμα σφάλματος."""
        if not self.allowed():
            return False
        active = next((row.teacher.active for row in self.rows
                       if row.teacher.id == teacher_id), True)
        try:
            self.teachers.set_active(teacher_id, not active)
        except (MessagesError, OSError) as exc:
            self.refresh()
            self.last_dialog = ErrorDialog("Απενεργοποίηση" if active else "Ενεργοποίηση",
                                           str(exc), self)
            self.show_dialog(self.last_dialog)
            return False
        self.refresh()
        return True


__all__ = ["TeachersPanel", "TeacherDialog", "CodeDialog", "DeleteDialog",
           "SectionTakenDialog", "ErrorDialog", "TITLE"]
