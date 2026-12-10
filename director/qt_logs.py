"""Σελίδα «Καταγραφές» του Director (Α4, PySide6).

Mockup Α4 (``docs/mockups/live-announcement-a4.html`` #l-list/#l-open/#l-menu/#l-confirm),
αποφάσεις χρήστη 2/12/2026:

- Μία κάρτα «Ανακοινώσεις», ανά ημέρα, νεότερες πρώτα: ώρα, εικονίδιο, αίθουσες, κείμενο σε
  **μία** γραμμή με «…», διάρκεια. Χωρίς κείμενο: «Ζωντανή ανακοίνωση χωρίς κείμενο».
- Χωρίς βελάκια· **κλικ στη γραμμή** την ανοίγει: όλο το κείμενο (επιλέγεται με το ποντίκι)
  και από κάτω, στο κέντρο, οι αίθουσες «·  Γ1, Γ2  ·» / «·  Όλες οι αίθουσες  ·». Δεν
  δείχνεται αν φάνηκε «Μαζί» ή «Στο τέλος».
- Στήλες (απόφαση 28, 9/12/2026): ώρα, εικονίδιο, κείμενο, πλήθος αιθουσών («Όλες» /
  «6 αίθουσες», αριστερή στοίχιση), διάρκεια «· 0:20», ⋮.
- ⋮ στο πέρασμα του ποντικιού → «Αντιγραφή κειμένου» (μόνο με κείμενο) / «Διαγραφή…» →
  επιβεβαίωση (μία-μία).

Απόφαση χρήστη 3/12/2026 (mockup ``kodikos-egkatastasis/v3`` #logs-pcs): στην ίδια λίστα, χωρίς
κατηγορίες ούτε τίτλο κάρτας, και τα γεγονότα υπολογιστών (``kind: "pc"``). Κλικ στη γραμμή
→ Ασφάλεια → Υπολογιστές με την κάρτα (ή τον υπολογιστή) τονισμένη· › στο πέρασμα.
"""
from __future__ import annotations

from collections.abc import Callable
import html

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import (QApplication, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from director import announcement_log as al
from shared.ui import icons, theme

PAGE_TITLE = "Καταγραφές"
COPY = "Αντιγραφή κειμένου"
DELETE = "Διαγραφή…"
DELETE_TITLE = "Διαγραφή καταγραφής"
DELETE_NOTE = "Δεν αναιρείται. Δεν σβήνεται από το Ιστορικό των υπολογιστών των αιθουσών."
LIVE = "● σε εξέλιξη"
TIME_W, ICON_W, MORE_W = 56, 24, 26
#: Πλάτη στηλών πλήθους αιθουσών και διάρκειας (mockup 28 v13: η μία δίπλα στην άλλη).
COUNT_SAMPLE = "88 αίθουσες"
DURATION_SAMPLE = "·\u00a000:00"
PC_ICONS = {("approved", "clone"): "pc_clone", "approved": "pc_ok", "change": "pc_change",
            "revoked": "pc_revoked"}


def pc_icon(row: dict) -> str:
    return PC_ICONS.get((row.get("event"), row.get("via")), PC_ICONS.get(row.get("event"), "pc_ok"))


def _px(value: float) -> int:
    from director.qt_gui import px
    return px(value)


class _Clickable(QLabel):
    def __init__(self, text: str, on_click: Callable[[], None] | None, parent=None):
        super().__init__(text, parent)
        self.on_click = on_click
        if on_click is not None:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event) -> None:   # noqa: N802 (Qt)
        if self.on_click is not None and event.button() == Qt.MouseButton.LeftButton:
            self.on_click()
            return
        super().mousePressEvent(event)


class _SelectableText(QLabel):
    """Ανοιχτό κείμενο: σύρσιμο με το ποντίκι = επιλογή (Ctrl+C)· **απλό κλικ** = κλείσιμο της
    γραμμής (σχόλιο χρήστη 10/12/2026: το κλικ πάνω στο κείμενο δεν έκλεινε τη γραμμή)."""

    def __init__(self, text: str, on_click: Callable[[], None], parent=None):
        super().__init__(text, parent)
        self.on_click = on_click
        self._pressed_at = None

    def mousePressEvent(self, event) -> None:   # noqa: N802 (Qt)
        self._pressed_at = event.position().toPoint() \
            if event.button() == Qt.MouseButton.LeftButton else None
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:   # noqa: N802 (Qt)
        super().mouseReleaseEvent(event)
        start, self._pressed_at = self._pressed_at, None
        if start is None or event.button() != Qt.MouseButton.LeftButton:
            return
        moved = (event.position().toPoint() - start).manhattanLength()
        if moved < QApplication.startDragDistance() and not self.hasSelectedText():
            # Μετά το γεγονός: το refresh ξαναφτιάχνει τη γραμμή (και αυτό το label).
            QTimer.singleShot(0, self.on_click)


class _ElidedClickable(_Clickable):
    """Μία γραμμή με «…» όταν δεν χωρά."""

    def __init__(self, text: str, on_click, parent=None):
        super().__init__(text, on_click, parent)
        self.full_text = text
        self.setMinimumWidth(1)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def resizeEvent(self, event) -> None:   # noqa: N802 (Qt)
        super().resizeEvent(event)
        text = self.fontMetrics().elidedText(self.full_text, Qt.TextElideMode.ElideRight,
                                             self.contentsRect().width())
        if text != self.text():
            self.setText(text)

    @property
    def elided(self) -> bool:
        return self.text() != self.full_text


def _delete_dialog_class():
    from director.qt_maintenance import _Dialog

    class DeleteDialog(_Dialog):
        """Επιβεβαίωση διαγραφής· «Διαγραφή» κόκκινο, «Άκυρο» τέρμα δεξιά (ui-style.md §8)."""

        def __init__(self, entry: dict, parent=None):
            super().__init__(DELETE_TITLE, parent)
            day = html.escape(al.delete_day(entry))
            prompt = QLabel(html.escape(al.delete_prompt(entry)).replace(day, f"<b>{day}</b>"))
            prompt.setTextFormat(Qt.TextFormat.RichText)
            prompt.setWordWrap(True)
            self.body.addWidget(prompt)
            text = str(entry.get("text") or "")
            if text:
                preview = QLabel(al.short_preview(text))
                preview.setObjectName("muted")
                preview.setWordWrap(True)
                self.body.addWidget(preview)
            note = QLabel(DELETE_NOTE)
            note.setObjectName("muted")
            note.setWordWrap(True)
            self.body.addWidget(note)
            self.cancel, self.accept_button = self.footer("Διαγραφή")
            self.accept_button.setObjectName("dangerAction")
            self.accept_button.style().unpolish(self.accept_button)
            self.accept_button.style().polish(self.accept_button)
            self.cancel.setDefault(True)
            self.cancel.setFocus()
            self.accept_button.clicked.connect(self.accept)

    return DeleteDialog


class LogRow(QFrame):
    def __init__(self, page: "LogsPage", row: dict, *, opened: bool):
        super().__init__()
        self.setObjectName("logRow")
        self.page = page
        self.row = row
        self.opened = opened
        self.setProperty("open", "true" if self.opened else "false")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(_px(8), _px(6), _px(4), _px(6))
        outer.setSpacing(_px(8))
        line = QHBoxLayout()
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(_px(12))
        top = Qt.AlignmentFlag.AlignTop
        when = QLabel(row["time"])
        when.setFixedWidth(_px(TIME_W - 12))
        self.pc = row.get("kind") == al.KIND_PC
        icon = QLabel()
        scenario = row.get("kind") == al.KIND_SCENARIO
        confirm = row.get("kind") == al.KIND_CONFIRM
        self.details: list[tuple[str, str]] = []
        if confirm:
            icon.setPixmap(icons.pixmap("check_circle", theme.PRIMARY, _px(16)))
        else:
            # Σενάριο που δεν έφτασε παντού: κίτρινο-καφέ εικονίδιο (εύρημα review 10/12/2026).
            color = (theme.LIVE if row["live"] else
                     theme.PENDING_TEXT if row.get("warn") else theme.TEXT_MUTED)
            icon.setPixmap(icons.pixmap(pc_icon(row) if self.pc else
                                        ("scenarios" if scenario else "announcements"),
                                        color, _px(16)))
        icon.setFixedWidth(_px(ICON_W - 6))
        # Κλικ οπουδήποτε στη γραμμή (mousePressEvent) ανοίγει/κλείνει, όταν κάτι δεν φαίνεται
        # ολόκληρο: το κείμενο ή οι αίθουσες (σχόλιο χρήστη 2/12/2026).
        has_text = bool(row["text"]) and not self.pc
        # Απόφαση 28 (9/12/2026, mockup senaria/apofaseis/28-mockup-*-v13): χωρίς λίστα
        # αιθουσών στη γραμμή· δική της στήλη με το πλήθος («Όλες» / «6 αίθουσες») αριστερά από
        # τη διάρκεια, και οι αίθουσες κάτω από το κείμενο, στο κέντρο, με κλικ στη γραμμή.
        # Οι υπολογιστές γράφουν «αίθουσα · όνομα» στην αρχή του κειμένου.
        self.rooms = None
        if self.pc:
            parts = row["text"].rsplit(" · ", 1)
            prefix = html.escape(row["rooms"]) + " · "
            if row.get("state") == "pending":
                # «εκκρεμεί» έντονο κίτρινο-καφέ (mockup)· χωρίς «…» (σύντομο κείμενο).
                self.text = QLabel(f'{prefix}{html.escape(parts[0])} · '
                                   f'<b style="color:{theme.PENDING_TEXT}">'
                                   f'{html.escape(parts[1])}</b>')
                self.text.setTextFormat(Qt.TextFormat.RichText)
                self.text.setMinimumWidth(1)
                self.text.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            else:
                self.text = _ElidedClickable(f'{row["rooms"]} · {row["preview"]}', None)
            self.text.setObjectName("muted")
        elif confirm:
            # Επιβεβαίωση ακρόασης: «… άκουσαν την ανακοίνωση **14/17** αίθουσες» (mockup v7)·
            # κλικ → Ερώτηση / Ναι / Χωρίς απάντηση / Δεν παραδόθηκε.
            head, _, _ = row["preview"].rpartition(f'{row["yes"]}/{row["total"]}')
            self.text = QLabel(f'{html.escape(head)}<b style="color:{theme.PRIMARY}">'
                               f'{row["yes"]}/{row["total"]}</b> αίθουσες')
            self.text.setTextFormat(Qt.TextFormat.RichText)
            self.text.setObjectName("muted")
            self.text.setMinimumWidth(1)
            self.text.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            if self.opened:
                self.rooms = QWidget()
                grid = QGridLayout(self.rooms)
                grid.setContentsMargins(0, _px(2), 0, 0)
                grid.setHorizontalSpacing(_px(18))
                grid.setVerticalSpacing(_px(4))
                self.details = []
                for index, (label, value) in enumerate(row.get("details") or []):
                    name = QLabel(label)
                    name.setObjectName("muted")
                    text = QLabel(value)
                    text.setWordWrap(True)
                    text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
                    grid.addWidget(name, index, 0, Qt.AlignmentFlag.AlignTop)
                    grid.addWidget(text, index, 1, Qt.AlignmentFlag.AlignTop)
                    self.details.append((label, value))
                grid.setColumnStretch(1, 1)
        elif self.opened:
            self.text = (_SelectableText(row["text"], lambda: page.toggle(row["id"]))
                         if has_text else _Clickable(row["preview"], None))
            self.text.setWordWrap(True)
            # Το κείμενο επιλέγεται με το ποντίκι (Ctrl+C)· η αντιγραφή όλου είναι στο ⋮.
            self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse
                                              if has_text else
                                              Qt.TextInteractionFlag.NoTextInteraction)
            self.text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            if not has_text:
                self.text.setObjectName("muted")
            # «·  Γ1, Γ2  ·» στο κέντρο της στήλης του κειμένου· αναδίπλωση μόνο μετά από «, »,
            # ποτέ μέσα σε όνομα (μη διαιρετό ενωτικό).
            rooms = row["rooms"].replace("-", "\u2011")
            self.rooms = _Clickable(f"·\u00a0\u00a0{rooms}\u00a0\u00a0·", None)
            self.rooms.setObjectName("muted")
            self.rooms.setWordWrap(True)
            self.rooms.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        else:
            self.text = _ElidedClickable(row["preview"], None)
            self.text.setObjectName("muted")
        if scenario:
            self.text.setToolTip(row["preview"])
        self.count = QLabel(row.get("count", ""))
        self.count.setObjectName("muted")
        self.count.setFixedWidth(self.count.fontMetrics().horizontalAdvance(COUNT_SAMPLE) + 2)
        self.count.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if row["live"]:
            duration = QLabel(LIVE)
        else:
            duration = QLabel(f"·\u00a0{row['duration']}" if row["duration"] else "")
        duration.setObjectName("historyLive" if row["live"] else "muted")
        duration.setMinimumWidth(duration.fontMetrics().horizontalAdvance(DURATION_SAMPLE) + 2)
        duration.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.more = None
        self.go = None
        self.copy_action = None
        if self.pc:
            # › στο πέρασμα: η γραμμή ανοίγει το Ασφάλεια → Υπολογιστές.
            self.go = QLabel()
            self.go.setPixmap(icons.pixmap("chevron_right", theme.PRIMARY, _px(16), stroke_width=2.0))
            policy = self.go.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            self.go.setSizePolicy(policy)
            self.go.setVisible(False)
        elif not row["live"]:
            from director.qt_security import _menu_button, _menu_icon
            actions = []
            if has_text and not confirm:
                # «Αντιγραφή κειμένου» στο ⋮ πάνω από τη «Διαγραφή…» (απόφαση 28, 9/12/2026).
                self.copy_action = QAction(_menu_icon("copy", theme.TEXT_MUTED), COPY)
                self.copy_action.triggered.connect(self._copy)
                actions.append(self.copy_action)
            action = QAction(_menu_icon("trash", theme.LIVE), DELETE)
            action.triggered.connect(lambda: page.ask_delete(row["id"]))
            actions.append(action)
            self.more = _menu_button("Ενέργειες καταγραφής", actions)
            # Το ⋮ δεν ψηλώνει τη γραμμή (ύψος όσο μία γραμμή κειμένου) και ο χώρος του
            # κρατιέται και κρυφό: το ύψος δεν αλλάζει στο hover (σχόλιο χρήστη, Windows).
            self.more.setFixedSize(_px(26), min(_px(26), when.sizeHint().height()))
            policy = self.more.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            self.more.setSizePolicy(policy)
            self.more.setVisible(False)
        holder = QWidget()
        holder.setFixedWidth(_px(MORE_W))
        holder_layout = QHBoxLayout(holder)
        holder_layout.setContentsMargins(0, 0, 0, 0)
        if self.more is not None:
            holder_layout.addWidget(self.more)
        if self.go is not None:
            holder_layout.addWidget(self.go)
        if self.rooms is None:
            body = self.text
        else:
            body = QWidget()
            stack = QVBoxLayout(body)
            stack.setContentsMargins(0, 0, 0, 0)
            stack.setSpacing(_px(4))
            stack.addWidget(self.text)
            stack.addWidget(self.rooms)
            body.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        for widget, stretch in ((when, 0), (icon, 0), (body, 1), (self.count, 0), (duration, 0),
                                (holder, 0)):
            line.addWidget(widget, stretch, top)
        outer.addLayout(line)

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self.row["text"])
        self.page.copied = self.row["id"]

    @property
    def expandable(self) -> bool:
        """Κάθε γραμμή ανακοίνωσης/σεναρίου ανοίγει (αίθουσες και όλο το κείμενο)."""
        return not self.pc       # ανακοινώσεις/σενάρια: κλικ δείχνει τις αίθουσες (απόφαση 28)

    def mousePressEvent(self, event) -> None:   # noqa: N802 (Qt)
        if event.button() == Qt.MouseButton.LeftButton and self.pc:
            self.page.open_computer(self.row)
            return
        if event.button() == Qt.MouseButton.LeftButton and self.expandable:
            self.page.toggle(self.row["id"])
            return
        super().mousePressEvent(event)

    def enterEvent(self, event) -> None:   # noqa: N802 (Qt)
        self.setCursor(Qt.CursorShape.PointingHandCursor if self.expandable or self.pc
                       else Qt.CursorShape.ArrowCursor)
        if self.go is not None:
            self.go.setVisible(True)
        if self.more is not None:
            self.more.setVisible(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:   # noqa: N802 (Qt)
        if self.go is not None:
            self.go.setVisible(False)
        if self.more is not None and not (self.more.menu() and self.more.menu().isVisible()):
            self.more.setVisible(False)
        super().leaveEvent(event)


class LogsPage(QWidget):
    """``refresh()`` ξαναζωγραφίζει μόνο όταν άλλαξε το αρχείο (``log.revision``)."""

    def __init__(self, log: al.AnnouncementLog, *, dialog_hook=None,
                 on_computer: Callable[[str, str], None] | None = None,
                 pending: Callable[[str, float], bool] | None = None, parent=None):
        super().__init__(parent)
        self.setObjectName("page")
        self.log = log
        #: Για δοκιμές: dialog_hook(dialog) → True/False αντί για exec().
        self.dialog_hook = dialog_hook
        #: Κλικ σε γραμμή υπολογιστή: on_computer(ref, client_id) (Ασφάλεια → Υπολογιστές).
        self.on_computer = on_computer
        #: pending(client_id, created): αν η αίτηση αλλαγής περιμένει ακόμα.
        self.pending = pending
        self.opened: set[str] = set()
        self.copied: str | None = None
        self.rows: list[dict] = []
        self.row_widgets: dict[str, LogRow] = {}
        self._signature = None
        from director.qt_gui import _card
        title_row = QWidget()
        title = QHBoxLayout(title_row)
        title.setContentsMargins(0, 0, 0, 0)
        # Χωρίς τίτλο κάρτας: μία λίστα για όλα (απόφαση χρήστη 3/12/2026).
        period = QLabel(al.PERIOD)
        period.setObjectName("muted")
        title.addStretch(1)
        title.addWidget(period)
        card, self.card_layout = _card(title_row)
        card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.card_layout.addWidget(self.scroll, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, _px(theme.SCROLL_GAP), 0)
        layout.addWidget(card, 1)
        self.refresh(force=True)

    def refresh(self, *, force: bool = False) -> None:
        signature = (self.log.revision, tuple(sorted(self.opened)))
        if signature == self._signature and not force:
            return
        self._signature = signature
        groups = al.groups(self.log.all(), pending=self.pending)
        holder = QWidget()
        holder.setObjectName("page")
        holder.setStyleSheet("QWidget#page { background: transparent; }")
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, _px(theme.SCROLL_GAP), 0)
        column.setSpacing(0)
        self.rows, self.row_widgets = [], {}
        if not groups:
            empty = QLabel(al.EMPTY)
            empty.setObjectName("muted")
            column.addWidget(empty)
        for index, group in enumerate(groups):
            day = QLabel(group["day"])
            day.setObjectName("historyDay")
            day.setContentsMargins(0, _px(10) if index else 0, 0, _px(4))
            column.addWidget(day)
            for row in group["rows"]:
                widget = LogRow(self, row, opened=row["id"] in self.opened)
                column.addWidget(widget)
                self.row_widgets[row["id"]] = widget
                self.rows.append({"day": group["day"], **row,
                                  "open": widget.opened,
                                  **({"shown": [list(item) for item in widget.details]}
                                     if widget.details else {})})
        column.addStretch(1)
        position = self.scroll.verticalScrollBar().value()
        self.scroll.setWidget(holder)
        self.scroll.verticalScrollBar().setValue(position)

    def open_computer(self, row: dict) -> None:
        if self.on_computer is not None:
            self.on_computer(row.get("ref", ""), row.get("client_id", ""))

    def toggle(self, ident: str) -> None:
        widget = self.row_widgets.get(ident)
        if ident not in self.opened and widget is not None and not widget.expandable:
            return                              # όλα φαίνονται ήδη ολόκληρα
        if ident in self.opened:
            self.opened.discard(ident)
        else:
            self.opened.add(ident)
        self.refresh()

    def ask_delete(self, ident: str) -> bool:
        entry = next((item for item in self.log.all() if item["id"] == ident), None)
        if entry is None:
            return False
        dialog = _delete_dialog_class()(entry, self)
        if self.dialog_hook is not None:
            accepted = bool(self.dialog_hook(dialog))
        else:
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
        dialog.deleteLater()
        if not accepted:
            return False
        self.log.delete(ident)
        self.opened.discard(ident)
        self.refresh(force=True)
        return True

    def sizeHint(self) -> QSize:   # noqa: N802 (Qt)
        return QSize(_px(700), _px(500))

    def dump(self) -> dict:
        return {"rows": [dict(row) for row in self.rows], "copied": self.copied}


__all__ = ["LogsPage", "PAGE_TITLE"]
