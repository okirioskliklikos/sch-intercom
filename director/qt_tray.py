"""Μενού περιοχής ειδοποιήσεων του Manager."""

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from director.scheduler import PAUSE_AUTOMATIC, RESUME_AUTOMATIC
from shared.ui import icons, theme, tray


class ManagerTray(QSystemTrayIcon):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.menu = QMenu(window)
        self.title = self.menu.addAction("")
        self.title.setEnabled(False)
        self.menu.addSeparator()
        open_action = self.menu.addAction(icons.icon("home", theme.TEXT_MUTED),
                                          "Άνοιγμα Manager", self.open_window)
        self.menu.setDefaultAction(open_action)
        self.automatic = self.menu.addAction("", self.toggle_automatic)
        self.menu.addAction(icons.icon("settings", theme.TEXT_MUTED), "Ρυθμίσεις…",
                            self.open_settings)
        self.menu.addSeparator()
        self.menu.addAction(icons.icon("exit", theme.TEXT_MUTED), "Έξοδος", self.quit)
        self.setContextMenu(self.menu)
        self.activated.connect(self.activate)
        self.menu.aboutToShow.connect(self.refresh)
        self._display = None
        self._theme_timer = QTimer(self)
        self._theme_timer.timeout.connect(self.refresh_theme)
        self._theme_timer.start(theme.TRAY_THEME_POLL_MS)
        self.refresh_theme()

    def refresh_theme(self):
        self._orange = (theme.TRAY_ORANGE_ON_DARK if tray.taskbar_is_dark()
                        else theme.TRAY_ORANGE_ON_LIGHT)
        self.refresh()

    def refresh(self):
        window = self.window
        status = window.role_status
        scenario = window.scenarios_page
        automatic = scenario.automatic if scenario is not None else None
        paused = automatic is not None and automatic.paused
        role = status.role_text if status else ""
        up = window.server_up()
        live = window._announcement_busy()
        conflict = status is not None and status.header()[1] == "conflict"
        color = (theme.LIVE if live or conflict else
                 theme.ONLINE if up else theme.CONTROL_BORDER)
        state = ("Ζωντανή ανακοίνωση" if live else "Δύο Manager σε λειτουργία" if conflict else
                 "Εξυπηρετεί" if up else "Χωρίς εξυπηρέτηση")
        display = (role, state, color, paused, automatic is not None, self._orange)
        if display == self._display:
            return
        self._display = display
        label = f"Manager · {role}" if role else "Manager"
        self.title.setText(label)
        self.title.setIcon(tray.menu_dot_icon(color))
        self.setIcon(tray.tray_icon(self._orange, color, outlined=paused))
        suffix = " · Αυτόματα σενάρια σε παύση" if paused else ""
        self.setToolTip(f"School Intercom Manager\n{label} — {state}{suffix}")
        self.automatic.setVisible(automatic is not None)
        self.automatic.setText(RESUME_AUTOMATIC if paused else PAUSE_AUTOMATIC)
        self.automatic.setIcon(icons.icon("play" if paused else "pause", theme.TEXT_MUTED))

    def toggle_automatic(self):
        self.window.scenarios_page.toggle_automatic()
        self.refresh()

    def activate(self, reason):
        if reason in (self.ActivationReason.Trigger, self.ActivationReason.DoubleClick):
            self.open_window()

    def open_window(self):
        window = self.window
        if window.isMinimized():
            window.showNormal()
        else:
            window.show()
        window.raise_()
        window.activateWindow()

    def open_settings(self):
        from director.qt_maintenance import TAB_APPEARANCE
        self.open_window()
        if self.window.settings_page is not None:
            self.window.show_page("settings")
            self.window.settings_page.show_tab(TAB_APPEARANCE)

    def quit(self):
        window = self.window
        scenarios = window.scenarios_page
        if window._announcement_busy() or (scenarios is not None and scenarios.status() is not None):
            self.open_window()
            answer = QMessageBox.question(window, "Έξοδος",
                                          "Η εκτέλεση σε εξέλιξη θα διακοπεί. Έξοδος από τον Manager;",
                                          QMessageBox.StandardButton.Yes |
                                          QMessageBox.StandardButton.No,
                                          QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.hide()
        QApplication.instance().quit()
