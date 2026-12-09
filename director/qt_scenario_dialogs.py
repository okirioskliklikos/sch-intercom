"""Διάλογοι σελίδας «Σενάρια»: Παύση προγραμματισμού (mockup senaria/vivliothiki-pafsi)."""
from __future__ import annotations

from datetime import date, timedelta

from PySide6.QtCore import QDate
from PySide6.QtWidgets import QButtonGroup, QDateEdit, QHBoxLayout, QRadioButton

from director.qt_maintenance import _Dialog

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


__all__ = ["PauseDialog"]
