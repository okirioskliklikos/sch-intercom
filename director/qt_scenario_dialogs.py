"""Διάλογοι σελίδας «Σενάρια»: Παύση προγραμματισμού (mockup senaria/vivliothiki-pafsi) και
Εξαιρέσεις (mockup senaria/exaireseis/v3, αποφάσεις x1–x3).

Εξαιρέσεις: **μία κοινή λίστα** περιόδων για όλα τα προγραμματισμένα σενάρια· σε κάθε σενάριο
τσεκάρονται όσες ισχύουν. Ημερομηνίες ΗΗ/ΜΜ χωρίς χρονιά (24/12 – 07/01 περνά την αλλαγή
χρονιάς)· οι κινητές γιορτές αλλάζουν με το χέρι κάθε χρονιά (κλικ στη γραμμή). Καμία γραμμή
δεν «γκριζάρει» επειδή πέρασε (x2).
"""
from __future__ import annotations

from collections.abc import Callable
import copy
from datetime import date, timedelta
import html

from PySide6.QtCore import QDate, QSize, Qt
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QDateEdit, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QRadioButton,
                               QToolButton, QVBoxLayout)

from director.qt_maintenance import _Dialog
from shared import scenario as sc
from shared.ui import icons, theme

EXCEPTIONS_TITLE = "Εξαιρέσεις"
ADD_EXCEPTION = "Εξαίρεση"
SAVE_ROW = "Αποθήκευση"
DELETE_TITLE = "Διαγραφή περιόδου"

PAUSE_TITLE = "Παύση"
PAUSE_FOREVER = "Μέχρι να την αναιρέσω"
PAUSE_UNTIL = "Έως και"
PAUSE_ACCEPT = "Παύση"


class PauseDialog(_Dialog):
    """«Παύση…» προγραμματισμένου σεναρίου. ``value()`` → "forever" ή ISO ημερομηνία."""

    def __init__(self, scenario: dict | None, parent=None, *, today: date | None = None):
        name = scenario["name"] if scenario else ""
        super().__init__(f"{PAUSE_TITLE} · {name}" if name else PAUSE_TITLE, parent)
        today = today or date.today()
        self.forever = QRadioButton(PAUSE_FOREVER)
        self.until = QRadioButton(PAUSE_UNTIL)
        group = QButtonGroup(self)
        group.addButton(self.forever)
        group.addButton(self.until)
        self.until.setChecked(True)
        self.body.addWidget(self.forever)
        row = QHBoxLayout()
        row.addWidget(self.until)
        self.date = QDateEdit()
        self.date.setObjectName("field")
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat("dd/MM/yyyy")
        start = today + timedelta(days=7)
        self.date.setMinimumDate(QDate(today.year, today.month, today.day))
        self.date.setDate(QDate(start.year, start.month, start.day))
        self.until.toggled.connect(self.date.setEnabled)
        self.date.dateChanged.connect(lambda _d: self.until.setChecked(True))
        row.addWidget(self.date)
        row.addStretch(1)
        self.body.addLayout(row)
        _cancel, accept = self.footer(PAUSE_ACCEPT)
        accept.clicked.connect(self.accept)

    def value(self) -> str:
        if self.forever.isChecked():
            return "forever"
        d = self.date.date()
        return date(d.year(), d.month(), d.day()).isoformat()


def _px(value: float) -> int:
    from director.qt_gui import px
    return px(value)


def period_text(entry: dict) -> str:
    """«28/10» ή «24/12 – 07/01»."""
    return entry["from"] if not entry.get("to") or entry["to"] == entry["from"] else \
        f"{entry['from']} – {entry['to']}"


class _ExceptionRow(QFrame):
    """Γραμμή: τσεκ, περίοδος, περιγραφή, ✕ (στο πέρασμα του ποντικιού)."""

    def __init__(self, dialog: "ExceptionsDialog", entry: dict):
        super().__init__()
        self.setObjectName("exRow")
        self.dialog = dialog
        self.entry = entry
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(_px(12), _px(6), _px(8), _px(6))
        layout.setSpacing(_px(12))
        self.check = QCheckBox()
        self.check.setChecked(entry["id"] in dialog.ticked_ids)
        self.check.toggled.connect(lambda on: dialog.tick(entry["id"], on))
        layout.addWidget(self.check)
        dates = QLabel(period_text(entry))
        dates.setMinimumWidth(_px(140))
        layout.addWidget(dates)
        text = QLabel(entry.get("text", ""))
        text.setMinimumWidth(1)
        layout.addWidget(text, 1)
        self.delete = QToolButton()
        self.delete.setObjectName("rowMenu")
        self.delete.setIcon(icons.icon("close", theme.TEXT_MUTED, size=_px(14)))
        self.delete.setIconSize(QSize(_px(14), _px(14)))
        self.delete.setToolTip("Διαγραφή…")
        self.delete.setCursor(Qt.CursorShape.PointingHandCursor)
        self.delete.clicked.connect(lambda: dialog.ask_delete(entry["id"]))
        retain = self.delete.sizePolicy()
        retain.setRetainSizeWhenHidden(True)
        self.delete.setSizePolicy(retain)
        self.delete.hide()
        layout.addWidget(self.delete)

    def enterEvent(self, event) -> None:   # noqa: N802 (Qt)
        self.delete.show()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:   # noqa: N802 (Qt)
        self.delete.hide()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:   # noqa: N802 (Qt)
        if event.button() == Qt.MouseButton.LeftButton:
            self.dialog.edit(self.entry["id"])
            return
        super().mousePressEvent(event)


class _ExceptionForm(QFrame):
    """Επεξεργασία/νέα περίοδος στη θέση της γραμμής (mockup x-edit)."""

    def __init__(self, dialog: "ExceptionsDialog", entry: dict):
        super().__init__()
        self.setObjectName("exForm")
        self.dialog = dialog
        self.entry = entry
        outer = QHBoxLayout(self)
        outer.setContentsMargins(_px(12), _px(6), _px(8), _px(6))
        outer.setSpacing(_px(12))
        self.check = QCheckBox()
        self.check.setChecked(entry["id"] in dialog.ticked_ids)
        self.check.toggled.connect(lambda on: dialog.tick(entry["id"], on))
        outer.addWidget(self.check, 0, Qt.AlignmentFlag.AlignTop)
        box = QFrame()
        box.setObjectName("exFormBox")
        grid = QGridLayout(box)
        grid.setContentsMargins(_px(12), _px(10), _px(12), _px(10))
        grid.setHorizontalSpacing(_px(10))
        grid.setVerticalSpacing(_px(8))
        self.start = self._date(entry.get("from", ""))
        self.end = self._date(entry.get("to") or "")
        self.end.setPlaceholderText("ίδια μέρα")
        grid.addWidget(QLabel("Από"), 0, 0)
        dates = QHBoxLayout()
        dates.setSpacing(_px(10))
        dates.addWidget(self.start)
        until = QLabel("έως")
        until.setObjectName("muted")
        dates.addWidget(until)
        dates.addWidget(self.end)
        dates.addStretch(1)
        grid.addLayout(dates, 0, 1, 1, 2)
        grid.addWidget(QLabel("Περιγραφή"), 1, 0)
        self.text = QLineEdit(entry.get("text", ""))
        self.text.setObjectName("field")
        self.text.setMaxLength(sc.MAX_TITLE)
        grid.addWidget(self.text, 1, 1)
        self.save = QPushButton(SAVE_ROW)
        self.save.setObjectName("primaryAction")
        self.save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save.clicked.connect(self.commit)
        grid.addWidget(self.save, 1, 2)
        self.error = QLabel()
        self.error.setObjectName("warnText")
        self.error.hide()
        grid.addWidget(self.error, 2, 1, 1, 2)
        grid.setColumnStretch(1, 1)
        outer.addWidget(box, 1)
        for edit in (self.start, self.end, self.text):
            edit.returnPressed.connect(self.commit)

    @staticmethod
    def _date(value: str) -> QLineEdit:
        edit = QLineEdit(value)
        edit.setObjectName("field")
        edit.setPlaceholderText("ΗΗ/ΜΜ")
        edit.setInputMask("")
        edit.setMaxLength(5)
        edit.setFixedWidth(_px(92))
        return edit

    def commit(self) -> None:
        start = self.start.text().strip()
        end = self.end.text().strip() or None
        try:
            entry = sc.check_exception({"id": self.entry["id"], "from": start, "to": end,
                                        "text": self.text.text().strip()})
        except sc.ScenarioError as exc:
            self.error.setText(str(exc))
            self.error.show()
            return
        if entry["to"] == entry["from"]:
            entry["to"] = None
        self.dialog.store_entry(self.entry["id"], entry)


class ExceptionsDialog(_Dialog):
    """``entries``: η κοινή λίστα όπως θα αποθηκευτεί με «Εντάξει»· ``ticked()``: τα ids που
    ισχύουν για το σενάριο του επεξεργαστή. ``confirm(title, html, accept)`` → bool."""

    def __init__(self, store, name: str, ticked: list[str], *,
                 confirm: Callable[..., bool] | None = None, parent=None):
        super().__init__(f"{EXCEPTIONS_TITLE} · {name}", parent)
        self.store = store
        self.confirm = confirm
        self.entries: list[dict] = copy.deepcopy(store.exceptions())
        ids = {e["id"] for e in self.entries}
        self.ticked_ids: set[str] = {e for e in ticked if e in ids}
        self.editing: str | None = None
        self.new_id: str | None = None
        self.list = QFrame()
        self.list.setObjectName("exList")
        self.rows = QVBoxLayout(self.list)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(0)
        self.body.addWidget(self.list)
        add = QPushButton(ADD_EXCEPTION)
        add.setObjectName("addDashed")
        add.setIcon(icons.icon("plus", theme.TEXT_MUTED, size=_px(16)))
        add.setCursor(Qt.CursorShape.PointingHandCursor)
        add.clicked.connect(self.add)
        self.add_button = add
        self.body.addWidget(add)
        _cancel, accept = self.footer("Εντάξει")
        accept.clicked.connect(self.accept)
        self.render()

    def ticked(self) -> list[str]:
        ids = {e["id"] for e in self.entries}
        return sorted(e for e in self.ticked_ids if e in ids)

    def tick(self, exception_id: str, on: bool) -> None:
        if on:
            self.ticked_ids.add(exception_id)
        else:
            self.ticked_ids.discard(exception_id)

    def render(self) -> None:
        while self.rows.count():
            widget = self.rows.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self.forms: dict[str, _ExceptionForm] = {}
        for entry in self.entries:
            if entry["id"] == self.editing:
                form = _ExceptionForm(self, entry)
                self.forms[entry["id"]] = form
                self.rows.addWidget(form)
            else:
                self.rows.addWidget(_ExceptionRow(self, entry))
        if self.editing is not None and self.editing == self.new_id and \
                all(e["id"] != self.new_id for e in self.entries):
            form = _ExceptionForm(self, {"id": self.new_id, "from": "", "to": None, "text": ""})
            self.forms[self.new_id] = form
            self.rows.addWidget(form)
        self.list.setVisible(self.rows.count() > 0)
        form = self.forms.get(self.editing)
        if form is not None:
            form.start.setFocus()

    def edit(self, exception_id: str | None) -> None:
        self.editing = exception_id
        self.render()

    def add(self) -> None:
        self.new_id = sc.new_id(8)
        self.ticked_ids.add(self.new_id)          # νέα περίοδος: τσεκαρισμένη εδώ (x1)
        self.edit(self.new_id)

    def store_entry(self, exception_id: str, entry: dict) -> None:
        for index, old in enumerate(self.entries):
            if old["id"] == exception_id:
                self.entries[index] = entry
                break
        else:
            self.entries.append(entry)
        self.editing = None
        self.render()

    def ask_delete(self, exception_id: str) -> None:
        entry = next((e for e in self.entries if e["id"] == exception_id), None)
        if entry is None:
            return
        used = self.store.exception_usage(exception_id)
        where = ("Χρησιμοποιείται σε 1 προγραμματισμένο σενάριο και θα αφαιρεθεί από αυτό."
                 if used == 1 else
                 f"Χρησιμοποιείται σε {used} προγραμματισμένα σενάρια και θα αφαιρεθεί από όλα."
                 if used else "Δεν χρησιμοποιείται σε άλλο σενάριο.")
        text = (f"Να διαγραφεί η περίοδος <b>{html.escape(entry.get('text') or '')}</b> "
                f"({html.escape(period_text(entry))});<br><span style=\"color:"
                f"{theme.TEXT_MUTED};\">{where}</span>")
        if self.confirm is not None and not self.confirm(DELETE_TITLE, text, "Διαγραφή"):
            return
        self.entries = [e for e in self.entries if e["id"] != exception_id]
        self.ticked_ids.discard(exception_id)
        if self.editing == exception_id:
            self.editing = None
        self.render()

    def accept(self) -> None:   # noqa: D401 — ανοιχτή φόρμα: αποθηκεύεται πρώτα
        form = self.forms.get(self.editing) if self.editing else None
        if form is not None:
            if not form.start.text().strip() and not form.text.text().strip():
                self.editing = None          # κενή νέα γραμμή: αγνοείται
            else:
                form.commit()
                if self.editing is not None:
                    return                   # λάθος ημερομηνία: μένει ανοιχτό
        super().accept()


__all__ = ["ExceptionsDialog", "PauseDialog", "period_text"]
