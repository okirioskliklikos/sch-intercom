"""Σελίδα «Μηνύματα» του Manager και ο διακόπτης της στη Ρυθμίσεις → Εμφάνιση.

Mockups: project files minimata/v1–v5, docs/mockups/minimata-*.png (αποφάσεις χρήστη
18/12/2026). Αυτό το πρώτο κομμάτι (υποδομή) έχει:

- το κλείδωμα της σελίδας: κωδικός για να ανοίξει, ξανά κλειδωμένη μετά από 4 λεπτά
  αδράνειας στην εφαρμογή ή με το «Κλείδωμα»·
- την καρτέλα «Ρυθμίσεις» με την αλλαγή κωδικού σελίδας·
- την κάρτα «Μηνύματα» της Εμφάνισης (ενεργοποίηση ορίζει κωδικό, απενεργοποίηση τον ζητά).

2ο κομμάτι: η καρτέλα «Εκπαιδευτικοί» (``director/qt_teachers.py``).
3ο κομμάτι: η καρτέλα «Μαθητές» (``director/qt_students.py``) και η εισαγωγή από sch-apps /
myschool για μαθητές και εκπαιδευτικούς (``director/qt_school_import.py``).

Οι υπόλοιπες καρτέλες (Αναφορές, Συζητήσεις, Έγγραφα, Μαθητές) μπαίνουν
στη σειρά :data:`TAB_ORDER` όταν υλοποιηθούν, η καθεμιά στο δικό της PR.
"""
from __future__ import annotations

import time
from typing import Callable

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QMenu, QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from director.messages_store import (MessagesError, MessagesStore, TEXT_WRONG, WrongPassword,
                                     password_problem, MIN_PASSWORD)
from director.qt_gui import current_metrics, fit_tab_text, px
from director.qt_school_import import ImportFlow
from director.qt_students import StudentsPanel
from director.qt_teachers import TeachersPanel
from director.qt_teacher_roles import RolesCard, RolesDialog
from director.teacher_roles import TeacherRoles
from director.teachers import Teachers
from director.qt_maintenance import (KeyValues, _Busy, _Dialog, _button, _card, _eye_action,
                                     _label, _line_edit, _scroll, align_kv_labels)
from shared.ui import icons, theme

PAGE_TITLE = "Μηνύματα"
TAB_REPORTS = "Αναφορές"
TAB_CHATS = "Συζητήσεις"
TAB_DOCUMENTS = "Έγγραφα"
TAB_STUDENTS = "Μαθητές"
TAB_TEACHERS = "Εκπαιδευτικοί"
TAB_SETTINGS = "Ρυθμίσεις"
#: Τελική σειρά καρτελών (αποφάσεις χρήστη 18/12/2026).
TAB_ORDER = [TAB_REPORTS, TAB_CHATS, TAB_DOCUMENTS, TAB_STUDENTS, TAB_TEACHERS, TAB_SETTINGS]
#: Αυτόματο κλείδωμα της σελίδας (απόφαση χρήστη 9/12/2026).
LOCK_SECONDS = 4 * 60

TEXT_LOCKED = "Τα Μηνύματα είναι κλειδωμένα"
TEXT_UNLOCK = "Ξεκλείδωμα"
TEXT_LOCK = "Κλείδωμα"
TEXT_CHANGE = "Αλλαγή κωδικού…"
TEXT_LOCK_RULE = "μετά από 4 λεπτά αδράνειας ή με το «Κλείδωμα»"
TEXT_LOST = "Αν χαθεί ο κωδικός, τα δεδομένα των Μηνυμάτων δεν ανακτώνται."
SWITCH_TITLE = "Μηνύματα"
SWITCH_TEXT = "Μηνύματα (Αναφορές και Συζητήσεις)"
SWITCH_NOTE = ("Όταν είναι ανενεργά, η σελίδα κρύβεται από το μενού και από τους "
               "υπολογιστές των αιθουσών. Τα δεδομένα μένουν.")
ENABLE_TITLE = "Ενεργοποίηση Μηνυμάτων"
DISABLE_TITLE = "Απενεργοποίηση Μηνυμάτων"
CHANGE_TITLE = "Αλλαγή κωδικού σελίδας"
FIELD_PASSWORD = "Κωδικός Μηνυμάτων"

_ACTIVITY = {QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.KeyPress,
             QEvent.Type.Wheel, QEvent.Type.TouchBegin}


def _date(value) -> str:
    return value.strftime("%d/%m/%Y") if value is not None else "—"


class _PasswordDialog(_Dialog):
    """Διάλογος με πεδία κωδικού, κείμενο λάθους και κουμπιά (κοινά μέρη)."""

    def __init__(self, title: str, parent=None):
        super().__init__(title, parent)
        self.edits = []

    def password_field(self, label: str):
        edit = _line_edit(password=True)
        _eye_action(edit)
        self.field(label, edit)
        self.edits.append(edit)
        return edit

    def error_label(self) -> QLabel:
        self.error = _label("", "warnText")
        self.error.setWordWrap(True)
        self.error.hide()
        return self.error

    def fail(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()

    def clear(self) -> None:
        for edit in self.edits:
            edit.clear()


class EnableDialog(_PasswordDialog):
    """Ενεργοποίηση: νέος κωδικός (πρώτη φορά) ή ο υπάρχων (τα δεδομένα υπάρχουν ήδη)."""

    def __init__(self, store: MessagesStore, parent=None):
        super().__init__(ENABLE_TITLE, parent)
        self.store = store
        self.existing = store.exists()
        if self.existing:
            self.body.addWidget(_label("Δώστε τον κωδικό της σελίδας «Μηνύματα»."))
            self.password = self.password_field(FIELD_PASSWORD)
            self.repeat = None
        else:
            self.body.addWidget(_label("Ορίστε τον κωδικό της σελίδας «Μηνύματα»."))
            self.password = self.password_field(
                f"Κωδικός (τουλάχιστον {MIN_PASSWORD} χαρακτήρες)")
            self.repeat = self.password_field("Ξανά ο κωδικός")
            lost = _label(TEXT_LOST, "warnText")
            lost.setWordWrap(True)
            self.body.addWidget(lost)
        self.body.addWidget(self.error_label())
        self.cancel, self.ok = self.footer("Ενεργοποίηση")
        self.ok.clicked.connect(self.run)

    def run(self) -> None:
        password = self.password.text()
        try:
            with _Busy():
                if self.existing:
                    self.store.unlock(password)
                else:
                    problem = password_problem(password, self.repeat.text())
                    if problem:
                        self.fail(problem)
                        return
                    self.store.create(password)
        except WrongPassword:
            self.fail(TEXT_WRONG)
            return
        except (MessagesError, OSError) as exc:
            self.fail(str(exc))
            return
        self.clear()
        self.accept()


class DisableDialog(_PasswordDialog):
    def __init__(self, store: MessagesStore, parent=None):
        super().__init__(DISABLE_TITLE, parent)
        self.store = store
        text = _label(SWITCH_NOTE.replace("Όταν είναι ανενεργά, η", "Η"))
        text.setWordWrap(True)
        self.body.addWidget(text)
        self.password = self.password_field(FIELD_PASSWORD)
        self.body.addWidget(self.error_label())
        self.cancel, self.ok = self.footer("Απενεργοποίηση")
        self.ok.clicked.connect(self.run)

    def run(self) -> None:
        try:
            with _Busy():
                correct = self.store.check_password(self.password.text())
        except (MessagesError, OSError) as exc:
            self.fail(str(exc))
            return
        if not correct:
            self.fail(TEXT_WRONG)
            return
        submit = getattr(self.store, "submit_forget", None)
        try:
            if submit:
                submit(self.store.forget).result()
            else:
                self.store.forget()
        except (MessagesError, OSError) as exc:
            self.fail(str(exc))
            return
        self.clear()
        self.accept()


class ChangePasswordDialog(_PasswordDialog):
    def __init__(self, store: MessagesStore, parent=None):
        super().__init__(CHANGE_TITLE, parent)
        self.store = store
        self.current = self.password_field("Τρέχων κωδικός")
        self.new = self.password_field(f"Νέος κωδικός (τουλάχιστον {MIN_PASSWORD} χαρακτήρες)")
        self.repeat = self.password_field("Ξανά ο νέος κωδικός")
        lost = _label(TEXT_LOST, "warnText")
        lost.setWordWrap(True)
        self.body.addWidget(lost)
        self.body.addWidget(self.error_label())
        self.cancel, self.ok = self.footer("Αλλαγή κωδικού")
        self.ok.clicked.connect(self.run)

    def run(self) -> None:
        problem = password_problem(self.new.text(), self.repeat.text())
        if problem:
            self.fail(problem)
            return
        try:
            with _Busy():
                self.store.change_password(self.current.text(), self.new.text())
        except WrongPassword:
            self.fail("Λάθος τρέχων κωδικός")
            return
        except (MessagesError, OSError) as exc:
            self.fail(str(exc))
            return
        self.clear()
        self.accept()


def _depth(widget: QWidget) -> int:
    depth = 0
    while widget.parentWidget() is not None:
        widget = widget.parentWidget()
        depth += 1
    return depth


class _ActivityFilter(QObject):
    """Κάθε κίνηση ή πλήκτρο στην εφαρμογή μετρά ως δραστηριότητα (κλείδωμα 4 λεπτών)."""

    def __init__(self, touch: Callable[[], None]):
        super().__init__()
        self.touch = touch

    def eventFilter(self, _watched, event) -> bool:   # noqa: N802 (Qt)
        if event.type() in _ACTIVITY:
            self.touch()
        return False


class MessagesPage(QWidget):
    """Κλειδωμένη οθόνη ή καρτέλες. Η υπηρεσία (``store``) μένει ανοιχτή και όταν
    η σελίδα κλειδώνει: το κλείδωμα αφορά μόνο ό,τι φαίνεται στην οθόνη."""

    def __init__(self, store: MessagesStore, *, clock: Callable[[], float] = time.monotonic,
                 dialog_hook: Callable[[QDialog], None] | None = None,
                 lock_seconds: float = LOCK_SECONDS, import_options: dict | None = None,
                 parent=None, accounts=None):
        super().__init__(parent)
        self.accounts = accounts
        self.store = store
        self.clock = clock
        self.dialog_hook = dialog_hook
        self.lock_seconds = lock_seconds
        self.last_activity = clock()
        # Υλοποιημένες καρτέλες, με τη σειρά του TAB_ORDER.
        self.tab_names = [TAB_CHATS, TAB_STUDENTS, TAB_TEACHERS, TAB_SETTINGS]
        self.teachers = Teachers(store)
        #: Εισαγωγή από sch-apps / myschool· ``import_options`` (δοκιμές): choose_path,
        #: printer, iterations.
        self.importer = ImportFlow(store, self._show, allowed=lambda: not self.locked,
                                   **(import_options or {}))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.views = QStackedWidget()
        layout.addWidget(self.views)
        self.views.addWidget(self._build_locked())
        self.views.addWidget(self._build_open())
        self.lock()
        self._filter = _ActivityFilter(self.touch)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self._filter)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(1000)
        self.destroyed.connect(lambda *_: self._remove_filter())

    def _remove_filter(self) -> None:
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self._filter)

    # --- κατασκευή -----------------------------------------------------------
    def _build_locked(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        # Το πρότυπο Συζητήσεων μετρήθηκε στη βασική γραμματοσειρά 12 pt.
        scale = current_metrics().base_pt / theme.FONT_MIN_PT

        def scaled(value):
            return round(value * scale)

        outer.setContentsMargins(0, scaled(121), 0, 0)
        card = QFrame()
        card.setObjectName("card")
        card.setFixedWidth(scaled(440))
        box = QVBoxLayout(card)
        box.setContentsMargins(scaled(30), scaled(28), scaled(30), scaled(26))
        box.setSpacing(scaled(14))
        circle = QLabel()
        circle.setObjectName("lockCircle")
        size = scaled(56)
        circle.setFixedSize(size, size)
        circle.setStyleSheet(f"border-radius:{size // 2}px;")
        circle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        circle.setPixmap(icons.pixmap("lock", theme.PRIMARY, scaled(28)))
        box.addWidget(circle, 0, Qt.AlignmentFlag.AlignHCenter)
        title = _label(TEXT_LOCKED, "cardTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("letter-spacing: 0.6px;")
        title.setMinimumHeight(scaled(24))
        box.addWidget(title)
        self.password = _line_edit(password=True)
        self.password.setAccessibleName(FIELD_PASSWORD)
        _eye_action(self.password)
        self.password.returnPressed.connect(self.try_unlock)
        self.password.textChanged.connect(lambda _t: self.error.hide())
        box.addWidget(self.password)
        self.error = _label(TEXT_WRONG, "warnText")
        self.error.hide()
        box.addWidget(self.error)
        self.unlock_button = _button(TEXT_UNLOCK, "primaryAction")
        self.unlock_button.clicked.connect(self.try_unlock)
        self.unlock_button.setStyleSheet("letter-spacing:0.45px;")
        height = scaled(38) - 2
        # Το ύψος του πεδίου δεν πρέπει να περνά στο κουμπί εμφάνισης κωδικού.
        size = f"min-height:{height}px;max-height:{height}px;"
        self.password.setStyleSheet(f"QLineEdit#field {{ {size} }}")
        self.unlock_button.setStyleSheet(self.unlock_button.styleSheet() + size)
        box.addWidget(self.unlock_button)
        outer.addWidget(card, 0, Qt.AlignmentFlag.AlignHCenter)
        outer.addStretch(1)
        return page

    def _build_open(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(px(theme.CARD_SPACING))
        tabs = QHBoxLayout()
        self.tab_buttons: dict[str, QPushButton] = {}
        for name in self.tab_names:
            button = QPushButton(name)
            button.setObjectName("tab")
            button.setCheckable(True)
            fit_tab_text(button)
            button.clicked.connect(lambda _=False, name=name: self.show_tab(name))
            tabs.addWidget(button)
            self.tab_buttons[name] = button
        tabs.addStretch(1)
        self.lock_button = _button(TEXT_LOCK, "pill", "lock", stroke=1.8)
        self.lock_button.clicked.connect(self.lock)
        tabs.addWidget(self.lock_button)
        column.addLayout(tabs)
        self.stack = QStackedWidget()
        column.addWidget(self.stack, 1)
        from director.qt_chats import ManagerChats
        self.chats_panel = ManagerChats(self)
        self.stack.addWidget(self.chats_panel)
        self.students_panel = StudentsPanel(self.store, self._show, self.importer,
                                            allowed=lambda: not self.locked)
        self.stack.addWidget(self.students_panel)
        self.teachers_panel = TeachersPanel(self.teachers, self._show,
                                            allowed=lambda: not self.locked,
                                            importer=self.importer, accounts=self.accounts)
        self.stack.addWidget(_scroll(self.teachers_panel))
        self.stack.addWidget(_scroll(self._build_settings()))
        self.show_tab(self.tab_names[0])
        return page

    def _build_settings(self) -> QWidget:
        body = QWidget()
        body.setObjectName("messagesBody")
        grid = QHBoxLayout(body)
        grid.setContentsMargins(0, 0, px(theme.SCROLL_GAP), 0)
        grid.setSpacing(px(theme.CARD_SPACING))
        card, layout = _card("Κωδικός σελίδας")
        self.password_card = card
        self.facts = KeyValues()
        self.facts.add("changed", "Τελευταία αλλαγή")
        self.facts.add("lock", "Κλείδωμα")
        self.facts.set("lock", TEXT_LOCK_RULE)
        self.facts.values["lock"].setWordWrap(True)
        layout.addLayout(self.facts)
        row = QHBoxLayout()
        row.addStretch(1)
        self.change_button = _button(TEXT_CHANGE, "secondaryAction", "key")
        self.change_button.clicked.connect(self.change_password)
        row.addWidget(self.change_button)
        layout.addSpacing(px(4))
        layout.addLayout(row)
        card.setFixedWidth(px(theme.MAINTENANCE_CARD))
        align_kv_labels(card)
        column = QVBoxLayout()
        column.addWidget(card)
        # Διατηρούμε τους ήδη εγκεκριμένους ρόλους, κάτω από τον κωδικό.
        self.roles_card = RolesCard(TeacherRoles(self.store), self.manage_roles)
        self.roles_card.setFixedWidth(px(theme.MAINTENANCE_CARD))
        column.addWidget(self.roles_card)
        column.addStretch(1)
        grid.addLayout(column)
        from director.qt_teaching_hours import HoursCard
        self.hours_card = HoursCard(self.store,self._show)
        self.hours_card.setFixedWidth(px(theme.MAINTENANCE_CARD))
        right = QVBoxLayout()
        right.addWidget(self.hours_card)
        right.addStretch(1)
        grid.addLayout(right)
        grid.addStretch(1)
        return body

    # --- καρτέλες ------------------------------------------------------------
    def show_tab(self, name: str) -> None:
        for key, button in self.tab_buttons.items():
            button.setChecked(key == name)
        self.stack.setCurrentIndex(self.tab_names.index(name))
        gap = 10 if name == TAB_CHATS else theme.CARD_SPACING
        self.stack.parentWidget().layout().setSpacing(px(gap))
        if name == TAB_STUDENTS:
            self.students_panel.refresh()
        if name == TAB_TEACHERS:
            self.teachers_panel.refresh()
        if name == TAB_SETTINGS:
            self.facts.set("changed", _date(self.store.password_changed()))
            self.roles_card.refresh()
            self.hours_card.refresh()

    @property
    def current_tab(self) -> str:
        return self.tab_names[self.stack.currentIndex()]

    # --- κλείδωμα ------------------------------------------------------------
    @property
    def locked(self) -> bool:
        return self.views.currentIndex() == 0

    def lock(self) -> None:
        self.close_dialogs()
        if hasattr(self, "teachers_panel"):
            self.teachers_panel.role_filter.value = None   # ξεκλείδωμα: χωρίς φίλτρο
        self.password.clear()
        self.error.hide()
        self.views.setCurrentIndex(0)
        self.password.setFocus()
        if hasattr(self,"chats_panel"):
            self.chats_panel.select(None)
            self.chats_panel.search.clear()

    def close_dialogs(self) -> None:
        """Κλείδωμα: κάθε διάλογος της σελίδας (και οι ένθετοι, π.χ. η επιβεβαίωση τμήματος
        μέσα στην «Επεξεργασία») ακυρώνεται και τα πεδία του αδειάζουν, ώστε ένας ανοιχτός
        «Νέος κωδικός» να μη μένει διαθέσιμος μετά τα 4 λεπτά."""
        dialogs = self.findChildren(QDialog)
        # Πρώτα οι πιο εσωτερικοί: το exec() του ένθετου τελειώνει πριν από του γονέα του.
        dialogs.sort(key=_depth, reverse=True)
        for dialog in dialogs:
            for edit in dialog.findChildren(QLineEdit):
                edit.clear()
            if dialog.isVisible():
                dialog.reject()
        # Και τα αναδυόμενα μενού ⋮ (QMenu, όχι QDialog): κλείνουν, ώστε καμία ενέργειά τους
        # να μη γίνει μετά το κλείδωμα. Οι ενέργειες ελέγχουν επιπλέον ``locked``.
        for menu in self.findChildren(QMenu):
            if menu.isVisible():
                menu.close()

    def try_unlock(self) -> bool:
        try:
            with _Busy():
                ok = self.store.check_password(self.password.text())
                if ok and not self.store.unlocked:
                    # Το κλειδί του υπολογιστή χάθηκε (π.χ. άλλος λογαριασμός Windows):
                    # ο κωδικός ανοίγει και την υπηρεσία και το ξαναγράφει.
                    self.store.unlock(self.password.text())
        except (MessagesError, OSError) as exc:
            self.error.setText(str(exc))
            self.error.show()
            return False
        if not ok:
            self.error.setText(TEXT_WRONG)
            self.error.show()
            self.password.selectAll()
            return False
        self.password.clear()
        self.error.hide()
        self.touch()
        self.views.setCurrentIndex(1)
        # Πάντα η πρώτη καρτέλα (Μαθητές), όχι όποια ήταν ανοιχτή στο κλείδωμα.
        self.show_tab(self.tab_names[0])
        if self.chats_panel.service:
            self.chats_panel.service.changed()
        return True

    def touch(self) -> None:
        self.last_activity = self.clock()

    def poll(self) -> None:
        if not self.locked and self.clock() - self.last_activity >= self.lock_seconds:
            self.lock()
        if not self.locked and self.current_tab == TAB_TEACHERS and self.accounts:
            signature = [(r.teacher.id, self.accounts.online(r.teacher.id), self.accounts.lock_info(r.teacher.username)) for r in self.teachers_panel.rows]
            if signature != getattr(self, "_account_signature", None):
                self._account_signature = signature
                self.teachers_panel.refresh()

    def shown(self) -> None:
        """Από το μενού: φρέσκια οθόνη κωδικού με εστίαση στο πεδίο."""
        self.poll()
        if self.locked:
            self.password.setFocus()

    # --- ενέργειες -----------------------------------------------------------
    def _show(self, dialog: QDialog) -> int:
        if self.dialog_hook is not None:
            self.dialog_hook(dialog)
            return dialog.result()
        return dialog.exec()

    def manage_roles(self) -> bool:
        """«Διαχείριση ρόλων…»: νέος, μετονομασία, διαγραφή (οι ένθετοι διάλογοι
        περνούν κι αυτοί από το ``_show``, ώστε να κλείνουν με το κλείδωμα)."""
        if self.locked:
            return False

        def heads() -> int:
            return sum(1 for t in self.teachers.all() if t.active and t.section)

        dialog = RolesDialog(TeacherRoles(self.store), self._show, heads,
                             allowed=lambda: not self.locked, parent=self)
        self.last_dialog = dialog
        self.roles_dialog = dialog
        self._show(dialog)
        if not self.locked:
            self.roles_card.refresh()
            self.teachers_panel.refresh()
        return dialog.changed

    def change_password(self) -> bool:
        dialog = ChangePasswordDialog(self.store, self)
        self.last_dialog = dialog
        accepted = self._show(dialog) == QDialog.DialogCode.Accepted
        if accepted:
            self.show_tab(TAB_SETTINGS)
        return accepted


def build_switch_card(store: MessagesStore, enabled: bool,
                      on_change: Callable[[bool], None],
                      show: Callable[[QDialog], int], parent: QWidget) -> tuple[QFrame, QCheckBox]:
    """Κάρτα «Μηνύματα» της Ρυθμίσεις → Εμφάνιση. Η αλλαγή γίνεται μόνο αν ο διάλογος
    (νέος/υπάρχων κωδικός ή κωδικός απενεργοποίησης) πετύχει· αλλιώς το κουτάκι γυρίζει."""
    card, layout = _card(SWITCH_TITLE)
    check = QCheckBox(SWITCH_TEXT)
    check.setChecked(enabled)
    layout.addWidget(check)
    note = _label(SWITCH_NOTE, "muted")
    note.setWordWrap(True)
    layout.addWidget(note)

    def toggled(wanted: bool) -> None:
        dialog = EnableDialog(store, parent) if wanted else DisableDialog(store, parent)
        card.last_dialog = dialog
        if show(dialog) == QDialog.DialogCode.Accepted:
            on_change(wanted)
            return
        check.blockSignals(True)
        check.setChecked(not wanted)
        check.blockSignals(False)

    check.toggled.connect(toggled)
    return card, check


__all__ = ["MessagesPage", "build_switch_card", "EnableDialog", "DisableDialog",
           "ChangePasswordDialog", "PAGE_TITLE", "TAB_ORDER", "LOCK_SECONDS"]
