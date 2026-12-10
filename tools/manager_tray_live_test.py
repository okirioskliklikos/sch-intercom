"""Πραγματικό systray του Manager και σύνδεση πραγματικού Client σε loopback TLS."""

from pathlib import Path
import tempfile

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QSystemTrayIcon

from director.qt_gui import create_application, load_layout_settings
from tools.ui_scale_live_test import LiveTest as ManagerFixture


class LiveTest(ManagerFixture):
    def start_tray_test(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return False, "Δεν υπάρχει διαθέσιμη περιοχή ειδοποιήσεων στην επιφάνεια εργασίας."
        if not self.pc.create_identity():
            return False, "Δεν δημιουργήθηκε η δοκιμαστική ταυτότητα TLS."
        self.start_manager()
        window = self.gui.window
        return not window.settings_page.close_to_tray.isChecked() and window.tray is None

    def enable_tray(self):
        window = self.gui.window
        window.settings_page.close_to_tray.click()
        self.gui.pump()
        return (window.tray is not None and window.tray.isVisible()
                and load_layout_settings(self.settings_file).get("close_to_tray") is True)

    def close_to_tray(self):
        window = self.gui.window
        window.close()
        self.gui.pump(seconds=3)
        return (not window.isVisible() and window.tray.isVisible()
                and self.gui.online(self.a.client_id))

    def reopen_settings(self):
        window = self.gui.window
        window.tray.open_settings()
        self.gui.pump()
        return (window.isVisible() and window.current_page == "settings"
                and window.settings_page.current_tab == "Εμφάνιση"
                and self.gui.online(self.a.client_id))

    def exit_from_tray(self):
        broadcaster = self.gui.runtime.broadcaster
        window = self.gui.window
        timeout = QTimer()
        timeout.setSingleShot(True)
        timeout.timeout.connect(self.app.quit)
        timeout.start(5000)
        QTimer.singleShot(0, window.tray.quit)
        self.app.exec()
        stopped_by_tray = timeout.isActive() and not window.tray.isVisible()
        timeout.stop()
        self.gui.close()
        self.gui = None
        return stopped_by_tray and broadcaster.client_count == 0

    def run(self):
        steps = (
            ("Διαθέσιμο systray και προεπιλογή απενεργοποιημένη", self.start_tray_test),
            ("Ενεργοποίηση και αποθήκευση της ρύθμισης", self.enable_tray),
            ("Εγγραφή και σύνδεση δοκιμαστικού Client", self.s03_enroll),
            ("Κλείσιμο στο systray με τον Client συνδεδεμένο", self.close_to_tray),
            ("Επαναφορά παραθύρου στις Ρυθμίσεις → Εμφάνιση", self.reopen_settings),
            ("Έξοδος από το systray και τερματισμός σύνδεσης", self.exit_from_tray),
        )
        passed = 0
        try:
            for index, (title, action) in enumerate(steps, 1):
                try:
                    result = action() if passed == index - 1 else (False, "Προηγούμενο βήμα απέτυχε.")
                    ok, detail = result if isinstance(result, tuple) else (bool(result), "")
                except Exception as exc:
                    ok, detail = False, f"{type(exc).__name__}: {exc}"
                passed += ok
                print(f"{'PASS' if ok else 'FAIL'} {index}/{len(steps)} {title} {detail}", flush=True)
        finally:
            self.a.stop()
            self.pc.stop()
            if self.gui is not None:
                self.gui.close()
        print(f"ΣΥΝΟΛΟ {passed}/{len(steps)}", flush=True)
        return int(passed != len(steps))


def main():
    app = create_application()
    with tempfile.TemporaryDirectory(prefix="sch-tray-") as folder:
        return LiveTest(Path(folder), app).run()


if __name__ == "__main__":
    raise SystemExit(main())
