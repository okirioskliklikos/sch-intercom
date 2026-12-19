"""Tokens στυλ του docs/ui-style.md §1 και κοινό stylesheet (QSS).

Το μοναδικό σημείο όπου ορίζονται χρώματα στον κώδικα UI. Οι οθόνες
χρησιμοποιούν μόνο τα ονόματα (π.χ. `PRIMARY`), ποτέ hex τιμές. Νέο χρώμα
μπαίνει πρώτα ως token στο ui-style.md §1 και μετά εδώ· το
tests/test_ui_theme.py ελέγχει ότι τα δύο συμφωνούν.

Το module δεν εισάγει Qt, ώστε να ελέγχεται χωρίς PySide6.
"""
from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from pathlib import Path

#: Αρχεία SVG (εικονίδιο εφαρμογής, τικ checkbox, κουκκίδα radio).
ASSETS_DIR = Path(__file__).resolve().parent / "assets"
APP_ICON_SVG = ASSETS_DIR / "app_icon.svg"

# --- Χρώματα (ui-style.md §1) -------------------------------------------
PRIMARY = "#1d5a99"
PRIMARY_LIGHT = "#dde7f4"
PRIMARY_DARK = "#164a80"
WINDOW_BG = "#f3f5f9"
SIDEBAR_BG = "#e6ebf3"
CARD_BG = "#ffffff"
CARD_BORDER = "#dde3ec"
TEXT = "#1f2937"
TEXT_MUTED = "#5b6575"
CONTROL_BORDER = "#8a96a6"
ONLINE = "#2e9e4f"
CONNECTED = "#2e8b57"
LIVE = "#c62828"
LIVE_LIGHT = "#f6d5d5"
#: Α2: κουμπί ανακοίνωσης όσο παίζει ο ήχος λήξης (mockup m-ending).
LIVE_ENDING = "#d98c8c"
LIVE_DARK = "#a51f1f"         # hover κόκκινου κουμπιού (Διακοπή εξυπηρέτησης)
ALARM_TEXT = "#8e1c1c"        # κείμενο κόκκινης μπάρας ειδοποίησης
APP_ICON = "#0e7490"
PENDING = "#e0a100"           # κίτρινη κουκκίδα / περίγραμμα κάρτας κωδικού
PENDING_TEXT = "#9a6b00"
PENDING_LIGHT = "#fff8e1"
OK_LIGHT = "#e8f5ec"           # Δ: πράσινη μπάρα «Ο υπολογιστής εγκρίθηκε ξανά…»
OK_BORDER = "#9bd3ad"
OK_TEXT = "#16723a"
ERROR_LIGHT = "#fff6f5"        # Δ: κουτί κωδικού που δεν έγινε δεκτός
CODE_BOX_BG = "#f3f7fc"        # πλαίσιο μεγάλου κωδικού εγκατάστασης (mockup v3)
CODE_BOX_BORDER = "#c9d8ec"
TEXT_OFF = "#9aa3b0"           # απενεργοποιημένος λογαριασμός (Μηνύματα → Εκπαιδευτικοί)
TAG_BORDER = "#b8c0cc"         # περίγραμμα ετικέτας «Απενεργοποιημένος»
#: Κορδέλα «Φάσμα» στο παράθυρο ανακοίνωσης του Client (Ζωντανή ανακοίνωση Α3, demo 33).
SPECTRUM = "#6f34c2"
SPECTRUM_PARTICLES = "#7429db"
#: Σενάρια: παλέτα «Κόκκινο-πορτοκαλί» του «Εφέ φάσματος» (βίντεο του Manager, PR 124),
#: πλέγμα περιοχών, «Βήμα 2/5».
SPECTRUM_ALARM_RED = "#dc2626"
SPECTRUM_ALARM_ORANGE = "#f97316"
SPECTRUM_ALARM_GOLD = "#fbbf24"
SCENARIO_GRID = "#c7d2e0"
SCENARIO_STEP = "#9aa3ad"
#: Πορτοκαλί γρήγορου κουμπιού σεναρίου και «Συνέχιση» σεναρίου σε παύση.
TRAY_ORANGE_ON_DARK = "#ffab40"
TRAY_ORANGE_ON_LIGHT = "#b85c00"
QUICK_ORANGE = "#e07b00"
SCENARIO_RESUME = "#d46b08"
#: Γρήγορο κουμπί ανενεργό όσο τρέχει άλλο σενάριο (mockup grigora-koumpia/v4 q-running).
QUICK_DISABLED = "#c9ced6"
QUICK_DISABLED_TEXT = "#f4f5f7"
#: Ένδειξη «Σενάριο: X · Βήμα 2/5» της Κεντρικής στο πέρασμα ποντικιού (kentriki/v7).
SCENARIO_CHIP_HOVER = "#d9eee1"

#: Όνομα token όπως στο ui-style.md → τιμή.
TOKENS: dict[str, str] = {
    "primary": PRIMARY,
    "primary_light": PRIMARY_LIGHT,
    "primary_dark": PRIMARY_DARK,
    "window_bg": WINDOW_BG,
    "sidebar_bg": SIDEBAR_BG,
    "card_bg": CARD_BG,
    "card_border": CARD_BORDER,
    "text": TEXT,
    "text_muted": TEXT_MUTED,
    "control_border": CONTROL_BORDER,
    "online": ONLINE,
    "connected": CONNECTED,
    "live": LIVE,
    "live_light": LIVE_LIGHT,
    "live_ending": LIVE_ENDING,
    "live_dark": LIVE_DARK,
    "alarm_text": ALARM_TEXT,
    "app_icon": APP_ICON,
    "pending": PENDING,
    "pending_text": PENDING_TEXT,
    "pending_light": PENDING_LIGHT,
    "spectrum": SPECTRUM,
    "spectrum_particles": SPECTRUM_PARTICLES,
    "spectrum_alarm_red": SPECTRUM_ALARM_RED,
    "spectrum_alarm_orange": SPECTRUM_ALARM_ORANGE,
    "spectrum_alarm_gold": SPECTRUM_ALARM_GOLD,
    "scenario_grid": SCENARIO_GRID,
    "scenario_step": SCENARIO_STEP,
    "tray_orange_on_dark": TRAY_ORANGE_ON_DARK,
    "tray_orange_on_light": TRAY_ORANGE_ON_LIGHT,
    "quick_orange": QUICK_ORANGE,
    "scenario_resume": SCENARIO_RESUME,
    "quick_disabled": QUICK_DISABLED,
    "quick_disabled_text": QUICK_DISABLED_TEXT,
    "scenario_chip_hover": SCENARIO_CHIP_HOVER,
    "ok_light": OK_LIGHT,
    "ok_border": OK_BORDER,
    "ok_text": OK_TEXT,
    "error_light": ERROR_LIGHT,
    "code_box_bg": CODE_BOX_BG,
    "code_box_border": CODE_BOX_BORDER,
    "text_off": TEXT_OFF,
    "tag_border": TAG_BORDER,
}

# Λευκό σε έγχρωμο φόντο (τικ, εικονίδιο μικροφώνου) δεν είναι token.
WHITE = "#ffffff"

# --- Ρόλοι (ui-style.md §2–§4) ------------------------------------------
# Κουκκίδα αίθουσας: online αν έστω ένας Client της είναι online, αλλιώς γκρι.
ROOM_DOT_ONLINE = ONLINE
ROOM_DOT_OFFLINE = CONTROL_BORDER
METER_ON = ONLINE
METER_OFF = CARD_BORDER
# Κουμπί ανακοίνωσης ανενεργό (αναμονή με Mute): χωρίς νέο χρώμα.
DISABLED_FILL = TEXT_MUTED
DISABLED_RING = CARD_BORDER

# --- Μέγεθος γραμμάτων και κλίμακα (ui-style.md §2) ---------------------
# Βάση = γραμματοσειρά του συστήματος σε points, αλλά όχι κάτω από
# FONT_MIN_PT. Όλες οι διαστάσεις παρακάτω είναι σε pixel του mockup (βάση
# 13px = 9,75pt) και πολλαπλασιάζονται με την ίδια κλίμακα, ώστε μεγαλύτερα
# γράμματα να μη χωρούν σε στενότερα στοιχεία.
FONT_MIN_PT = 12.0
MOCKUP_BASE_PT = 9.75
FONT_SMALL = 0.92        # pill «Προεπισκόπηση»
FONT_NAV = 1.08          # αριστερό μενού
FONT_ROOM = 1.1          # ονόματα αιθουσών
FONT_CARD_TITLE = 1.15   # τίτλος κάρτας
FONT_PAGE_TITLE = 1.4    # τίτλος σελίδας
FONT_INSTALL_CODE = 2.0  # μεγάλος κωδικός εγκατάστασης (mockup v3)


@dataclass(frozen=True)
class Metrics:
    """Μεγέθη γραμμάτων/στοιχείων για μια βάση γραμματοσειράς (points)."""

    base_pt: float

    @property
    def scale(self) -> float:
        return self.base_pt / MOCKUP_BASE_PT

    def px(self, mockup_px: float) -> int:
        """Διάσταση του mockup (px) στην τρέχουσα κλίμακα."""
        return max(1, math.floor(mockup_px * self.scale + 0.5))

    def font_pt(self, ratio: float = 1.0) -> float:
        return round(self.base_pt * ratio, 2)


# Κλίμακα περιβάλλοντος (Ρυθμίσεις → Εμφάνιση, απόφαση χρήστη 24/11/2026): ποσοστό
# που πολλαπλασιάζει τη βάση, άρα γράμματα, αποστάσεις και εικονίδια μαζί. Στα
# Windows (Segoe UI 9pt → ελάχιστο 12pt) προεπιλογή 90%, αλλού 100%.
# 70% και 135% προστέθηκαν με το 5C2 (απόφαση χρήστη 28/11/2026)· ίδιες τιμές στον Client.
UI_SCALES = (70, 80, 90, 100, 110, 125, 135)
UI_SCALE_DEFAULT = 100
UI_SCALE_DEFAULT_WINDOWS = 90


def default_ui_scale(platform: str | None = None) -> int:
    platform = sys.platform if platform is None else platform
    return UI_SCALE_DEFAULT_WINDOWS if platform.startswith("win") else UI_SCALE_DEFAULT


def metrics_for(system_pt: float | None, ui_scale: int = UI_SCALE_DEFAULT) -> Metrics:
    """Βάση από το σύστημα· άγνωστο ή μικρότερο από FONT_MIN_PT → FONT_MIN_PT,
    επί την κλίμακα περιβάλλοντος (%)."""
    if system_pt is None or system_pt <= 0:
        system_pt = FONT_MIN_PT
    return Metrics(max(float(system_pt), FONT_MIN_PT) * ui_scale / 100)


# --- Διαστάσεις στο μέγεθος του mockup (ui-style.md §2, §5) --------------
CARD_RADIUS = 8
NAV_RADIUS = 6
CHECK_RADIUS = 3
CARD_PADDING = 13
CARD_SPACING = 14
ROW_HEIGHT = 30
ROOM_COLUMN_WIDTH = 200     # στήλη αιθουσών· το όνομα κόβεται με «…» στην κουκκίδα
ROOM_DOT_GAP = 9
SIDEBAR_WIDTH = 200
NAV_PADDING_V = 6           # μενού: ~43px ανά στοιχείο στα 12pt (απόφαση χρήστη 23/11/2026)
NAV_SPACING = 4
LEFT_COLUMN_WIDTH = 290
ANNOUNCE_MIN_WIDTH = 290    # ελάχιστο πλάτος κάρτας «Ανακοίνωση» όταν ανοίγουν στήλες αιθουσών
ANNOUNCE_RING = 176
ANNOUNCE_CIRCLE = 140
ANNOUNCE_ICON = 60
# Κύματα «Live» (ui-style.md §4): δακτύλιοι από το περίγραμμα του κύκλου
# έως ×WAVE_SCALE της διαμέτρου του, που ξεθωριάζουν με ease-out.
WAVE_SCALE = 1.28
WAVE_WIDTH = 2
WAVE_OPACITY = 0.7
WAVE_COUNT = 3
WAVE_PERIOD_MS = 2400
WAVE_DELAY_MS = 800
WAVE_FADE_MS = 300          # εμφάνιση/εξαφάνιση σταθερού δαχτυλιδιού
WAVE_FRAME_MS = 33          # ~30 fps, αρκετό για ομαλή κίνηση
ICON = 18                   # εικονίδια κουμπιών παντού (απόφαση χρήστη 23/11/2026)
LOCK_NOTE_ICON = 14         # λουκέτο δίπλα σε τίτλο ενότητας (Εφεδρικός, 4.2D2)
EYE_ICON = 24               # μάτι του αποτυπώματος, στο ύψος της «Αντιγραφή» (23/11/2026)
BRAND_ICON = 22
DOT = 8
METER_BAR = 6
METER_GAP = 4
SCROLLBAR = 8               # πλάτος scroll bar, χωρίς βελάκια
SCROLLBAR_HANDLE_MIN = 32   # ελάχιστο μήκος λαβής
SPLIT_DOT = 4               # λαβή αιθουσών στην Κεντρική: τελείες 4px
SPLIT_DOT_GAP = 7           # απόσταση κέντρων τελειών
MENU_SHADOW = 10            # περιθώριο σκιάς γύρω από τα μενού ⋮
MENU_ICON = 18              # εικονίδια στοιχείων μενού ⋮ (απόφαση χρήστη 22/11/2026)
SCROLL_GAP = 12             # κενό περιεχομένου πριν από τη γραμμή κύλισης (σελίδα «Ασφάλεια»)
# Σελίδα «Ασφάλεια» (ui-style.md §6)
ACTION_HEIGHT = 32          # κουμπιά Έγκριση/Απόρριψη και πεδίο κωδικού
ACTION_ICON_STROKE = 2.6    # παχύτερη γραμμή εικονιδίων στα κουμπιά ενέργειας
TRASH_ICON_STROKE = 2.1     # ο κάδος με 2.6 γεμίζει· λεπτότερος όπως στο mockup
COMPUTER_INDENT = 18        # εσοχή υπολογιστών μέσα στην κάρτα της αίθουσας
ROOM_CARD_MIN = 300         # σελίδα «Αίθουσες»: ελάχιστο πλάτος κάρτας (350 −15%, 4/12/2026), όσες χωρούν
ORDER_COLUMN = 600          # «Σειρά αιθουσών»: κεντρική στήλη (mockup seira-aithouson v1, 9/12/2026)
ORDER_ROW = 44              # ύψος γραμμής αίθουσας στη λειτουργία σειράς
ORDER_ROW_GAP = 6           # κενό ανάμεσα στις γραμμές
ORDER_ROW_RADIUS = 8
REQUEST_CARD_SPACING = 10   # απόσταση ανάμεσα στις κάρτες αιτημάτων
# Πιστοποιητικά / Συντήρηση (ui-style.md §7–§8)
IDENTITY_CARD_MAX = 700     # κάρτες «Ταυτότητα Manager» και «Ρόλος Manager»
SCALE_OPTION = 62          # ελάχιστο πλάτος επιλογής «70%» … «135%» (Ρυθμίσεις → Εμφάνιση)
SCALE_CARD = 560            # κάρτα «Κλίμακα περιβάλλοντος»: 7 επιλογές σε μία σειρά
MAINTENANCE_CARD = 420      # κάρτες «Backup» / «Επαναφορά» (δίπλα-δίπλα όταν χωρούν)
UPDATES_PACKAGE_CARD = 420  # Ρυθμίσεις → Ενημερώσεις: κάρτα «Πακέτο Client» (5B3)
UPDATES_COMPUTERS_MIN = 560 # κάτω από αυτό η κάρτα «Υπολογιστές» πάει κάτω από το πακέτο
UPDATES_VERSION_COLUMN = 78 # στήλη «Έκδοση»
UPDATES_STATE_COLUMN = 255  # στήλη «Κατάσταση» (κείμενο + μπάρα λήψης)
UPDATES_PROGRESS = 90       # μπάρα λήψης 90×6
SOUNDS_CARD = 760           # Ρυθμίσεις → Ήχοι: κάρτα «Ήχοι ανακοινώσεων» (Α1)
SOUNDS_NAME_COLUMN = 200    # στήλη ονόματος ήχου
SOUNDS_DURATION_COLUMN = 44 # στήλη διάρκειας «0:03»
SOUNDS_PROGRESS = 220       # μπάρα «Ακρόαση» 220×4
SOUNDS_VALUE_GAP = 8        # κενό slider έντασης → «95%» (07/12/2026)
SLIDER_GROOVE = 4           # slider: γραμμή 4px, λαβή κύκλος 14px με περίγραμμα 2px primary
SLIDER_HANDLE = 14
DIALOG_WIDTH = 490          # διάλογοι backup/επαναφοράς
REVOKE_DIALOG_WIDTH = 680   # διάλογος «Ανάκληση …» (σχόλιο χρήστη 2/12/2026: πιο μακρύ)
TEACHER_DIALOG_WIDTH = 600  # Μηνύματα: «Νέος εκπαιδευτικός», «Νέος κωδικός» (mockup minimata v2)
IMPORT_DIALOG_WIDTH = 780   # Μηνύματα: προεπισκόπηση εισαγωγής, «Νέοι λογαριασμοί» (minimata v4)
ROLES_DIALOG_WIDTH = 680    # Μηνύματα: «Ρόλοι εκπαιδευτικών» (mockup roloi v1)
ROLE_FILTER_WIDTH = 200     # Μηνύματα → Εκπαιδευτικοί: φίλτρο «Όλοι οι ρόλοι»
IMPORT_PREVIEW_MAX = 420    # μέγιστο ύψος λίστας προεπισκόπησης (μετά κύλιση)
SECTIONS_CARD = 300         # Μηνύματα → Μαθητές: κάρτα «Τμήματα» (minimata v4)
STUDENT_AM_WIDTH = 120      # στήλη «Αρ. μητρώου»
STUDENT_SEARCH_WIDTH = 230  # πεδίο «Αναζήτηση μαθητή» (στενεύει μέχρι 160)
FIELD_HEIGHT = 32           # πεδία κειμένου/κωδικού στους διαλόγους
KV_GAP = 18                 # απόσταση ετικέτας–τιμής
# «Πληροφορίες» (Client και Director, 6/12/2026, mockup eikonidia/plirofories).
ABOUT_APP_ICON = 44         # εικονίδιο εφαρμογής στην κάρτα έκδοσης
ABOUT_SOURCE_LOGO = 40      # λογότυπο πηγής εικονιδίων (π.χ. Flaticon)
ABOUT_COLUMN_GAP = 34       # στήλες λογισμικό / άδεια / σύνδεσμος
LICENSES_DIALOG_W = 900     # διάλογος «Κείμενα αδειών» (γραμμές ~72 χαρακτήρων χωρίς αναδίπλωση)
LICENSES_DIALOG_H = 560
LICENSES_LIST_W = 230
# Client — tray και παράθυρο (ui-style.md §10, 5C1)
CLIENT_WINDOW_W = 780       # 5C2: με αριστερή μπάρα όπως ο Director (SIDEBAR_WIDTH)
CLIENT_WINDOW_H = 600
CLIENT_CODE = 34            # κωδικός εγγραφής, mono semibold
TRAY_DOT = 5 / 24           # ακτίνα κουκκίδας ως κλάσμα του εικονιδίου
TRAY_DOT_RING = 1.6 / 24    # διάφανο κενό γύρω από την κουκκίδα (φαίνεται το υπόβαθρο)
MENU_DOT = 0.25            # μενού tray: ακτίνα κουκκίδας κατάστασης ως κλάσμα του εικονιδίου (4/12/2026)
TRAY_APP_SCALE = 0.85       # τα κύματα στο tray: 85% του εικονιδίου, κάτω αριστερά
TRAY_GLYPH_LIGHT = "#000000"  # κύματα σε φωτεινή γραμμή εργασιών
TRAY_GLYPH_DARK = "#ffffff"   # κύματα σε σκούρα γραμμή εργασιών
TRAY_THEME_POLL_MS = 5000   # έλεγχος θέματος γραμμής εργασιών (Windows χωρίς σήμα)


def stylesheet(metrics: Metrics | None = None) -> str:
    """Κοινό QSS. Τα widgets ορίζουν μόνο objectName/ιδιότητες, όχι χρώματα."""
    m = metrics or metrics_for(None)
    px = m.px
    # Πλήρως στρογγυλεμένα pill: ακτίνα = μισό ελάχιστο ύψος (Qt αγνοεί μεγαλύτερη).
    pill_radius = (2 * px(6) + px(20) + 2) // 2
    pill_small_radius = (2 * px(2) + px(16) + 2) // 2
    pill_compact_radius = (2 * px(4) + px(20) + 2) // 2
    # Slider έντασης: λαβή κύκλος (άρτιο μέγεθος ώστε το κέντρο να πέφτει στη γραμμή).
    slider_handle = px(SLIDER_HANDLE) // 2 * 2
    slider_groove = max(2, px(SLIDER_GROOVE) // 2 * 2)
    check = (ASSETS_DIR / "check.svg").as_posix()
    dash = (ASSETS_DIR / "dash.svg").as_posix()
    radio_dot = (ASSETS_DIR / "radio_dot.svg").as_posix()
    return f"""
QWidget {{
    color: {TEXT};
    font-size: {m.font_pt()}pt;
}}
QMainWindow, #page {{
    background: {WINDOW_BG};
}}
#sidebar {{
    background: {SIDEBAR_BG};
    border-right: 1px solid {CARD_BORDER};
}}
#brand {{
    font-size: {m.font_pt(FONT_CARD_TITLE)}pt;
    font-weight: 600;
}}
#brandSub {{
    color: {TEXT_MUTED};
    font-size: {m.font_pt(FONT_SMALL)}pt;
    font-weight: 700;
}}
#sidebarRule {{
    background: {CARD_BORDER};
    border: none;
}}
#sidebarWho {{
    font-weight: 600;
    background: transparent;
}}
#navItem {{
    text-align: left;
    padding: {px(NAV_PADDING_V)}px {px(10)}px;
    border: 1px solid transparent;
    border-radius: {px(NAV_RADIUS)}px;
    background: transparent;
    color: {TEXT};
    font-size: {m.font_pt(FONT_NAV)}pt;
}}
#navItem:checked {{
    background: {PRIMARY_LIGHT};
    border-color: {PRIMARY};
    color: {PRIMARY};
    font-weight: 600;
}}
#navItem:disabled {{
    color: {TEXT_MUTED};
}}
#pageTitle {{
    font-size: {m.font_pt(FONT_PAGE_TITLE)}pt;
    font-weight: 600;
}}
#card {{
    background: {CARD_BG};
    border: 1px solid {CARD_BORDER};
    border-radius: {px(CARD_RADIUS)}px;
}}
#cardTitle {{
    font-size: {m.font_pt(FONT_CARD_TITLE)}pt;
    font-weight: 600;
}}
QFrame#confirmBox {{
    background: {PRIMARY_LIGHT};
    border: 1px solid {CODE_BOX_BORDER};
    border-radius: 6px;
}}
QFrame#confirmBox QLabel {{
    background: transparent;
    border: none;
}}
#onlineCount {{
    font-size: {m.font_pt(FONT_CARD_TITLE)}pt;
    font-weight: 600;
    color: {ONLINE};
}}
#muted, #announceHint {{
    color: {TEXT_MUTED};
}}
#liveBadge {{
    color: {LIVE};
    font-weight: 600;
    font-size: {m.font_pt(FONT_CARD_TITLE)}pt;
}}
#announceHint[state="error"] {{
    color: {LIVE};
}}
#announceHint[state="chime"] {{
    color: {PRIMARY};
    font-weight: 600;
}}
#connection {{
    color: {CONNECTED};
    font-weight: 600;
}}
#connection[state="down"], #connection[state="conflict"] {{
    color: {LIVE};
}}
#connection[state="stopped"] {{
    color: {TEXT_MUTED};
    font-weight: 400;
}}
#infoBar, #alarmBar {{
    border: 1px solid {PRIMARY};
    border-radius: {px(CARD_RADIUS)}px;
    background: {PRIMARY_LIGHT};
}}
#alarmBar {{
    border-color: {LIVE};
    background: {LIVE_LIGHT};
}}
#barText {{
    color: {PRIMARY_DARK};
    background: transparent;
}}
#alarmBar #barText {{
    color: {ALARM_TEXT};
}}
#lockNote {{
    color: {TEXT_MUTED};
    font-size: {m.font_pt(FONT_SMALL)}pt;
}}
#closedNote {{
    color: {TEXT_MUTED};
}}
#teacherRow:hover, #studentRow:hover {{
    background: {WINDOW_BG};
    border-radius: {px(NAV_RADIUS)}px;
}}
#tableHead {{
    color: {TEXT_MUTED};
    font-size: {m.font_pt(FONT_SMALL)}pt;
}}
#sectionPill {{
    background: {PRIMARY_LIGHT};
    color: {PRIMARY};
    font-weight: 600;
    font-size: {m.font_pt(FONT_SMALL)}pt;
    border-radius: {px(9)}px;
    padding: {px(2)}px {px(10)}px;
    min-height: {px(18)}px;
}}
#sectionNone {{
    color: {TEXT_MUTED};
}}
#teacherRow[off="true"] QLabel {{
    color: {TEXT_OFF};
}}
#offTag {{
    color: {TEXT_MUTED};
    border: 1px solid {TAG_BORDER};
    border-radius: {px(7)}px;
    padding: 0px {px(8)}px;
    font-size: {m.font_pt(FONT_SMALL)}pt;
}}
#teacherRow[off="true"] #offTag {{
    color: {TEXT_MUTED};
}}
#rolePill, #roleNew, #roleMore {{
    background: {CARD_BG};
    color: {TEXT};
    border: 1px solid {TAG_BORDER};
    border-radius: {px(9)}px;
    padding: {px(1)}px {px(9)}px;
    font-size: {m.font_pt(FONT_SMALL)}pt;
}}
#roleMore {{
    color: {TEXT_MUTED};
}}
#roleNew {{
    background: {OK_LIGHT};
    border-color: {OK_BORDER};
    color: {OK_TEXT};
}}
#teacherRow[off="true"] #rolePill {{
    color: {TEXT_OFF};
}}
#roleFilter {{
    background: {CARD_BG};
    color: {TEXT};
    border: 1px solid {CONTROL_BORDER};
    border-radius: {px(NAV_RADIUS)}px;
    padding: 0 {px(10)}px 0 {px(12)}px;
    text-align: left;
}}
#roleFilter:hover {{
    background: {WINDOW_BG};
}}
#roleFilter[set="true"] {{
    background: {PRIMARY_LIGHT};
    border-color: {PRIMARY};
    color: {PRIMARY};
    font-weight: 600;
}}
#roleFilter::menu-indicator {{
    width: 0;
    image: none;
}}
#roleList {{
    background: {CARD_BG};
    border: 1px solid {CARD_BORDER};
    border-radius: {px(NAV_RADIUS)}px;
}}
#roleRow {{
    border-bottom: 1px solid {WINDOW_BG};
}}
#roleRow:hover {{
    background: {WINDOW_BG};
}}
#roleHint {{
    background: {WINDOW_BG};
    color: {TEXT_MUTED};
    border-radius: {px(NAV_RADIUS)}px;
    padding: {px(6)}px {px(10)}px;
}}
#importButton {{
    background: {CARD_BG};
    border: 1px solid {CONTROL_BORDER};
    border-radius: {px(NAV_RADIUS)}px;
    padding: 0;
}}
#importButton:hover, #importButton:pressed {{
    background: {WINDOW_BG};
}}
#importButton::menu-indicator {{
    width: 0;
    image: none;
}}
#sectionRow {{
    border: 1px solid transparent;
    border-radius: {px(NAV_RADIUS)}px;
}}
#sectionRow:hover {{
    background: {WINDOW_BG};
}}
#sectionRow[selected="true"] {{
    background: {PRIMARY_LIGHT};
    border-color: {PRIMARY};
}}
#noTeacher {{
    color: {LIVE};
}}
#columnKept, #columnDropped {{
    border-radius: {px(10)}px;
    padding: {px(2)}px {px(10)}px;
    font-size: {m.font_pt(FONT_SMALL)}pt;
}}
#columnKept {{
    background: {PRIMARY_LIGHT};
    border: 1px solid {PRIMARY};
    color: {PRIMARY};
    font-weight: 600;
}}
#columnDropped {{
    border: 1px solid {CARD_BORDER};
    color: {TEXT_OFF};
    text-decoration: line-through;
}}
#groupTitle {{
    font-weight: 600;
}}
#codeText {{
    font-family: "Consolas", "DejaVu Sans Mono", monospace;
}}
#accountsTable {{
    background: {CARD_BG};
    border: 1px solid {CARD_BORDER};
    border-radius: {px(NAV_RADIUS)}px;
}}
#lockCircle {{
    background: {PRIMARY_LIGHT};
    border-radius: {px(26)}px;
}}
#roleValue {{
    font-weight: 600;
}}
#pill, #pillSmall {{
    background: {CARD_BG};
    border: 1px solid {CONTROL_BORDER};
    color: {TEXT};
}}
#pill {{
    border-radius: {pill_radius}px;
    padding: {px(6)}px {px(16)}px;
    min-height: {px(20)}px;
}}
#pillSmall {{
    border-radius: {pill_small_radius}px;
    padding: {px(2)}px {px(9)}px;
    min-height: {px(16)}px;
    font-size: {m.font_pt(FONT_SMALL)}pt;
}}
#pill:checked, #pillSmall:checked {{
    background: {PRIMARY_LIGHT};
    border-color: {PRIMARY};
    color: {PRIMARY};
    font-weight: 600;
}}
#pill:disabled, #pillSmall:disabled {{
    color: {TEXT_MUTED};
    border-color: {CARD_BORDER};
}}
QCheckBox, QRadioButton {{
    spacing: {px(9)}px;
    background: transparent;
}}
QRadioButton:disabled {{
    color: {TEXT_MUTED};
}}
QCheckBox::indicator, QRadioButton::indicator {{
    width: {px(14)}px;
    height: {px(14)}px;
    background: {CARD_BG};
    border: 1.5px solid {CONTROL_BORDER};
}}
QCheckBox::indicator {{
    border-radius: {px(CHECK_RADIUS)}px;
}}
QRadioButton::indicator {{
    border-radius: {px(8)}px;
}}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background: {PRIMARY};
    border-color: {PRIMARY};
}}
QCheckBox::indicator:checked {{
    image: url("{check}");
}}
QCheckBox::indicator:indeterminate {{
    background: {PRIMARY};
    border-color: {PRIMARY};
    image: url("{dash}");
}}
QRadioButton::indicator:checked {{
    image: url("{radio_dot}");
}}
QCheckBox::indicator:unchecked:disabled, QRadioButton::indicator:unchecked:disabled {{
    border-color: {CARD_BORDER};
}}
#roomName {{
    font-size: {m.font_pt(FONT_ROOM)}pt;
}}
QScrollBar:vertical {{
    background: {SIDEBAR_BG};
    width: {px(SCROLLBAR)}px;
    margin: 0;
    border: none;
    border-radius: {px(SCROLLBAR) // 2}px;
}}
QScrollBar:horizontal {{
    background: {SIDEBAR_BG};
    height: {px(SCROLLBAR)}px;
    margin: 0;
    border: none;
    border-radius: {px(SCROLLBAR) // 2}px;
}}
QScrollBar::handle:vertical {{
    background: {PRIMARY};
    min-height: {px(SCROLLBAR_HANDLE_MIN)}px;
    border-radius: {px(SCROLLBAR) // 2}px;
}}
QScrollBar::handle:horizontal {{
    background: {PRIMARY};
    min-width: {px(SCROLLBAR_HANDLE_MIN)}px;
    border-radius: {px(SCROLLBAR) // 2}px;
}}
QScrollBar::handle:hover, QScrollBar::handle:pressed {{
    background: {PRIMARY_DARK};
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    width: 0;
    height: 0;
    border: none;
    background: none;
}}
QScrollBar::add-page, QScrollBar::sub-page {{
    background: none;
}}
#tab {{
    padding: {px(6)}px {px(16)}px;
    border: 1px solid {CARD_BORDER};
    border-radius: {px(NAV_RADIUS)}px;
    background: {CARD_BG};
    color: {TEXT_MUTED};
}}
#tab:disabled {{
    color: {CONTROL_BORDER};
}}
#tab:checked {{
    background: {PRIMARY_LIGHT};
    border-color: {PRIMARY};
    color: {PRIMARY};
    font-weight: 600;
}}
#exList {{
    background: {CARD_BG};
    border: 1px solid {CARD_BORDER};
    border-radius: {px(NAV_RADIUS)}px;
}}
#exRow, #exForm {{
    background: transparent;
    border-bottom: 1px solid {CARD_BORDER};
}}
#exRow:hover {{
    background: {SIDEBAR_BG};
}}
#exFormBox {{
    background: {CARD_BG};
    border: 1px solid {PRIMARY};
    border-radius: {px(NAV_RADIUS)}px;
}}
#roundPlay {{
    background: {PRIMARY};
    border: none;
    border-radius: {px(18)}px;
}}
#roundPlay:hover {{
    background: {PRIMARY_DARK};
}}
#squareTool {{
    background: {CARD_BG};
    border: 1px solid {CARD_BORDER};
    border-radius: {px(NAV_RADIUS)}px;
}}
#squareTool:checked {{
    background: {PRIMARY_LIGHT};
    border-color: {PRIMARY};
}}
#scenarioViewer, #viewerBar {{
    background: {CARD_BG};
}}
#dayChip {{
    padding: {px(4)}px {px(10)}px;
    border: 1px solid {CARD_BORDER};
    border-radius: {px(NAV_RADIUS)}px;
    background: {CARD_BG};
    color: {TEXT_MUTED};
}}
#dayChip:checked {{
    background: {PRIMARY};
    border-color: {PRIMARY};
    color: {WHITE};
    font-weight: 600;
}}
#small {{
    color: {TEXT_MUTED};
    font-size: {m.font_pt(FONT_SMALL)}pt;
}}
#sectionCount {{
    color: {TEXT_MUTED};
    font-size: {m.font_pt(FONT_SMALL)}pt;
}}
#sectionCount[warn="true"] {{
    color: {LIVE};
}}
#requestTitle[final="true"] {{
    color: {TEXT_MUTED};
}}
#requestTitle, #roomTitle {{
    font-weight: 600;
}}
#requestOld, #requestArrow {{
    color: {TEXT_MUTED};
}}
#requestTag {{
    background: {PRIMARY_LIGHT};
    border: 1px solid {PRIMARY};
    border-radius: {px(9)}px;
    color: {PRIMARY};
    font-size: {m.font_pt(FONT_SMALL)}pt;
    font-weight: 600;
    /* 1px πάνω-κάτω: ύψος ≥ 2 × ακτίνα, αλλιώς το Qt ζωγραφίζει τετράγωνες γωνίες */
    padding: {px(1)}px {px(8)}px;
}}
#requestTag[tone="ok"] {{
    background: {OK_LIGHT};
    border-color: {OK_TEXT};
    color: {OK_TEXT};
}}
#requestReason, #cloneNote {{
    color: {TEXT_MUTED};
    font-size: {m.font_pt(FONT_SMALL)}pt;
}}
#installCodeBox {{
    background: {CODE_BOX_BG};
    border: {px(2)}px solid {CODE_BOX_BORDER};
    border-radius: {px(14)}px;
}}
#installCodeGroup {{
    color: {PRIMARY_DARK};
    font-size: {m.font_pt(FONT_INSTALL_CODE)}pt;
    font-weight: 600;
}}
#installCodeGroup[masked="true"] {{
    color: {TEXT_MUTED};
}}
#installCodeSep {{
    background: {TEXT_MUTED};
    border: none;
    border-radius: {px(1.5)}px;
}}
#roomTitle {{
    font-size: {m.font_pt(FONT_ROOM)}pt;
}}
#separator {{
    background: {CARD_BORDER};
    border: none;
}}
#codeInput {{
    background: {CARD_BG};
    border: 1px solid {CONTROL_BORDER};
    border-radius: {px(NAV_RADIUS)}px;
    padding: 0 {px(6)}px;
    min-height: {px(ACTION_HEIGHT) - 2}px;
    max-height: {px(ACTION_HEIGHT) - 2}px;
}}
#codeInput:focus {{
    border: 2px solid {PRIMARY};
}}
#approve, #deny {{
    border-radius: {px(NAV_RADIUS)}px;
    padding: 0 {px(14)}px;
    min-height: {px(ACTION_HEIGHT) - 2}px;
    max-height: {px(ACTION_HEIGHT) - 2}px;
}}
#approve {{
    background: {CONNECTED};
    border: 1px solid {CONNECTED};
    color: {WHITE};
}}
#approve:hover {{
    background: {ONLINE};
    border-color: {ONLINE};
}}
#approve:disabled {{
    background: {CARD_BORDER};
    border-color: {CARD_BORDER};
    color: {TEXT_MUTED};
}}
#deny {{
    background: {CARD_BG};
    border: 1px solid {CONTROL_BORDER};
    color: {LIVE};
}}
#deny:hover {{
    background: {LIVE_LIGHT};
}}
#result {{
    font-size: {m.font_pt(FONT_SMALL)}pt;
    color: {LIVE};
}}
#result[ok="true"] {{
    color: {CONNECTED};
}}
#rowMenu {{
    border: none;
    background: transparent;
    color: {TEXT_MUTED};
    border-radius: {px(NAV_RADIUS)}px;
    padding: 0;
}}
#rowMenu:hover, #rowMenu:pressed {{
    background: {WINDOW_BG};
}}
#actionMenu {{
    font-size: {m.font_pt()}pt;  /* ίδιο με το κείμενο των καρτών (απόφαση 22/11/2026) */
    /* Διάφανο περιθώριο γύρω από το μενού για τη σκιά (ActionMenu, qt_security.py). */
    margin: {px(MENU_SHADOW)}px;
    background: {CARD_BG};
    border: 1px solid {CARD_BORDER};
    border-radius: {px(CARD_RADIUS)}px;
    padding: {px(4)}px;
    color: {TEXT};
}}
#actionMenu::item {{
    padding: {px(6)}px {px(16)}px {px(6)}px {px(8)}px;
    border-radius: {px(NAV_RADIUS)}px;
    background: transparent;
}}
#actionMenu::item:selected {{
    background: {WINDOW_BG};
}}
#actionMenu::item:disabled {{
    color: {TEXT_OFF};
}}
#actionMenu::icon {{
    padding-left: {px(8)}px;
}}
#actionMenu::separator {{
    height: 1px;
    background: {CARD_BORDER};
    margin: {px(4)}px {px(6)}px;
}}
#rowMenu::menu-indicator {{
    width: 0;
    image: none;
}}
#kvLabel {{
    color: {TEXT_MUTED};
}}
#updRow {{
    border: none;
    border-top: 1px solid {CARD_BORDER};
}}
#updHeadText, #updCounters {{
    color: {TEXT_MUTED};
    font-size: {m.font_pt(FONT_SMALL)}pt;
}}
#updState[tone="ok"] {{
    color: {CONNECTED};
}}
#updState[tone="run"] {{
    color: {PRIMARY};
}}
#updState[tone="wait"], #updState[tone="off"], #updState[tone="available"] {{
    color: {TEXT_MUTED};
}}
#updState[tone="fail"] {{
    color: {LIVE};
    font-weight: 500;
}}
#soundRow {{
    border: none;
    border-top: 1px solid {CARD_BORDER};
}}
#soundName {{
    font-weight: 600;
}}
#soundFile[default="true"], #soundDuration {{
    color: {TEXT_MUTED};
}}
#soundFile[default="false"] {{
    font-weight: 600;
}}
#volumeSlider {{
    min-height: {slider_handle + 8}px;
}}
#volumeSlider::groove:horizontal {{
    height: {slider_groove}px;
    background: {CARD_BORDER};
    border-radius: {slider_groove // 2}px;
}}
#volumeSlider::sub-page:horizontal {{
    background: {PRIMARY};
    border-radius: {slider_groove // 2}px;
}}
#volumeSlider::handle:horizontal {{
    background: {CARD_BG};
    border: 2px solid {PRIMARY};
    width: {slider_handle}px;
    height: {slider_handle}px;
    margin: -{(slider_handle + 4 - slider_groove) // 2}px 0;
    border-radius: {(slider_handle + 4) // 2}px;
}}
#volumeSlider::sub-page:horizontal:disabled {{
    background: {TEXT_MUTED};
}}
#soundError {{
    color: {LIVE};
}}
#pill[compact="true"] {{
    padding: {px(4)}px {px(14)}px;
    border-radius: {pill_compact_radius}px;
}}
#pill[playing="true"] {{
    background: {PRIMARY_LIGHT};
    border-color: {PRIMARY};
    color: {PRIMARY};
}}
#updProgress {{
    background: {SIDEBAR_BG};
    border: none;
    border-radius: {px(3)}px;
}}
#updProgress::chunk {{
    background: {PRIMARY};
    border-radius: {px(3)}px;
}}
#alarmNote, #infoNote {{
    border-radius: {px(NAV_RADIUS)}px;
    padding: {px(9)}px {px(12)}px;
}}
#alarmNote {{
    background: {LIVE_LIGHT};
    color: {ALARM_TEXT};
}}
#infoNote {{
    background: {PRIMARY_LIGHT};
    color: {PRIMARY_DARK};
}}
#kvValue[tone="ok"], #fieldStatus[tone="ok"] {{
    color: {CONNECTED};
}}
#kvValue[tone="err"], #fieldStatus[tone="err"], #warnText {{
    color: {LIVE};
}}
#kvValue[tone="muted"], #fieldStatus {{
    color: {TEXT_MUTED};
}}
#fingerprint {{
    font-size: {m.font_pt(0.96)}pt;
}}
#announceText {{
    background: {CARD_BG};
    border: 1px solid {CONTROL_BORDER};
    border-radius: {px(NAV_RADIUS)}px;
    padding: {px(5)}px {px(8)}px;
}}
#announceText:focus {{
    border: 2px solid {PRIMARY};
    padding: {px(5) - 1}px {px(8) - 1}px;
}}
#announceText[locked="true"] {{
    background: {WINDOW_BG};
    border: 1px solid {CARD_BORDER};
    color: {TEXT_MUTED};
}}
#textBoxHeader {{
    font-weight: 600;
}}
#textBoxHeader[unavailable="true"] {{
    color: {CONTROL_BORDER};
}}
#card[focused="true"] {{
    background: {CODE_BOX_BG};
    border: {px(2)}px solid {PRIMARY};
}}
#orderRow {{
    background: {CARD_BG};
    border: 1px solid {CARD_BORDER};
    border-radius: {px(ORDER_ROW_RADIUS)}px;
}}
#orderRow[moved="true"] {{
    background: {PRIMARY_LIGHT};
    border-color: {PRIMARY};
}}
#orderRow[lifted="true"] {{
    border: {px(2)}px solid {PRIMARY};
}}
#orderGhost {{
    background: transparent;
    border: {px(1.5)}px dashed {PRIMARY};
    border-radius: {px(ORDER_ROW_RADIUS)}px;
}}
#orderTitle {{
    font-weight: 600;
    font-size: {m.font_pt(FONT_CARD_TITLE)}pt;
}}
#orderName {{
    font-weight: 600;
}}
#orderMode {{
    color: {TEXT_MUTED};
    font-size: {m.font_pt(FONT_SMALL)}pt;
    background: {CARD_BG};
    border: 1px solid {CARD_BORDER};
    border-radius: {(2 * px(2) + px(18) + 2) // 2}px;
    padding: {px(2)}px {px(12)}px;
    min-height: {px(18)}px;
}}
#orderMode[manual="true"] {{
    color: {PRIMARY};
    border-color: {PRIMARY};
    background: {PRIMARY_LIGHT};
}}
#orderArrow {{
    border: none;
    border-radius: {px(NAV_RADIUS)}px;
    background: transparent;
}}
#orderArrow:hover {{
    background: {SIDEBAR_BG};
}}
#computerRow[focused="true"] {{
    background: {PRIMARY_LIGHT};
    border-radius: {px(NAV_RADIUS)}px;
}}
#logRow[open="true"] {{
    background: {PRIMARY_LIGHT};
    border-radius: {px(NAV_RADIUS)}px;
}}
#logRow:hover {{
    background: {SIDEBAR_BG};
    border-radius: {px(NAV_RADIUS)}px;
}}
#logRow[open="true"]:hover {{
    background: {PRIMARY_LIGHT};
}}
#fieldLabel {{
    color: {TEXT_MUTED};
    font-size: {m.font_pt(FONT_SMALL)}pt;
}}
#field {{
    background: {CARD_BG};
    border: 1px solid {CONTROL_BORDER};
    border-radius: {px(NAV_RADIUS)}px;
    padding: 0 {px(8)}px;
    min-height: {px(FIELD_HEIGHT) - 2}px;
    max-height: {px(FIELD_HEIGHT) - 2}px;
}}
#field:focus {{
    border: 2px solid {PRIMARY};
    padding: 0 {px(8) - 1}px;
}}
#primaryAction, #secondaryAction, #dangerAction, #quickAction {{
    border-radius: {px(NAV_RADIUS)}px;
    padding: 0 {px(14)}px;
    min-height: {px(FIELD_HEIGHT) - 2}px;
    max-height: {px(FIELD_HEIGHT) - 2}px;
}}
#primaryAction {{
    background: {PRIMARY};
    border: 1px solid {PRIMARY};
    color: {WHITE};
    font-weight: 600;
}}
#primaryAction:hover {{
    background: {PRIMARY_DARK};
    border-color: {PRIMARY_DARK};
}}
#secondaryAction {{
    background: {CARD_BG};
    border: 1px solid {CONTROL_BORDER};
}}
#secondaryAction:hover {{
    background: {WINDOW_BG};
}}
#dangerAction {{
    background: {LIVE};
    border: 1px solid {LIVE};
    color: {WHITE};
    font-weight: 600;
}}
#dangerAction:hover {{
    background: {LIVE_DARK};
    border-color: {LIVE_DARK};
}}
#quickAction {{
    border: 1px solid transparent;
    color: {WHITE};
    font-weight: 600;
}}
#scenarioChip {{
    background: {OK_LIGHT};
    border: 1px solid {OK_BORDER};
    color: {OK_TEXT};
    padding: 0 {px(14)}px;
    font-size: {m.font_pt():.1f}pt;
}}
#scenarioChip:hover {{
    background: {SCENARIO_CHIP_HOVER};
}}
#choiceOption {{
    text-align: left;
    padding: {px(11)}px {px(16)}px;
    border: 1px solid {CONTROL_BORDER};
    border-radius: {px(6)}px;
    background: {CARD_BG};
    color: {TEXT};
}}
#choiceOption:hover {{
    background: {WINDOW_BG};
}}
#choiceOption[primary="true"] {{
    background: {PRIMARY};
    border-color: {PRIMARY};
    color: {WHITE};
}}
#choiceOption[primary="true"]:hover {{
    background: {PRIMARY_DARK};
}}
#quickSeparator {{
    background: {CARD_BORDER};
}}
#primaryAction:disabled, #secondaryAction:disabled, #dangerAction:disabled {{
    background: {CARD_BG};
    border-color: {CARD_BORDER};
    color: {TEXT_MUTED};
}}
#dialogSeparator {{
    background: {CARD_BORDER};
    border: none;
}}
#clientTitle {{
    font-size: {m.font_pt(FONT_PAGE_TITLE)}pt;
    font-weight: 600;
}}
#clientStatus {{
    font-size: {m.font_pt(FONT_CARD_TITLE)}pt;
}}
#clientStatus[tone="ok"], #kvValue[tone="state_ok"] {{
    color: {CONNECTED};
}}
#clientStatus[tone="wait"], #kvValue[tone="state_wait"] {{
    color: {PENDING_TEXT};
}}
#clientStatus[tone="bad"], #kvValue[tone="state_bad"] {{
    color: {LIVE};
}}
#choiceCard {{
    background: {CARD_BG};
    border: 1px solid {CARD_BORDER};
    border-radius: {px(NAV_RADIUS)}px;
}}
#choiceCard[selected="true"] {{
    background: {PRIMARY_LIGHT};
    border-color: {PRIMARY};
}}
#choiceCard QLabel {{
    background: transparent;
    border: none;
}}
#choiceTitle {{
    font-weight: 600;
}}
#choiceCard[selected="true"] #choiceTitle {{
    color: {PRIMARY};
}}
#choiceText {{
    color: {TEXT_MUTED};
    font-size: {m.font_pt(FONT_SMALL)}pt;
}}
#choiceCard[unavailable="true"] {{
    background: {WINDOW_BG};
}}
#choiceCard[unavailable="true"] #choiceTitle {{
    color: {TEXT_MUTED};
}}
#graphicsCard {{
    background: {CARD_BG};
    border: 1px solid {CARD_BORDER};
    border-radius: {px(NAV_RADIUS)}px;
}}
#graphicsCard QLabel {{
    background: transparent;
    border: none;
}}
#graphicsResult {{
    color: {TEXT_MUTED};
    font-size: {m.font_pt(FONT_SMALL)}pt;
}}
#graphicsResult[tone="wait"] {{
    color: {PENDING_TEXT};
}}
#autoNote {{
    background: {PENDING_LIGHT};
    border: 1px solid {PENDING};
    border-radius: {px(NAV_RADIUS)}px;
    color: {PENDING_TEXT};
}}
#autoNote QLabel {{
    background: transparent;
    border: none;
    color: {PENDING_TEXT};
}}
#okBar {{
    border: 1px solid {OK_BORDER};
    border-radius: {px(CARD_RADIUS)}px;
    background: {OK_LIGHT};
}}
#okBar #barText {{
    color: {OK_TEXT};
}}
#codeBox {{
    min-height: {px(40)}px;
    border: 1px solid {CONTROL_BORDER};
    border-radius: {px(6)}px;
    background: {CARD_BG};
    font-size: {m.font_pt(20 / 13)}pt;
    font-weight: 600;
    letter-spacing: 4px;
}}
#codeBox:focus {{
    border: 2px solid {PRIMARY};
}}
#codeBox[bad="true"] {{
    border-color: {LIVE};
    background: {ERROR_LIGHT};
}}
#codeDash {{
    color: {TEXT_MUTED};
    font-size: {m.font_pt(20 / 13)}pt;
}}
#historyDay {{
    color: {TEXT_MUTED};
    font-size: {m.font_pt(FONT_SMALL)}pt;
    font-weight: 600;
}}
#historyLive {{
    color: {LIVE};
}}
#historyText {{
    color: {TEXT_MUTED};
}}
QDialog#maintenanceDialog {{
    background: {WINDOW_BG};
}}
QListWidget#licenseList, QPlainTextEdit#licenseText {{
    background: {CARD_BG};
    border: 1px solid {CARD_BORDER};
    border-radius: 6px;
    padding: 4px;
}}
QListWidget#licenseList {{
    background: {SIDEBAR_BG};
    outline: 0;
}}
QListWidget#licenseList::item {{
    padding: 5px 8px;
    border-radius: 5px;
}}
QListWidget#licenseList::item:selected {{
    background: {PRIMARY_LIGHT};
    color: {PRIMARY};
    font-weight: 600;
}}
#scRow, #stepRow {{
    background: transparent;
    border-bottom: 1px solid {CARD_BORDER};
}}
#scRow:hover, #stepRow:hover {{
    background: {SIDEBAR_BG};
}}
#stepRow[marker="true"] {{
    border-bottom: 2px solid {SCENARIO_GRID};
}}
#stepRow[last="true"] {{
    border-bottom: none;
}}
#scRow[open="true"], #stepRow[open="true"] {{
    background: {PRIMARY_LIGHT};
}}
#scGroupRule {{
    background: {CONTROL_BORDER};
}}
#scSteps {{
    border-left: 2px solid {PRIMARY};
    border-bottom: 2px solid {PRIMARY};
    background: transparent;
}}
#scName[open="true"], #stepTitle[open="true"] {{
    color: {PRIMARY};
    font-weight: 600;
}}
#scMuted, #stepDetail {{
    color: {TEXT_MUTED};
}}
#scRunning {{
    color: {CONNECTED};
}}
#scNote {{
    color: {PENDING_TEXT};
}}
#addDashed {{
    background: transparent;
    border: 1px dashed {CONTROL_BORDER};
    border-radius: {px(NAV_RADIUS)}px;
    padding: {px(7)}px {px(16)}px;
    color: {TEXT_MUTED};
}}
#addDashed::menu-indicator, #pill::menu-indicator {{
    image: none;
    width: 0px;
}}
QDateEdit#field::drop-down {{
    border: none;
    width: {px(18)}px;
}}
#addDashed:hover {{
    background: {CARD_BG};
    color: {TEXT};
}}
#pill[tone="stop"] {{
    color: {LIVE};
    border-color: {LIVE};
}}
#pill[tone="resume"] {{
    color: {SCENARIO_RESUME};
    border-color: {SCENARIO_RESUME};
}}
#breadcrumb {{
    font-size: {m.font_pt():.1f}pt;
}}
QScrollArea, #roomGrid, #securityBody, #roomsBody, #roomsGrid, #orderBody, #orderColumn, #maintenanceBody, #appearanceBody, #messagesBody, #updatesBody,
#soundsBody, #aboutBody, #scenariosBody, #editorBody, #previewBody, #studentsBody, #roleScrollBody {{
    background: transparent;
    border: none;
}}
"""
