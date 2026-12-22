import sys
from copy import deepcopy
from pathlib import Path

from PySide6.QtCore import QEvent, QMimeData, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QIcon,
    QKeySequence,
    QPainter,
    QPixmap,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextFormat,
    QTextListFormat,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGraphicsScene,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from shared.ui import icons
from shared.ui import theme as t

from .canvas import Box, View
from .images import ImageTools, PixelCache, Source
from .management import Management, Scenes
from .model import Frame, H, Page, W, fresh_ids


def row(parent, vertical=False):
    w = QWidget()
    parent.addWidget(w)
    l = (QVBoxLayout if vertical else QHBoxLayout)(w)
    l.setContentsMargins(6, 4, 6, 4)
    l.setSpacing(4)
    return l


def button(l, name, fn, tip="", check=False):
    b = QPushButton(name)
    b.setToolTip(tip or name)
    b.setFocusPolicy(Qt.NoFocus)
    b.setCheckable(check)
    b.clicked.connect(lambda: fn())
    l.addWidget(b)
    return b


class PropertiesPanel(QScrollArea):
    """Keep enough space for the visible form, even when it scrolls vertically."""

    def fit_form(self):
        form = self.widget().layout()
        form.activate()
        content = max(form.sizeHint().width(), form.minimumSize().width())
        width = (
            content
            + self.verticalScrollBar().sizeHint().width()
            + 2 * self.frameWidth()
        )
        if self.minimumWidth() != width:
            self.setFixedWidth(width)

    def event(self, event):
        handled = super().event(event)
        if (
            event.type()
            in (
                QEvent.Show,
                QEvent.LayoutRequest,
                QEvent.FontChange,
                QEvent.StyleChange,
            )
            and self.widget()
            and self.widget().layout()
        ):
            self.fit_form()
        return handled


class Editor(Management, ImageTools, QMainWindow):
    def next_z(self):
        return max((b.zValue() for b in self.boxes()), default=0) + 1

    def put(self, f):
        b = Box(self, f)
        b.setZValue(self.next_z())
        self.scene.addItem(b)
        b.setSelected(True)

    def read_mime(self, mime, position=None):
        if mime is None or mime.hasFormat("application/x-school-scenario"):
            return False
        paths = [
            u.toLocalFile()
            for u in mime.urls()
            if u.isLocalFile()
            and u.toLocalFile().lower().endswith((".png", ".jpeg", ".jpg"))
        ]
        if paths:
            for path in paths:
                self.insert_image(path, position)
            return True
        if mime.hasImage():
            im = mime.imageData()
            if isinstance(im, QPixmap):
                im = im.toImage()
            if im is not None and not im.isNull():
                self.insert_image(position=position, source=Source(im, "Πρόχειρο"))
                return True
        return False

    def __init__(self):
        super().__init__()
        self.setWindowTitle("School Scenario Editor")
        self.setWindowIcon(icons.app_icon())
        self.resize(1280, 720)
        self.fonts = []
        for file in ["NotoSans.ttf", "Compacta.otf"]:
            idx = QFontDatabase.addApplicationFont(
                str(Path(__file__).parent / "fonts" / file)
            )
            self.fonts.append(QFontDatabase.applicationFontFamilies(idx)[0])
        self.busy = False
        self.history = []
        self.future = []
        self.clip = []
        self.pixel_cache = PixelCache()
        self.thumbs = []
        self.paste_step = 0
        self.pages = [Page(), Page()]
        self.brush = None
        self.index = 0
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.commit)
        self.scene = QGraphicsScene(0, 0, W, H, self)
        self.percent = QLabel()
        self.view = View(self)
        self.scene.selectionChanged.connect(self.sync)
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        header = row(layout)
        bar = row(layout)
        mid = row(layout)
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(0)
        layout.setStretch(2, 1)
        footer = row(layout)
        self.menu(
            header,
            "Αρχείο",
            [
                ("Νέα σκηνή", "Ctrl+M", self.new),
                ("Αφαίρεση σκηνής", "", self.remove_page),
                ("Κλείσιμο", "Ctrl+W", self.close),
            ],
        )
        self.menu(
            header,
            "Επεξεργασία",
            [
                ("Αναίρεση", "Ctrl+Z", self.undo),
                ("Επανάληψη", "Ctrl+Y", self.redo),
                ("Αντιγραφή", "Ctrl+C", lambda: self.action("copy")),
                ("Αποκοπή", "Ctrl+X", lambda: self.action("cut")),
                ("Επικόλληση", "Ctrl+V", lambda: self.action("paste")),
                ("Διπλασιασμός", "Ctrl+D", lambda: self.action("duplicate")),
                ("Διαγραφή", "Delete", lambda: self.action("delete")),
                ("Μπροστά", "Ctrl+]", lambda: self.layer(True)),
                ("Πίσω", "Ctrl+[", lambda: self.layer(False)),
            ],
        )
        self.menu(
            header,
            "Προβολή",
            [
                ("Προεπισκόπηση", "F5", self.preview),
                ("Προσαρμογή", "Ctrl+0", lambda: self.zoom.setValue(100)),
            ],
        )
        button(
            header,
            "Βοήθεια",
            lambda: QMessageBox.information(
                self,
                "Κείμενο",
                "Διπλό κλικ για γραφή. Με Esc ολοκληρώνετε την επεξεργασία. Ctrl + κλικ για πολλαπλή επιλογή. F5 για προβολή και βελάκια για αλλαγή σκηνής.",
            ),
        )
        self.title = QLabel("Νέο σενάριο")
        header.addSpacing(14)
        header.addWidget(self.title)
        button(header, "", self.rename, "Μετονομασία").setIcon(
            icons.icon("editor_edit", t.TEXT)
        )
        header.addStretch()
        button(header, " Προεπισκόπηση", self.preview).setIcon(
            icons.icon("play", t.PRIMARY)
        )
        save = button(header, "", lambda: None, "Δεν διατίθεται σε αυτή την έκδοση")
        save.setIcon(icons.icon("editor_save", t.PRIMARY))
        save.setEnabled(False)
        tool = button(bar, "", self.undo, "Αναίρεση")
        tool.setIcon(icons.icon("editor_undo", t.TEXT, size=18))
        tool.setIconSize(QSize(18, 18))
        tool = button(bar, "", self.redo, "Επανάληψη")
        tool.setIcon(icons.icon("editor_redo", t.TEXT, size=18))
        tool.setIconSize(QSize(18, 18))
        tool = button(bar, "", self.scene.clearSelection, "Επιλογή")
        tool.setIcon(icons.icon("editor_pointer", t.TEXT, size=18))
        tool.setIconSize(QSize(18, 18))
        button(bar, "T  Κείμενο", self.add)
        button(bar, "Εικόνα", self.choose).setIcon(icons.icon("editor_picture", t.TEXT))
        self.painter_button = button(
            bar, "", self.arm_brush, "Πινέλο μορφοποίησης · επιλέξτε στόχο", True
        )
        self.painter_button.setIcon(icons.icon("editor_brush", t.TEXT, size=18))
        self.painter_button.setIconSize(QSize(18, 18))
        first = bar.count()
        self.family = QComboBox()
        self.family.setFixedWidth(156)
        self.family.addItems(["Noto Sans", "Compacta"])
        for i, name in enumerate(self.fonts):
            self.family.setItemData(i, QFont(name, 14), Qt.FontRole)
        self.family.activated.connect(
            lambda i: self.format("FontFamilies", [self.fonts[i]])
        )
        bar.addWidget(self.family)
        self.size = QSpinBox()
        self.size.setFixedWidth(108)
        self.size.setRange(1, 1080)
        self.size.setSuffix(" px")
        self.size.setKeyboardTracking(False)
        self.size.valueChanged.connect(lambda v: self.format("FontPixelSize", v))
        bar.addWidget(self.size)
        self.styles = {}
        for title, key, tip in [
            ("B", "FontWeight", "Έντονα"),
            ("I", "FontItalic", "Πλάγια"),
            ("U", "FontUnderline", "Υπογράμμιση"),
            ("S", "FontStrikeOut", "Διαγραφή χαρακτήρων"),
        ]:
            b = button(bar, title, lambda k=key: self.toggle(k), tip, True)
            self.styles[key] = b
            font = b.font()
            getattr(
                font,
                {
                    "B": "setBold",
                    "I": "setItalic",
                    "U": "setUnderline",
                    "S": "setStrikeOut",
                }[title],
            )(True)
            b.setFont(font)
        button(bar, "Α ▾", lambda: self.color("foreground"), "Χρώμα κειμένου")
        tool = button(bar, "", lambda: self.color("background"), "Επισήμανση")
        tool.setIcon(icons.icon("editor_highlight", t.TEXT, size=18))
        tool.setIconSize(QSize(18, 18))
        self.aligns = []
        for i, title in enumerate(["Αριστερά", "Κέντρο", "Δεξιά", "Πλήρης"]):
            b = button(bar, "", lambda n=i: self.block("align", n), title, True)
            pix = QPixmap(20, 20)
            pix.fill(Qt.transparent)
            p = QPainter(pix)
            p.setPen(QColor(t.TEXT))
            for y in range(3, 19, 4):
                gap = 6 if y % 8 == 7 and i != 3 else 0
                x = 2 + gap * min(i, 2) // 2
                p.drawLine(x, y, x + 16 - gap, y)
            p.end()
            b.setIcon(QIcon(pix))
            self.aligns.append(b)
        divider = QLabel()
        divider.setFixedSize(1, 22)
        divider.setStyleSheet(f"background:{t.CARD_BORDER}")
        bar.addWidget(divider)
        self.vertical_buttons = []
        for i, (name, title) in enumerate(
            (
                ("top", "Στοίχιση επάνω"),
                ("middle", "Στοίχιση στη μέση"),
                ("bottom", "Στοίχιση κάτω"),
            )
        ):
            tool = button(bar, "", lambda n=i: self.change("vertical", n), title, True)
            tool.setAccessibleName(title)
            tool.setIcon(
                icons.icon("editor_" + name, t.TEXT, selected_color=t.PRIMARY, size=18)
            )
            tool.setIconSize(QSize(18, 18))
            self.vertical_buttons.append(tool)
        self.text_controls = [bar.itemAt(i).widget() for i in range(first, bar.count())]
        mirror = button(bar, "Καθρεφτισμός", lambda: None)
        menu = QMenu(mirror)
        menu.addAction("Οριζόντιος", lambda: self.transform_image("flip_x"))
        menu.addAction("Κατακόρυφος", lambda: self.transform_image("flip_y"))
        mirror.setMenu(menu)
        self.image_controls = [
            mirror,
            button(bar, "Περικοπή", self.crop_image),
            button(bar, "Περιστροφή 90°", lambda: self.transform_image("rotate")),
            button(bar, "Αντικατάσταση", lambda: self.choose(True)),
        ]
        bar.addStretch()
        button(
            bar,
            " Ιδιότητες",
            lambda: self.panel.setVisible(self.panel.isHidden()),
            check=True,
        ).setIcon(icons.icon("editor_options", t.TEXT))
        side = row(mid, True)
        side.parentWidget().setObjectName("side")
        side.parentWidget().setFixedWidth(166)
        head = row(side)
        head.addWidget(QLabel("<b>Σκηνές</b>"))
        head.addStretch()
        button(head, "+", self.new, "Νέα σκηνή")
        objects = button(header, "Αντικείμενα", lambda: None)
        header.removeWidget(objects)
        header.insertWidget(3, objects)
        objmenu = QMenu(objects)
        objects.setMenu(objmenu)
        objmenu.aboutToShow.connect(lambda: self.object_menu(objmenu))
        self.list = Scenes(self)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setIconSize(QSize(116, 66))
        self.list.setSpacing(2)
        self.list.currentRowChanged.connect(self.switch)
        side.addWidget(self.list)
        button(side, "＋ Νέα σκηνή", self.new)
        mid.addWidget(self.view, 1)
        self.properties(mid)
        self.status = QLabel()
        footer.addWidget(self.status)
        footer.addStretch()
        footer.addWidget(QLabel("16:9"))
        footer.addStretch()
        self.zoom = QSlider(Qt.Horizontal)
        self.zoom.setRange(30, 300)
        self.zoom.setValue(100)
        self.zoom.setFixedWidth(132)
        self.zoom.valueChanged.connect(self.scale)
        button(footer, "−", lambda: self.zoom.setValue(self.zoom.value() - 10))
        footer.addWidget(self.zoom)
        button(footer, "+", lambda: self.zoom.setValue(self.zoom.value() + 10))
        footer.addWidget(self.percent)
        tool = button(footer, "", lambda: self.zoom.setValue(100), "Προσαρμογή")
        tool.setIcon(icons.icon("editor_fit", t.TEXT, size=18))
        tool.setIconSize(QSize(18, 18))
        self.setStyleSheet(f"""
    QWidget {{color:{t.TEXT};background:white;font-size:{t.metrics_for(QApplication.font().pointSizeF(), t.default_ui_scale()).font_pt()}pt}}
    #side,#side QWidget,QListWidget {{background:{t.SIDEBAR_BG};border:none}}
    QComboBox,QSpinBox,QDoubleSpinBox {{min-height:29px}}
    QPushButton {{min-height:29px;min-width:18px;padding:0 6px;border-radius:5px;border:1px solid {t.CARD_BORDER};background:white}}
    QPushButton:hover,QPushButton:checked,QListWidget::item:selected,QMenu::item:selected {{background:{t.PRIMARY_LIGHT};color:{t.PRIMARY};border:1px solid {t.PRIMARY};border-radius:5px}}
    QPushButton:disabled {{color:{t.CONTROL_BORDER}}}
    QListWidget::item {{padding:5px 1px;border:1px solid transparent}}
    QMenu::item {{padding:6px 16px}}
    QScrollArea {{border:1px solid {t.CARD_BORDER}}}
    """)
        self.load()
        self.add("Καλημέρα!", 128, 210, True)
        self.add("Καλώς ήρθατε στο σχολείο μας.\nΜια νέα μέρα ξεκινά!", 68, 530, False)
        self.scene.clearSelection()
        self.boxes()[0].setSelected(True)
        self.history = []
        self.commit()

        self.initial = self.history[0][0]

    def rename(self):
        name, ok = QInputDialog.getText(
            self,
            "Μετονομασία",
            "Όνομα σεναρίου",
            text=self.title.toolTip() or self.title.text(),
        )
        if ok and name.strip():
            self.title.setTextFormat(Qt.PlainText)
            self.title.setToolTip(name.strip())
            self.title.setText(
                self.title.fontMetrics().elidedText(name.strip(), Qt.ElideRight, 260)
            )

    def closeEvent(self, event):
        self.commit()
        if self.initial != self.pages or self.title.toolTip():
            dlg = QMessageBox(
                QMessageBox.Question,
                "School Scenario Editor",
                "Οι σκηνές δεν αποθηκεύονται. Κλείσιμο;",
                parent=self,
            )
            close = dlg.addButton("Κλείσιμο", QMessageBox.DestructiveRole)
            cancel = dlg.addButton("Άκυρο", QMessageBox.RejectRole)
            dlg.setDefaultButton(cancel)
            dlg.exec()
            if dlg.clickedButton() != close:
                event.ignore()
                return
        self.busy = True
        self.timer.stop()
        self.scene.clear()
        super().closeEvent(event)

    def menu(self, l, title, entries):
        btn = button(l, title, lambda: None)
        m = QMenu(btn)
        btn.setMenu(m)
        for name, key, fn in entries:
            a = m.addAction(name)
            a.triggered.connect(lambda checked=False, f=fn: f())
            if key:
                a.setShortcut(QKeySequence(key))
            self.addAction(a)

    def scale(self, v):
        self.view.zoom = v / 100
        self.view.fit()

    def properties(self, l):
        self.panel = PropertiesPanel()
        l.addWidget(self.panel)
        self.panel.hide()
        w = QWidget()
        self.panel.setWidget(w)
        self.panel.setWidgetResizable(True)
        form = QFormLayout(w)
        self.inputs = {}
        self.form = form
        self.image_rows = []
        self.text_rows = []
        self.filename = QLabel()
        self.filename.setTextFormat(Qt.PlainText)
        self.image_rows.append(form.rowCount())
        form.addRow(QLabel("<b>Ιδιότητες εικόνας</b>"))
        self.image_rows.append(form.rowCount())
        form.addRow(self.filename)
        for title, key, values in [
            ("Ιδιότητες κειμένου", "", None),
            ("Χαρακτήρες", "spacing", (-5, 20)),
            ("Διάστιχο", "line", (0.5, 3)),
            ("Λίστα", "list", ["Καμία", "Κουκκίδες", "Αρίθμηση"]),
            ("Θέση και μέγεθος", "", None),
            ("X", "x", (-5000, 5000)),
            ("Y", "y", (-5000, 5000)),
            ("Πλάτος", "width", (40, 6000)),
            ("Ύψος", "height", (32, 6000)),
            ("Κλείδωμα αναλογιών", "locked", None),
            ("Γωνία °", "angle", (0, 360)),
            ("Κατακόρυφα", "vertical", ["Επάνω", "Μέση", "Κάτω"]),
            ("Αναδίπλωση", "wrap", None),
            ("Προσαρμογή", "fit", ["Καμία", "Αύξηση ύψους", "Σμίκρυνση"]),
            ("Περιθώρια (px)", "", None),
            ("Αριστερά", "left", (0, 500)),
            ("Δεξιά", "right", (0, 500)),
            ("Επάνω", "top", (0, 500)),
            ("Κάτω", "bottom", (0, 500)),
            ("Εφαρμογή", "mode", ["Προσαρμογή", "Κάλυψη", "Παραμόρφωση"]),
            ("Εμφάνιση", "", None),
            ("Αδιαφάνεια %", "opacity", (0, 100)),
            ("Φωτεινότητα", "light", (-100, 100)),
            ("Αντίθεση", "contrast", (-100, 100)),
            ("Κορεσμός %", "saturation", (0, 200)),
            ("Γωνίες", "radius", (0, 500)),
            ("Πάχος", "border", (0, 60)),
            ("Γραμμή", "style", ["Συνεχής", "Παύλες", "Τελείες"]),
        ]:
            if key in ("locked", "mode", "light", "contrast", "saturation"):
                self.image_rows.append(form.rowCount())
            if key in (
                "spacing",
                "line",
                "list",
                "vertical",
                "wrap",
                "fit",
                "left",
                "top",
                "right",
                "bottom",
            ) or title in ("Ιδιότητες κειμένου", "Περιθώρια (px)"):
                self.text_rows.append(form.rowCount())
            if not key:
                form.addRow(QLabel("<b>" + title + "</b>"))
                continue
            if isinstance(values, list):
                ctrl = QComboBox()
                ctrl.addItems(values)
                signal = ctrl.activated
            elif values:
                ctrl = QDoubleSpinBox() if key in ("spacing", "line") else QSpinBox()
                if isinstance(ctrl, QDoubleSpinBox):
                    ctrl.setDecimals(1)
                    ctrl.setSingleStep(0.1)
                ctrl.setRange(*values)
                ctrl.setKeyboardTracking(False)
                signal = ctrl.valueChanged
            else:
                ctrl = QCheckBox()
                signal = ctrl.clicked
            signal.connect(lambda v, k=key: self.change(k, v))
            self.inputs[key] = ctrl
            form.addRow(title, ctrl)
        for title, k in [("Φόντο", "fill"), ("Περίγραμμα", "stroke")]:
            if k == "fill":
                self.text_rows.append(form.rowCount())
            b = QPushButton(title)
            b.clicked.connect(lambda _, key=k: self.color(key))
            form.addRow(b)
        reset = QPushButton("Επαναφορά εικόνας")
        reset.clicked.connect(lambda: self.transform_image("reset"))
        self.image_rows.append(form.rowCount())
        form.addRow(reset)
        form.addRow(QLabel("<b>Στοίχιση πλαισίων</b>"))
        for i, label in enumerate(
            [
                "Αριστερά",
                "Οριζόντιο κέντρο",
                "Δεξιά",
                "Επάνω",
                "Κατακόρυφο κέντρο",
                "Κάτω",
            ]
        ):
            b = QPushButton(label)
            b.clicked.connect(lambda _, n=i: self.arrange(n))
            form.addRow(b)

    def boxes(self):
        return [b for b in self.scene.items(Qt.AscendingOrder) if isinstance(b, Box)]

    def editing(self):
        return next(
            (
                b
                for b in self.scene.selectedItems()
                if b.label.textInteractionFlags() & Qt.TextEditable
            ),
            None,
        )

    def add(self, text="Νέο κείμενο", size=64, y=None, bold=False):
        self.scene.clearSelection()
        b = Box(
            self,
            Frame(
                y=y if y is not None else 380 + len(self.boxes()) * 24,
                width=1460,
                height=240,
            ),
        )
        self.scene.addItem(b)
        b.setZValue(self.next_z())
        b.label.setPlainText(text)
        b.setSelected(True)
        self.format("FontFamilies", [self.fonts[int(bold)]], False)
        self.format("FontPixelSize", size, False)
        if bold:
            self.format("ForegroundBrush", QColor(t.PRIMARY), False)
        else:
            self.format("ForegroundBrush", QColor(t.TEXT), False)
        if y is None:
            b.edit(True)
            cur = b.label.textCursor()
            cur.select(QTextCursor.Document)
            b.label.setTextCursor(cur)
            self.view.setFocus()
        self.commit()

    def sync(self):
        if self.busy:
            return
        self.busy = True
        sel = self.scene.selectedItems()
        groups = {b.f.group for b in sel if b.f.group}
        for item in self.boxes():
            if item.f.group in groups:
                item.setSelected(True)
        sel = self.scene.selectedItems()
        for b in self.boxes():
            if b not in sel and b.label.textInteractionFlags():
                b.edit(False)
        self.painter_button.setEnabled(len(sel) == 1 or self.painter_button.isChecked())
        image = bool(sel and all(b.f.source for b in sel))
        for ctrl in self.image_controls:
            ctrl.setVisible(image)
        for ctrl in self.text_controls:
            ctrl.setVisible(not image)
        positions = {b.f.vertical for b in sel if not b.f.source}
        for i, tool in enumerate(self.vertical_buttons):
            tool.setEnabled(bool(positions))
            tool.setChecked(positions == {i})
        if getattr(self, "image_active", None) != image:
            self.image_active = image
            for i in self.text_rows:
                self.form.setRowVisible(i, not image)
            for i in self.image_rows:
                self.form.setRowVisible(i, image)
        if image:
            name = sel[0].f.source.name
            self.filename.setText(
                self.filename.fontMetrics().elidedText(name, Qt.ElideMiddle, 228)
            )
            self.filename.setToolTip(name)
        self.panel.fit_form()
        self.panel.widget().setEnabled(bool(sel))
        self.image_controls[1].setEnabled(len(sel) == 1)
        if sel:
            b = next((item for item in sel if not item.f.source), sel[0])
            cur = b.label.textCursor()
            if not b.label.textInteractionFlags():
                cur.movePosition(QTextCursor.Start)
                cur.movePosition(QTextCursor.NextCharacter)
            fmt = cur.charFormat()
            self.family.setCurrentIndex(int(fmt.font().family() == self.fonts[1]))
            self.size.setValue(
                max(
                    1,
                    int(
                        fmt.property(QTextFormat.FontPixelSize)
                        or fmt.font().pixelSize()
                    ),
                )
            )
            for k, btn in self.styles.items():
                btn.setChecked(
                    fmt.fontWeight() >= 600
                    if k == "FontWeight"
                    else fmt.fontUnderline()
                    if k == "FontUnderline"
                    else bool(fmt.property(getattr(QTextFormat, k)))
                )
            for i, btn in enumerate(self.aligns):
                btn.setChecked(
                    bool(
                        cur.blockFormat().alignment()
                        & [
                            Qt.AlignLeft,
                            Qt.AlignHCenter,
                            Qt.AlignRight,
                            Qt.AlignJustify,
                        ][i]
                    )
                )
            values = vars(b.f) | {
                "x": b.x(),
                "y": b.y(),
                "spacing": fmt.fontLetterSpacing()
                if fmt.fontLetterSpacingType() == QFont.AbsoluteSpacing
                else 0,
                "line": cur.blockFormat().lineHeight() / 100 or 1,
                "list": (
                    2
                    if cur.currentList().format().style() == QTextListFormat.ListDecimal
                    else 1
                )
                if cur.currentList()
                else 0,
            }
            for k, c in self.inputs.items():
                if isinstance(c, QComboBox):
                    c.setCurrentIndex(values[k])
                elif isinstance(c, QCheckBox):
                    c.setChecked(values[k])
                else:
                    c.setValue(
                        values[k] if isinstance(c, QDoubleSpinBox) else round(values[k])
                    )
        self.busy = False

    def cursors(self):
        for b in self.scene.selectedItems():
            if b.f.source:
                continue
            cur = b.label.textCursor()
            if not b.label.textInteractionFlags():
                cur.select(QTextCursor.Document)
            yield b, cur

    def format(self, key, value, finish=True):
        if self.busy:
            return
        fmt = QTextCharFormat()
        if key == "spacing":
            fmt.setFontLetterSpacingType(QFont.AbsoluteSpacing)
            fmt.setFontLetterSpacing(value)
        elif key == "ForegroundBrush":
            fmt.setForeground(value)
        elif key == "BackgroundBrush":
            fmt.setBackground(value)
        elif key == "FontUnderline":
            fmt.setFontUnderline(value)
        else:
            fmt.setProperty(getattr(QTextFormat, key), value)
        for b, cur in self.cursors():
            cur.mergeCharFormat(fmt)
            if b.label.textInteractionFlags():
                b.label.setTextCursor(cur)
        if finish:
            self.commit()

    def toggle(self, k):
        v = self.styles[k].isChecked()
        self.format(k, (700 if v else 400) if k == "FontWeight" else v)

    def block(self, k, v):
        for b, cur in self.cursors():
            fmt = QTextBlockFormat()
            if k == "line":
                fmt.setLineHeight(v * 100, QTextBlockFormat.ProportionalHeight.value)
            elif k == "align":
                fmt.setAlignment(
                    [Qt.AlignLeft, Qt.AlignHCenter, Qt.AlignRight, Qt.AlignJustify][v]
                )
            elif v:
                cur.createList(
                    [None, QTextListFormat.ListDisc, QTextListFormat.ListDecimal][v]
                )
                continue
            else:
                block = cur.document().findBlock(cur.selectionStart())
                end = cur.selectionEnd()
                while block.isValid() and block.position() <= end:
                    if block.textList():
                        block.textList().remove(block)
                    block = block.next()
                fmt.setIndent(0)
            cur.mergeBlockFormat(fmt)
        self.commit()

    def change(self, k, v):
        if self.busy:
            return
        if k == "spacing":
            return self.format(k, v)
        if k in ("line", "list"):
            return self.block(k, v)
        for b in self.scene.selectedItems():
            if k == "vertical" and b.f.source:
                continue
            if k == "x":
                b.setX(v)
            elif k == "y":
                b.setY(v)
            else:
                if b.f.source and b.f.locked:
                    if k == "width":
                        b.f.height *= v / b.f.width
                    if k == "height":
                        b.f.width *= v / b.f.height
                setattr(b.f, k, v)
            b.layout()
        self.commit()

    def color(self, k):
        if not self.scene.selectedItems():
            return
        col = QColorDialog.getColor(
            QColor(t.PRIMARY), self, "Επιλογή χρώματος", QColorDialog.ShowAlphaChannel
        )
        if col.isValid():
            if k in ("fill", "stroke"):
                self.change(k, col.name(QColor.HexArgb))
            else:
                self.format(k.title() + "Brush", col)

    def arrange(self, i):
        entries = []
        for unit in self.units():
            if not unit[0].isSelected():
                continue
            r = unit[0].sceneBoundingRect()
            for b in unit[1:]:
                r = r.united(b.sceneBoundingRect())
            entries.append((unit, r))
        area = self.scene.sceneRect()
        if len(entries) > 1:
            area = entries[0][1]
            for _, r in entries[1:]:
                area = area.united(r)
        for unit, r in entries:
            for b in unit:
                if i < 3:
                    b.moveBy(area.x() - r.x() + i * (area.width() - r.width()) / 2, 0)
                else:
                    b.moveBy(
                        0, area.y() - r.y() + (i - 3) * (area.height() - r.height()) / 2
                    )
        self.commit()

    def layer(self, front):
        items = self.boxes()
        items.sort(key=lambda b: b.isSelected() == front)
        for i, b in enumerate(items):
            b.setZValue(-1 if b.f.back else i)
        self.commit()

    def action(self, k):
        b = self.editing()
        if k == "paste":
            mime = QApplication.clipboard().mimeData()
            if b and mime and mime.hasText():
                b.label.textCursor().insertText(mime.text())
                self.commit()
                return
            if self.read_mime(mime):
                return
            if mime is None or not mime.hasFormat("application/x-school-scenario"):
                self.clip = []
                if mime and mime.hasText():
                    self.add(mime.text())
                    return
        if b and k != "duplicate":
            c = b.label.textCursor()
            if k in ("copy", "cut"):
                QApplication.clipboard().setText(c.selection().toPlainText())
                self.clip = []
            if k in ("delete", "cut"):
                c.deleteChar()
            if k == "paste":
                c.insertText(QApplication.clipboard().text())
            self.commit()
            return
        self.commit()
        sel = [b for b in self.boxes() if b.isSelected()]
        if k in ("copy", "cut", "duplicate"):
            if sel:
                data = QMimeData()
                data.setData("application/x-school-scenario", b"frames")
                if len(sel) == 1 and sel[0].f.source:
                    data.setImageData(self.pixel_cache.get(sel[0].f))
                QApplication.clipboard().setMimeData(data)
            self.paste_step = 0
            self.clip = deepcopy([b.f for b in sel])
        if k in ("delete", "cut"):
            for b in sel:
                self.scene.removeItem(b)
        if k in ("paste", "duplicate"):
            self.scene.clearSelection()
            self.paste_step += 1
            copied = deepcopy(self.clip)
            fresh_ids(copied)
            for f in copied:
                f.x += 24 * self.paste_step
                f.y += 24 * self.paste_step
                b = Box(self, f)
                b.setZValue(self.next_z())
                self.scene.addItem(b)
                b.setSelected(True)
        self.commit()

    def render(self, size):
        dpr = self.devicePixelRatioF()
        pix = QPixmap(size * dpr)
        pix.setDevicePixelRatio(dpr)
        pix.fill(Qt.white)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        self.scene.render(p, QRectF(0, 0, size.width(), size.height()))
        p.end()
        return pix

    def commit(self):
        if self.busy:
            return
        self.timer.stop()
        frames = []
        for b in self.boxes():
            b.f.x, b.f.y = b.x(), b.y()
            if b.f.source:
                frames.append(deepcopy(b.f))
                continue
            b.f.html = b.label.document().toHtml()
            ranges = []
            block = b.label.document().begin()
            while block.isValid():
                it = block.begin()
                while not it.atEnd():
                    frag = it.fragment()
                    fmt = frag.charFormat()
                    if (
                        fmt.fontLetterSpacingType() == QFont.AbsoluteSpacing
                        and fmt.fontLetterSpacing()
                    ):
                        ranges.append(
                            (
                                frag.position(),
                                frag.position() + frag.length(),
                                fmt.fontLetterSpacing(),
                            )
                        )
                    it += 1
                block = block.next()
            b.f.spacing = tuple(ranges)
            frames.append(deepcopy(b.f))
        page = deepcopy(self.pages[self.index])
        page.frames = frames
        self.pages[self.index] = page
        if not self.history or self.history[-1][0] != self.pages:
            self.history.append((deepcopy(self.pages), self.index))
            self.history = self.history[-80:]
            self.future.clear()
        if self.thumbs[self.index][0] != page:
            icon = QIcon(self.render(QSize(116, 66)))
            self.thumbs[self.index] = (page, icon)
            self.list.item(self.index).setIcon(icon)
        self.sync()

    def load(self):
        self.painter_button.setChecked(False)
        self.busy = True
        self.timer.stop()
        self.list.clear()
        thumbs = []
        for i, page in enumerate(self.pages):
            icon = next(
                (icon for snapshot, icon in self.thumbs if snapshot == page), None
            )
            if icon is None:
                self.scene.clear()
                self.scene.setBackgroundBrush(QColor(page.color))
                for f in deepcopy(page.frames):
                    self.scene.addItem(Box(self, f))
                icon = QIcon(self.render(QSize(116, 66)))
            thumbs.append((page, icon))
            name = f"{i + 1}  {page.name}" if page.name else f"Σκηνή {i + 1}"
            item = QListWidgetItem(
                icon, self.list.fontMetrics().elidedText(name, Qt.ElideRight, 114)
            )
            item.setToolTip(name)
            item.setSizeHint(QSize(134, 96))
            self.list.addItem(item)
        self.thumbs = thumbs
        self.scene.clear()
        self.scene.setBackgroundBrush(QColor(self.pages[self.index].color))
        for f in deepcopy(self.pages[self.index].frames):
            self.scene.addItem(Box(self, f))
        self.list.setCurrentRow(self.index)
        self.status.setText(f"  Σκηνή {self.index + 1} από {len(self.pages)}")
        self.busy = False
        self.sync()

    def switch(self, i):
        if not self.busy and i >= 0:
            self.commit()
            self.index = i
            self.load()

    def new(self):
        self.commit()
        self.index += 1
        self.pages.insert(self.index, Page())
        self.load()
        self.commit()

    def remove_page(self):
        if len(self.pages) > 1:
            self.commit()
            self.pages.pop(self.index)
            self.index = min(self.index, len(self.pages) - 1)
            self.load()
            self.commit()

    def restore(self):
        selected = {b.f.uid for b in self.scene.selectedItems()}
        self.pages, self.index = deepcopy(self.history[-1])
        self.load()
        for b in self.boxes():
            if b.f.uid in selected and not b.f.back:
                b.setSelected(True)

    def undo(self):
        self.commit()
        if len(self.history) > 1:
            current = self.history.pop()
            self.future.append(current)
            if [p.uid for p in current[0]] == [p.uid for p in self.history[-1][0]]:
                self.history[-1] = (self.history[-1][0], current[1])
            self.restore()

    def redo(self):
        if self.future:
            self.history.append(self.future.pop())
            self.restore()

    def preview(self):
        self.scene.clearSelection()
        self.commit()
        dlg = QDialog(self)
        dlg.setStyleSheet("background:black")
        label = QLabel(dlg)
        label.setAlignment(Qt.AlignCenter)
        initial = self.index

        def show():
            s = QSize(W, H).scaled(dlg.size(), Qt.KeepAspectRatio)
            label.resize(dlg.size())
            label.setPixmap(self.render(s))

        def key(e):
            if e.key() == Qt.Key_Escape:
                dlg.close()
                return
            step = (
                1
                if e.key() in (Qt.Key_Right, Qt.Key_Space)
                else -1
                if e.key() == Qt.Key_Left
                else 0
            )
            if 0 <= self.index + step < len(self.pages):
                self.switch(self.index + step)
                show()

        dlg.setModal(True)
        dlg.keyPressEvent = key
        dlg.resizeEvent = lambda e: show()
        dlg.showFullScreen()
        dlg.exec()
        self.switch(initial)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = Editor()
    win.showMaximized()
    sys.exit(app.exec())
