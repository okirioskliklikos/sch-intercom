"""Αυτόματη πραγματική δοκιμή: τίτλος του παραθύρου ανακοίνωσης και σελίδες «Πληροφορίες» (6/12/2026).

Ανοίγει τα πραγματικά παράθυρα (Client: παράθυρο ανακοίνωσης και «Πληροφορίες»· Manager:
Ρυθμίσεις → «Πληροφορίες») στην οθόνη του υπολογιστή, μετρά θέσεις/μεγέθη, σώζει
στιγμιότυπα για οπτικό έλεγχο και ρωτά στο τέλος αν φαίνονται σωστά. Ελέγχει επίσης τη λίστα
``shared/third_party.json``, το README και το ``THIRD-PARTY.txt`` του πακέτου του Client.

Δεν χρειάζεται Manager ή δίκτυο, δεν αγγίζει την εγκατάσταση (``.school-intercom``).
Στιγμιότυπα στο ``~/sch-intercom-test-screens/plirofories-*.png``.

    Windows:  powershell -ExecutionPolicy Bypass -File tools\\about_live_test.ps1
    Linux:    tools/about_live_test.sh   [--no-ask]
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import random
import shutil
import sys
import tempfile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.live_prompt import ask_yes_no  # noqa: E402

SCREENS = Path.home() / "sch-intercom-test-screens"
TOTAL = 13
TEXT = ("Λόγω της βροχής, το διάλειμμα των 11:00 θα γίνει μέσα στις αίθουσες.\n\n"
        "Οι μαθητές παραμένουν στις τάξεις τους μέχρι νεωτέρας.")


class LiveTest:
    def __init__(self, app, ask: bool):
        self.app = app
        self.ask = ask
        self.results: list[tuple[str, bool, str]] = []
        self.shots: list[Path] = []
        self.temp = Path(tempfile.mkdtemp(prefix="sch-about-test-"))

    def result(self, name: str, ok: bool, detail: str = "") -> None:
        self.results.append((name, ok, detail))
        text = f"{'PASS' if ok else 'FAIL'} {len(self.results):02d}/{TOTAL}: {name}"
        print(f"\n=== {text}" + (f" — {detail}" if detail else "") + "\n", flush=True)

    def step(self, name: str, action) -> None:
        try:
            outcome = action()
            ok, detail = outcome if isinstance(outcome, tuple) else (bool(outcome), "")
        except Exception as exc:  # η δοκιμή αναφέρει, δεν κρύβει
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        self.result(name, ok, detail)

    def settle(self, rounds: int = 8) -> None:
        for _ in range(rounds):
            self.app.processEvents()

    def shot(self, widget, name: str) -> Path:
        SCREENS.mkdir(parents=True, exist_ok=True)
        path = SCREENS / f"plirofories-{name}.png"
        self.settle()
        widget.grab().save(str(path))
        self.shots.append(path)
        return path

    # ------------------------------------------------------------ λίστα και πακέτο
    def s01_list(self):
        from shared import third_party as tp
        found = tp.problems()
        icons = [entry["file"] for entry in tp.icons()]
        return not found, "; ".join(found) or f"εικονίδια τρίτων: {', '.join(icons) or 'κανένα'}"

    def s02_readme(self):
        from shared import third_party as tp
        readme = Path(__file__).resolve().parents[1] / "README.md"
        text = readme.read_text(encoding="utf-8")
        current = tp.update_readme(text) == text and "Flaticon" not in text
        return current, ("ενημερωμένο, χωρίς Flaticon" if current
                         else "όχι ενημερωμένο: python -m shared.third_party --readme")

    def s03_package(self):
        from tools import build_release as br
        files = {path.as_posix() for path in br.code_files()}
        need = {"shared/third_party.json", "shared/licenses/LGPL-3.0.txt"}
        missing = sorted(need - files)
        leftovers = sorted(name for name in files if "flaticon" in name.lower()
                           or name.startswith("shared/ui/assets/third_party/"))
        target = br.write_third_party(self.temp / br.THIRD_PARTY_NAME)
        text = target.read_text(encoding="utf-8")
        ok = (not missing and not leftovers and "Flaticon" not in text
              and "GNU LESSER GENERAL PUBLIC LICENSE" in text)
        return ok, (f"λείπουν: {missing}" if missing else f"περισσεύουν: {leftovers}" if leftovers
                    else f"THIRD-PARTY.txt {len(text.splitlines())} γραμμές, χωρίς Flaticon, "
                         f"{len(files)} αρχεία πακέτου")

    # ------------------------------------------------------------ παράθυρο ανακοίνωσης
    def popup(self, scale: float):
        from client import popup as pp
        from client.qt_popup import AnnouncementPopup
        from tests.test_popup import Clock
        clock = Clock()
        presence = pp.Presence(clock=clock)
        popup = AnnouncementPopup(pp.Taps(clock=clock),
                                  pp.AnimationChoice({"animation": "simple"}), presence,
                                  scale=scale, clock=clock, rng=random.Random(5),
                                  gl=lambda: None)
        return popup, presence, clock

    def check_with_text(self, popup, short: bool) -> tuple[bool, str]:
        """Τίτλος πάνω στο κέντρο της περιοχής του κειμένου· κείμενο σε όλο το πλάτος,
        κεντραρισμένο στο κέντρο του κύκλου (μεγάλο: αμέσως κάτω από τον τίτλο)."""
        from client import popup as pp
        dump = popup.dump()
        if dump["heading"] is None or dump["text_rect"] is None:
            return False, "δεν φαίνεται τίτλος ή κείμενο"
        hx, hy, hwidth, hheight = dump["heading"]
        tx, ty, twidth, _ = dump["text_rect"]
        area = popup.separator_x() + 1
        off = (hx + hwidth / 2) - (area + popup.width()) / 2
        full = tx + twidth == popup.width() - popup.px(pp.TEXT_PAD[1])
        first = hy + hheight + popup.px(pp.HEADING_GAP)
        if short:
            middle = ty + popup.text_label.heightForWidth(twidth) / 2
            place = abs(middle - popup.center_y()) <= 1 and ty >= first
            where = f"κέντρο κειμένου y={middle:.0f}, κύκλου y={popup.center_y()}"
        else:
            place = ty == first
            where = f"κείμενο από y={ty} (κάτω από τον τίτλο: {first})"
        ok = (popup.heading.text() == "Ανακοίνωση" and abs(off) <= 1 and hy == popup.px(pp.TEXT_PAD[0])
              and full and place and not hasattr(popup, "info_icon"))
        return ok, (f"τίτλος {hwidth}×{hheight} στο κέντρο της περιοχής (απόκλιση {off:+.0f} px), "
                    f"κείμενο σε όλο το πλάτος: {full}, {where}, χωρίς εικονίδιο")

    def check_solo(self, popup) -> tuple[bool, str]:
        from client import popup as pp
        dump = popup.dump()
        if dump["heading"] is None:
            return False, "δεν φαίνεται ο τίτλος"
        hx, hy, hwidth, _ = dump["heading"]
        off = hx + hwidth / 2 - popup.width() / 2
        ok = (dump["text_rect"] is None and abs(off) <= 1 and hy == popup.px(pp.HEADING_TOP_SOLO)
              and popup.center_y() == popup.px(pp.CENTER_Y_SOLO))
        return ok, (f"τίτλος στο κέντρο (απόκλιση {off:+.0f} px) y={hy}, κύκλος y="
                    f"{popup.center_y()} (με κείμενο {popup.px(pp.CENTER_Y)})")

    def show_popup(self, scale: float, text, name: str, check):
        popup, presence, _ = self.popup(scale)
        try:
            presence.set_active(True)
            popup.begin(text)
            popup.timer.stop()
            outcome = check(popup)
            self.shot(popup, name)
            return outcome
        finally:
            popup.finish()
            popup.deleteLater()

    def s04_popup_100(self):
        return self.show_popup(1.0, {"id": "t", "mode": "with", "text": TEXT}, "anakoinosi-100",
                               lambda popup: self.check_with_text(popup, short=True))

    def s05_popup_90(self):
        return self.show_popup(0.9, {"id": "t", "mode": "with", "text": TEXT}, "anakoinosi-90",
                               lambda popup: self.check_with_text(popup, short=True))

    def s06_popup_long(self):
        return self.show_popup(1.0, {"id": "t", "mode": "with", "text": (TEXT + "\n\n") * 6},
                               "anakoinosi-megalo",
                               lambda popup: self.check_with_text(popup, short=False))

    def s07_popup_solo(self):
        return self.show_popup(1.0, None, "anakoinosi-xoris-keimeno", self.check_solo)

    def s08_popup_end(self):
        popup, presence, clock = self.popup(1.0)
        try:
            presence.set_active(True)
            popup.begin({"id": "t", "mode": "end", "text": TEXT})
            popup.timer.stop()
            before, before_detail = self.check_solo(popup)
            presence.set_active(False)
            popup.tick()
            clock.now += 2
            popup.tick()
            ok, detail = self.check_with_text(popup, short=True)
            self.shot(popup, "anakoinosi-telos")
            ok = ok and before and popup.close_button.isVisible()
            return ok, f"πριν από το τέλος: {before_detail}; μετά: {detail}"
        finally:
            popup.finish()
            popup.deleteLater()

    # ------------------------------------------------------------ Client «Πληροφορίες»
    def s09_client_about(self):
        from client import status as st
        from client.qt_client import ClientTray
        from shared import third_party as tp
        status = st.ClientStatus(room="C2627-Γ1", name="Board1")
        history = st.History(self.temp / st.HISTORY_FILE).load()
        tray = ClientTray(status, history, tray_available=True)
        self.tray = tray
        status.update(version="1.0.6")
        status.set_state(st.CONNECTED)
        tray.refresh()
        tray.window.show_tab("Πληροφορίες")
        tray.window.show()
        dump = tray.window.dump()
        about = dump["about"]
        self.shot(tray.window, "client")
        titles = [row["title"] for row in about["icons"]]
        ok = (dump["tabs"] == ["Ιστορικό", "Ρυθμίσεις", "Πληροφορίες"]
              and about["version"] == "Έκδοση 1.0.6"
              and titles == []
              and len(about["software"]) == len(tp.software(tp.CLIENT)))
        return ok, (f"{about['app']} · {about['version']} · χωρίς κάρτα «Εικονίδια» · "
                    f"λογισμικό: {len(about['software'])} γραμμές")

    def s10_licenses(self):
        from PySide6.QtGui import QGuiApplication
        about = self.tray.window.about
        seen = {}

        def hook(dialog):
            dialog.show()
            seen["dialog"] = dialog
        about.dialog_hook = hook
        dialog = about.open_licenses()
        names = [dialog.list.item(i).text() for i in range(dialog.list.count())]
        dialog.list.setCurrentRow(names.index("Qt / PySide6 · Shiboken6"))
        text = dialog.text.toPlainText()
        self.shot(dialog, "adeies")
        dialog.copy_button.click()
        copied = QGuiApplication.clipboard().text() == text
        dialog.close()
        ok = ("GNU LESSER GENERAL PUBLIC LICENSE" in text and "GNU GENERAL PUBLIC LICENSE" in text
              and copied and "Flaticon License" not in names)
        return ok, f"{len(names)} άδειες, αντιγραφή: {'ναι' if copied else 'όχι'}"

    def s11_links(self):
        from PySide6.QtWidgets import QLabel
        from shared import third_party as tp
        labels = [label for label in self.tray.window.about.findChildren(QLabel)
                  if label.objectName() == "aboutLink"]
        hrefs = {label.toolTip() for label in labels}
        expected = {entry["url"] for entry in tp.software(tp.CLIENT)}
        expected |= {group["source_url"] for group in tp.icon_groups(tp.CLIENT)}
        opens = all(label.openExternalLinks() for label in labels)
        self.tray.window.hide()
        self.tray.tray.hide()
        return hrefs == expected and opens, f"{len(labels)} σύνδεσμοι, ανοίγουν στον browser: {opens}"

    # ------------------------------------------------------------ Manager
    def s12_manager(self):
        from director.qt_gui import create_application
        from director.qt_maintenance import TAB_ABOUT, SettingsPage
        from shared import third_party as tp
        from tests.test_maintenance import Manager
        create_application()
        manager = Manager(self.temp / "manager")
        page = SettingsPage(manager.model, layout_settings=self.temp / "gui.json")
        page.resize(1100, 760)
        page.setObjectName("page")
        page.show_tab(TAB_ABOUT)
        page.show()
        about = page.about_panel.dump()
        self.shot(page, "manager")
        page.close()
        ok = (page.tab_names[-1] == TAB_ABOUT and about["icons"] == []
              and about["app"] == "School Intercom Manager"
              and len(about["software"]) == len(tp.software(tp.DIRECTOR)))
        return ok, (f"καρτέλες: {', '.join(page.tab_names)} · χωρίς κάρτα «Εικονίδια» · "
                    f"λογισμικό: {len(about['software'])}")

    def s13_visual(self):
        print("Στιγμιότυπα:", *[f"  {path}" for path in self.shots], sep="\n", flush=True)
        if not self.ask:
            return True, "χωρίς ερώτηση (--no-ask)"
        answer = ask_yes_no("Ανοίξτε τα στιγμιότυπα. Φαίνονται σωστά (τίτλος «Ανακοίνωση», "
                            "σελίδες «Πληροφορίες»);")
        return answer == "ναι", f"απάντηση: {answer}"

    def run(self) -> int:
        steps = [
            ("Λίστα τρίτων συμφωνεί με τα αρχεία (κανένα εικονίδιο τρίτων)", self.s01_list),
            ("README: ενότητα τρίτων ενημερωμένη, χωρίς Flaticon", self.s02_readme),
            ("Πακέτο Client: λίστα, άδειες, THIRD-PARTY.txt χωρίς Flaticon", self.s03_package),
            ("Ανακοίνωση «Μαζί» 100%: τίτλος στο κέντρο, κείμενο στο ύψος του κύκλου", self.s04_popup_100),
            ("Ανακοίνωση «Μαζί» 90%: ίδια διάταξη", self.s05_popup_90),
            ("Μεγάλο κείμενο: ξεκινά κάτω από τον τίτλο", self.s06_popup_long),
            ("Χωρίς κείμενο: τίτλος στο κέντρο, κύκλος πιο κάτω", self.s07_popup_solo),
            ("«Στο τέλος»: χωρίς κείμενο ως το τέλος, μετά τίτλος + κείμενο + «Κλείσιμο»", self.s08_popup_end),
            ("Client → «Πληροφορίες»: έκδοση, λογισμικό, χωρίς κάρτα «Εικονίδια»", self.s09_client_about),
            ("«Κείμενα αδειών…»: LGPL + GPL, αντιγραφή, χωρίς Flaticon", self.s10_licenses),
            ("Σύνδεσμοι: σωστές διευθύνσεις, ανοίγουν στον browser", self.s11_links),
            ("Manager → Ρυθμίσεις → «Πληροφορίες» (τελευταία καρτέλα)", self.s12_manager),
            ("Οπτικός έλεγχος στιγμιοτύπων", self.s13_visual),
        ]
        try:
            for name, action in steps:
                self.step(name, action)
        finally:
            shutil.rmtree(self.temp, ignore_errors=True)
        passed = sum(ok for _, ok, _ in self.results)
        print("\n" + "\n".join(f"{'PASS' if ok else 'FAIL'} {i:02d}: {name}"
                               for i, (name, ok, _) in enumerate(self.results, 1)), flush=True)
        print(f"Στιγμιότυπα: {SCREENS}", flush=True)
        print(f"ΣΥΝΟΛΟ: {passed}/{TOTAL} PASS", flush=True)
        return 0 if passed == TOTAL else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-ask", action="store_true", help="χωρίς την ερώτηση οπτικού ελέγχου")
    args = parser.parse_args(argv)
    if sys.platform != "win32" and not (os.environ.get("DISPLAY") or
                                        os.environ.get("WAYLAND_DISPLAY")):
        from shared.ui.offscreen import use_offscreen
        use_offscreen()          # Linux χωρίς οθόνη (container): offscreen
    from client.qt_client import setup_application
    app = setup_application()
    return LiveTest(app, ask=not args.no_ask).run()


if __name__ == "__main__":
    sys.exit(main())
