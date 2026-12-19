"""Κάρτα και διάλογοι Διδακτικές ώρες."""
from PySide6.QtCore import Qt, QSize
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QGridLayout,QToolButton,
                               QCheckBox,QDialog,QLabel,QLineEdit)
from director.qt_gui import px
from director.qt_maintenance import _card,_button,_label,_Dialog,_line_edit
from director.teaching_hours import TeachingHours,validate,from_schapps,GROUPS
from director.qt_school_import import SchAppsDialog
from director.school_import import schapps_path
from director.messages_store import MessagesError
from shared.ui import icons,theme

class HoursDialog(_Dialog):
    def __init__(self,hours,parent=None):
        super().__init__("Διδακτικές ώρες",parent)
        self.hours=hours
        self.rows=[]
        self.list=QVBoxLayout()
        self.body.addLayout(self.list)
        self.add=_button("Προσθήκη ώρας","secondaryAction","plus")
        self.add.clicked.connect(lambda:self.add_row("",""))
        self.body.addWidget(self.add)
        self.error=_label("","warnText");self.body.addWidget(self.error)
        self.cancel,self.ok=self.footer("Αποθήκευση")
        self.ok.clicked.connect(self.save)
        for start,end in hours.all():
            self.add_row(start,end)

    def add_row(self,start,end):
        row=QWidget();layout=QHBoxLayout(row);layout.setContentsMargins(0,0,0,0)
        number=_label("","muted");layout.addWidget(number)
        a,b=_line_edit(),_line_edit()
        for edit,value in ((a,start),(b,end)):
            edit.setText(value);edit.setPlaceholderText("ΩΩ:ΛΛ");edit.setMaximumWidth(px(100));layout.addWidget(edit)
            if edit is a:layout.addWidget(_label("–"))
        trash=_button("","secondaryAction","trash",theme.LIVE)
        layout.addWidget(trash);trash.clicked.connect(lambda:self.remove(row))
        self.rows.append((row,number,a,b));self.list.addWidget(row);self.renumber()

    def remove(self,row):
        self.rows=[x for x in self.rows if x[0] is not row];row.hide();row.deleteLater();self.renumber()

    def renumber(self):
        for i,(_,number,_,_) in enumerate(self.rows,1):number.setText(f"{i}η ώρα")
        self.add.setEnabled(len(self.rows)<15)

    def save(self):
        try:
            self.hours.save([(a.text(),b.text()) for _,_,a,b in self.rows])
        except (ValueError,MessagesError) as exc:
            self.error.setText(str(exc));return
        self.accept()

class HoursImportDialog(_Dialog):
    def __init__(self,hours,source,year,parent=None):
        super().__init__("Εισαγωγή διδακτικών ωρών",parent)
        self.hours=hours;self.checks=[]
        self.groups={}
        for key,title in GROUPS.items():
            items=[(name,pair) for kind,name,pair in from_schapps(source,year) if kind==key]
            if not items:continue
            head=QCheckBox(title);self.body.addWidget(head)
            checks=[]
            for name,pair in items:
                if pair:
                    c=QCheckBox(name);self.body.addWidget(c);c.setChecked(key=="morning")
                    checks.append(c);self.checks.append((c,pair));c.toggled.connect(self.sync)
                else:self.body.addWidget(_label(name,"muted"))
            self.groups[key]=(head,title,checks)
            head.clicked.connect(lambda on, checks=checks:[c.setChecked(on) for c in checks])
        self.error=_label("","warnText");self.body.addWidget(self.error)
        self.cancel,self.ok=self.footer("Εισαγωγή");self.ok.clicked.connect(self.save);self.sync()

    def sync(self):
        if not hasattr(self,"ok"):return
        for head,title,checks in self.groups.values():
            n=sum(c.isChecked() for c in checks)
            head.setText(f"{title} · {n}/{len(checks)}");head.setChecked(bool(checks) and n==len(checks))
        n=sum(c.isChecked() for c,_ in self.checks)
        self.ok.setText(f"Εισαγωγή {n} ωρών");self.ok.setEnabled(1<=n<=15)

    def save(self):
        try:self.hours.save([p for c,p in self.checks if c.isChecked()])
        except (ValueError,MessagesError) as exc:self.error.setText(str(exc));return
        self.accept()

class HoursCard(QWidget):
    def __init__(self,store,show,parent=None):
        super().__init__(parent)
        self.hours=TeachingHours(store);self.show_dialog=show
        outer=QVBoxLayout(self);outer.setContentsMargins(0,0,0,0)
        frame,box=_card("Διδακτικές ώρες")
        title=box.takeAt(0).widget()
        row=QHBoxLayout();row.addWidget(title,1)
        imp=QToolButton();imp.setObjectName("importButton")
        imp.setIcon(icons.icon("import",theme.TEXT,size=px(18)));imp.setIconSize(QSize(px(18),px(18)))
        imp.setStyleSheet("QToolButton#importButton {min-width:0; min-height:0; padding:0;}")
        imp.setFixedSize(px(38),px(38));imp.setToolTip("Εισαγωγή από sch-apps (.data)…")
        imp.clicked.connect(self.import_hours);row.addWidget(imp);box.addLayout(row)
        self.grid=QGridLayout();box.addLayout(self.grid)
        note=_label("Οι εκπαιδευτικοί βγαίνουν στο τέλος κάθε ώρας, εκτός αν πατήσουν «Παραμονή» (ερώτηση 2 λεπτά πριν). Εκτός ωραρίου: έξοδος μετά από 4 λεπτά χωρίς χρήση.","muted")
        note.setWordWrap(True);box.addWidget(note);box.addStretch(1)
        row=QHBoxLayout();row.addStretch(1)
        edit=_button("Επεξεργασία…","secondaryAction","edit");edit.clicked.connect(self.edit);row.addWidget(edit)
        box.addLayout(row);outer.addWidget(frame)

    def refresh(self):
        while self.grid.count():
            w=self.grid.takeAt(0).widget()
            if w:w.deleteLater()
        try:hours=self.hours.all()
        except MessagesError:return
        for i,(start,end) in enumerate(hours):
            self.grid.addWidget(_label(f"{i+1}η ώρα","muted"),i,0)
            self.grid.addWidget(_label(f"{start} – {end}"),i,1)
        self.grid.setColumnStretch(1,1)

    def edit(self):
        if self.show_dialog(HoursDialog(self.hours,self))==QDialog.DialogCode.Accepted:self.refresh()

    def import_hours(self):
        dialog=SchAppsDialog(path=schapps_path(self.hours.store),parent=self)
        if self.show_dialog(dialog)==QDialog.DialogCode.Accepted:
            if self.show_dialog(HoursImportDialog(self.hours,dialog.file,dialog.year.text(),self))==QDialog.DialogCode.Accepted:self.refresh()
