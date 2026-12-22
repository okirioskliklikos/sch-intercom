"""Μονόχρωμα γραμμικά εικονίδια και εικονίδιο εφαρμογής (απαιτεί PySide6).

Οι διαδρομές SVG είναι ίδιες με το docs/mockups/director-main.html. Το χρώμα
δίνεται πάντα ως token από το `shared.ui.theme`.
"""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from shared.ui import theme

# Εσωτερικό <svg viewBox="0 0 24 24">, χρώμα μέσω currentColor.
_PATHS = {
    "editor_brush": '<path d="M3 4h14v6H3zM17 7h4v6H10v3M8 16h4v6H8z"/>',
    "editor_top": '<path d="M3 4h18M12 20V8m-4 4 4-4 4 4"/>',
    "editor_middle": '<path d="M3 12h18M12 2v7m-3-3 3 3 3-3M12 22v-7m-3 3 3-3 3 3"/>',
    "editor_bottom": '<path d="M3 20h18M12 4v12m-4-4 4 4 4-4"/>',
    "editor_fit": '<path d="M3 9V4h6m6 0h6v5M3 15v5h6m6 0h6v-5M8 9h8v6H8z"/>',
    "editor_highlight": '<path d="M3 21h18M5 14L16 3l5 5-11 11zM5 14l-2 5h7"/>',
    "editor_pointer": '<path d="M4 3l16 9-7 1 4 7-3 2-4-7-4 5z"/>',
    "editor_redo": '<path d="M15 5l6 6-6 6M21 11H9q-6 0-6 8"/>',
    "editor_undo": '<path d="M9 5l-6 6 6 6M3 11h12q6 0 6 8"/>',
    "editor_picture": '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8" cy="9" r="2"/><path d="M4 18l5-5 3 3 4-5 5 6"/>',
    "editor_save": '<path d="M4 3h13l4 4v14H3V3zM7 3v6h9V3M7 21v-8h10v8"/>',
    "editor_edit": '<path d="M4 16L17 3l4 4L8 20l-5 1zM14 6l4 4"/>',
    "editor_options": '<path d="M3 6h4m4 0h10M3 12h10m4 0h4M3 18h4m4 0h10"/><circle cx="9" cy="6" r="2"/><circle cx="15" cy="12" r="2"/><circle cx="9" cy="18" r="2"/>',
    "chat_clock": '<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>',
    "displays": '<rect x="1" y="3" width="13" height="9" rx="1"/><path d="M7 12v3M4 15h5"/><rect x="11" y="11" width="12" height="8" rx="1"/><path d="M17 19v2M14 21h6"/>',
    "send": '<path d="M22 2 15 22 11 13 2 9Z M11 13 22 2"/>',
    "users": '<circle cx="9" cy="7" r="4"/><path d="M2 21v-2a7 7 0 0 1 14 0v2M16 4a4 4 0 0 1 0 7M18 14a6 6 0 0 1 4 6"/>',
    "back": '<path d="M15 5 8 12l7 7"/>',
    "home": '<path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
    "rooms": ('<rect x="3" y="3" width="7" height="7" rx="1.5"/>'
              '<rect x="14" y="3" width="7" height="7" rx="1.5"/>'
              '<rect x="3" y="14" width="7" height="7" rx="1.5"/>'
              '<rect x="14" y="14" width="7" height="7" rx="1.5"/>'),
    "announcements": '<path d="M3 10v4h4l7 5V5L7 10z"/><path d="M18 8a5 5 0 0 1 0 8"/>',
    "scenarios": '<path d="M4 6h16M4 12h16M4 18h10"/>',
    "logs": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    # Μηνύματα (minimata/v1, 18/12/2026): συννεφάκι με δύο γραμμές.
    "user": '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-5 3.5-8 8-8s8 3 8 8"/>',
    "messages": ('<path d="M4 5h16a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H9l-5 4V6a1 1 0 0 1 1-1z"/>'
                 '<path d="M8 10h8M8 13h5"/>'),
    # Γρανάζι (απόφαση 22/11/2026, ui-style.md §4).
    "settings": ('<circle cx="12" cy="12" r="3"/>'
                 '<path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83'
                 'l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0'
                 'v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1'
                 '-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3'
                 'a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82'
                 'l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9'
                 'a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51'
                 ' 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06'
                 'a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4'
                 'h-.09a1.65 1.65 0 0 0-1.51 1z"/>'),
    # Ασπίδα με τικ για τη σελίδα «Ασφάλεια» (ui-style.md §4, §6).
    "security": ('<path d="M12 3 5 6v5c0 4.5 3 8 7 10 4-2 7-5.5 7-10V6z"/>'
                 '<path d="m9 12 2 2 4-4"/>'),
    "trash": ('<path d="M5 6.5h14M10 6.5V4.5h4v2M7 6.5v11.5a2 2 0 0 0 2 2h6'
              'a2 2 0 0 0 2-2V6.5M10.5 10v6.5M13.5 10v6.5"/>'),
    "check": '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    # Επιβεβαίωση ακρόασης (Ιστορικό Manager και Client).
    "check_circle": '<circle cx="12" cy="12" r="9"/><path d="m8 12.3 2.8 2.8L16.5 9.5"/>',
    # Στοιχεία μενού υπολογιστή/αίθουσας (ui-style.md §6): μεταφορά σε άλλη αίθουσα (πόρτα),
    # μετονομασία (μολύβι)· η Ανάκληση χρησιμοποιεί το "trash".
    "move": ('<path d="M14 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4"/>'
             '<path d="M9 7l5 5-5 5M14 12H3"/>'),  # βέλος που μπαίνει σε πόρτα
    "edit": ('<path d="M4 20h4L19 9a2.83 2.83 0 0 0-4-4L4 16z"/>'
             '<path d="M13.5 6.5l4 4"/>'),
    # Τρεις κάθετες τελείες: μενού ενεργειών υπολογιστή/αίθουσας (ui-style.md §6).
    # Σχεδιάζεται με stroke_width ~3 (στρογγυλά άκρα = τελείες).
    # Α4: πλαίσιο «Κείμενο» (ανάπτυξη/σύμπτυξη) και εικονίδιο κειμένου.
    "chevron_right": '<path d="M9 6l6 6-6 6"/>',
    # Ιστορικό, γεγονότα υπολογιστών (mockup kodikos-egkatastasis/v3, 3/12/2026).
    "pc_ok": ('<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>'
              '<path d="m9 10 2 2 4-4"/>'),
    "pc_clone": ('<rect x="8" y="8" width="12" height="12" rx="2"/>'
                 '<path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>'),
    "pc_change": '<path d="M4 7h13l-3-3M20 17H7l3 3"/>',
    "pc_revoked": '<circle cx="12" cy="12" r="9"/><path d="M5.6 5.6l12.8 12.8"/>',
    "chevron_down": '<path d="M6 9l6 6 6-6"/>',
    "chevron_up": '<path d="M6 15l6-6 6 6"/>',
    # Σειρά αιθουσών (mockup seira-aithouson v1): βέλος κάτω και βέλος πάνω.
    "sort": '<path d="M7 4v16M3 16l4 4 4-4"/><path d="M17 20V4M13 8l4-4 4 4"/>',
    "text_lines": '<path d="M4 6h16M4 12h16M4 18h10"/>',
    "more": '<path d="M12 5h.01M12 12h.01M12 19h.01"/>',
    # Πιστοποιητικά / Συντήρηση (ui-style.md §7–§8).
    "copy": ('<rect x="9" y="9" width="11" height="11" rx="2"/>'
             '<path d="M5 15V6a2 2 0 0 1 2-2h9"/>'),
    # Συντήρηση (απόφαση χρήστη 23/11/2026, 4.2D2): ξεχωριστό εικονίδιο για κάθε ενέργεια.
    # Backup: κουτί αρχειοθέτησης με βέλος προς τα μέσα· Επαναφορά: κυκλικό βέλος επιστροφής.
    "backup": ('<rect x="3" y="4" width="18" height="5" rx="1"/>'
               '<path d="M5 9v10a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V9"/>'
               '<path d="M12 12v5M9.5 14.5 12 17l2.5-2.5"/>'),
    "restore": ('<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/>'
                '<path d="M12 8v4l3 2"/>'),
    # Επανεκκίνηση (Ρυθμίσεις → Εμφάνιση): κυκλικό βέλος δεξιόστροφα.
    "restart": '<path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/>',
    # Μητρώο υπολογιστών: βελάκι προς τα κάτω μέσα σε δίσκο (εισαγωγή) / προς τα πάνω (εξαγωγή).
    "import": ('<path d="M4 15v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4"/>'
               '<path d="M12 3v12M7.5 10.5 12 15l4.5-4.5"/>'),
    "export": ('<path d="M4 15v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4"/>'
               '<path d="M12 15V3M7.5 7.5 12 3l4.5 4.5"/>'),
    # Κύριος/Εφεδρικός (4.2D2): αλλαγή ρόλου, έναρξη (γεμάτο τρίγωνο), διακοπή,
    # ειδοποιήσεις (πληροφορία / προσοχή) και λουκέτο «Μόνο στον Κύριο».
    # 5C3: «Νέα ταυτότητα» (πρόσωπο με κυκλικό βέλος).
    "new_identity": ('<circle cx="9" cy="8" r="3.5"/>'
                     '<path d="M2.5 20c.8-3.6 3.4-5.5 6.5-5.5 1.3 0 2.5.3 3.5.9"/>'
                     '<path d="M21.5 16.5a4 4 0 1 1-1.3-3l1.3 1.2"/><path d="M21.5 12v2.7h-2.7"/>'),
    "swap": '<path d="M4 8h13l-3.5-3.5M20 16H7l3.5 3.5"/>',
    "play": '<path d="M8 5.5v13l10.5-6.5z" fill="currentColor"/>',
    "play_outline": '<path d="M7 4.5v15l12-7.5z"/>',
    # Ένταση ανακοίνωσης (Ρυθμίσεις → Ήχοι, 07/12/2026): μεγάφωνο με δύο κύματα.
    "volume": ('<path d="M3 10v4h4l6 5V5L7 10z"/><path d="M16 9a4 4 0 0 1 0 6"/>'
               '<path d="M18.5 6.5a7.5 7.5 0 0 1 0 11"/>'),
    "bell": ('<path d="M6 16V11a6 6 0 0 1 12 0v5l2 2H4z"/>'
             '<path d="M10 20a2 2 0 0 0 4 0"/>'),
    "folder": ('<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5'
               'a2 2 0 0 1-2-2z"/>'),
    "exit": '<path d="M11 4H5v16h6M10 12h10m-4-4 4 4-4 4"/>',
    "close": '<path d="M6 6l12 12M18 6 6 18"/>',
    "minus": '<path d="M7 12h10"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8v.5"/>',
    # «Πληροφορίες» (6/12/2026): σύνδεσμος εκτός εφαρμογής και κείμενο άδειας.
    "external": ('<path d="M14 4h6v6"/><path d="M20 4 11 13"/>'
                 '<path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>'),
    "document": ('<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/>'
                 '<path d="M14 3v5h5M9 13h6M9 17h6"/>'),
    "alert": '<path d="M12 3 2 20h20z"/><path d="M12 10v4M12 17v.5"/>',
    "key": '<circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M17 6l3 3M15 8l2 2"/>',
    "lock": '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    "eye": ('<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/>'
            '<circle cx="12" cy="12" r="3"/>'),
    "eye-off": ('<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/>'
                '<circle cx="12" cy="12" r="3"/><path d="M4 20 20 4"/>'),
    "mic": ('<rect x="9" y="3" width="6" height="11" rx="3"/>'
            '<path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7"/>'),
    # Διαγώνια γραμμή από πάνω δεξιά προς κάτω αριστερά (ui-style.md §4).
    "mic_off": ('<rect x="9" y="3" width="6" height="11" rx="3"/>'
                '<path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21"/><path d="M20 3L4 21"/>'),
    # Σενάρια (mockups senaria/, 8–9/12/2026).
    "music": '<path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>',
    "wait": ('<path d="M6 3h12M6 21h12"/>'
             '<path d="M7 3v2.5a5 5 0 0 0 10 0V3M7 21v-2.5a5 5 0 0 1 10 0V21"/>'),
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "image": ('<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.5"/>'
              '<path d="M21 16l-5-5-9 9"/>'),
    "film": ('<rect x="3" y="4" width="18" height="16" rx="2"/>'
             '<path d="M7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4"/>'),
    "spectrum": '<path d="M4 10v4M8 7v10M12 4v16M16 8v8M20 11v2"/>',
    "eraser": ('<path d="M7 20h13"/><path d="M4.5 15.5 14 6a2 2 0 0 1 2.8 0l2.2 2.2a2 2 0 0 1 0 '
               '2.8L11 19H7.5z"/><path d="M9.5 10l5 5"/>'),
    # «Τέλος βήματος»: σημαία τερματισμού.
    "flag": '<path d="M5 21V4"/><path d="M5 4h12l-2.5 4.5L17 13H5"/>',
    "hand": ('<path d="M8 13V5.5a1.5 1.5 0 0 1 3 0V12M11 11V4.5a1.5 1.5 0 0 1 3 0V11M14 11V6.5'
             'a1.5 1.5 0 0 1 3 0V14a6 6 0 0 1-6 6h-1a5 5 0 0 1-4-2l-3-4a1.5 1.5 0 0 1 2.3-2L8 14"/>'),
    "grip": ('<circle cx="9" cy="6" r=".6" fill="currentColor"/>'
             '<circle cx="15" cy="6" r=".6" fill="currentColor"/>'
             '<circle cx="9" cy="12" r=".6" fill="currentColor"/>'
             '<circle cx="15" cy="12" r=".6" fill="currentColor"/>'
             '<circle cx="9" cy="18" r=".6" fill="currentColor"/>'
             '<circle cx="15" cy="18" r=".6" fill="currentColor"/>'),
    "align_left": '<path d="M4 6h16M4 10h10M4 14h16M4 18h10"/>',
    "align_center": '<path d="M4 6h16M7 10h10M4 14h16M7 18h10"/>',
    "align_right": '<path d="M4 6h16M10 10h10M4 14h16M10 18h10"/>',
    "align_top": '<path d="M4 4h16"/><rect x="9" y="7" width="6" height="9" rx="1"/>',
    "align_middle": '<path d="M4 12h4M16 12h4"/><rect x="9" y="6" width="6" height="12" rx="1"/>',
    "align_bottom": '<path d="M4 20h16"/><rect x="9" y="8" width="6" height="9" rx="1"/>',
    "pause": ('<rect x="6" y="5" width="4" height="14" rx="1"/>'
              '<rect x="14" y="5" width="4" height="14" rx="1"/>'),
    "stop_fill": '<rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor"/>',
    "calendar": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
    "grid": ('<rect x="4" y="4" width="16" height="16" rx="1.5"/>'
             '<path d="M9.33 4v16M14.67 4v16M4 9.33h16M4 14.67h16"/>'),
    "replay": '<path d="M4 12a8 8 0 1 0 2.4-5.7"/><path d="M4 4v4h4"/>',
    "vol_off": '<path d="M11 5 6 9H3v6h3l5 4z"/><path d="M22 9l-6 6M16 9l6 6"/>',
    "no_color": '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M4 20 20 4"/>',
    # Μηνύματα → Μαθητές (mockup minimata v5): αναζήτηση μαθητή, «Εκτύπωση…» κωδικών.
    "search": '<circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.5 4.5"/>',
    "filter": '<path d="M4 5h16l-6 7.5V19l-4 1.5v-8z"/>',
    "print": ('<path d="M7 9V4h10v5"/><rect x="3" y="9" width="18" height="8" rx="2"/>'
              '<path d="M7 14h10v6H7z"/>'),
}


def svg_source(name: str, color: str, stroke_width: float = 1.8) -> bytes:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="{stroke_width}" stroke-linecap="round" '
        f'stroke-linejoin="round" color="{color}">{_PATHS[name]}</svg>'
    ).encode()


def render(painter: QPainter, name: str, color: str, rect: QRectF,
           stroke_width: float = 1.8) -> None:
    QSvgRenderer(QByteArray(svg_source(name, color, stroke_width))).render(painter, rect)


def pixmap(name: str, color: str, size: int, *, ratio: float = 2.0,
           stroke_width: float = 1.8) -> QPixmap:
    pm = QPixmap(QSize(round(size * ratio), round(size * ratio)))
    pm.fill(Qt.GlobalColor.transparent)
    pm.setDevicePixelRatio(ratio)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    render(painter, name, color, QRectF(0, 0, size, size), stroke_width)
    painter.end()
    return pm


def icon(name: str, color: str, *, disabled_color: str | None = None,
         selected_color: str | None = None, size: int = 16,
         stroke_width: float = 1.8) -> QIcon:
    """Εικονίδιο με προαιρετικά χρώματα για ανενεργή/επιλεγμένη κατάσταση."""
    result = QIcon()
    sw = {"stroke_width": stroke_width}
    result.addPixmap(pixmap(name, color, size, **sw), QIcon.Mode.Normal, QIcon.State.Off)
    result.addPixmap(pixmap(name, selected_color or color, size, **sw), QIcon.Mode.Normal,
                     QIcon.State.On)
    result.addPixmap(pixmap(name, disabled_color or color, size, **sw), QIcon.Mode.Disabled)
    return result


def app_icon() -> QIcon:
    """Εικονίδιο «κύματα» από το μοναδικό αρχείο πηγής SVG (ui-style.md §3)."""
    renderer = QSvgRenderer(str(theme.APP_ICON_SVG))
    result = QIcon()
    for size in (16, 20, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(painter, QRectF(0, 0, size, size))
        painter.end()
        result.addPixmap(pm)
    return result


def app_pixmap(size: int, *, ratio: float = 2.0) -> QPixmap:
    pm = QPixmap(round(size * ratio), round(size * ratio))
    pm.fill(Qt.GlobalColor.transparent)
    pm.setDevicePixelRatio(ratio)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(str(theme.APP_ICON_SVG)).render(painter, QRectF(0, 0, size, size))
    painter.end()
    return pm
