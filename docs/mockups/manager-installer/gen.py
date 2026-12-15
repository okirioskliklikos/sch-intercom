"""Mockups εγκαταστάτη Manager (+ σελίδα Client) στο στυλ του εγκεκριμένου οδηγού Client
(kodikos-egkatastasis/gen.py). Εκτέλεση: python gen.py -> PNG δίπλα."""
from pathlib import Path
import re, sys

HERE = Path(__file__).resolve().parent
SRC = Path("/mnt/project-files/kodikos-egkatastasis/gen.py").read_text(encoding="utf-8")
ns = {}
for name in ("WIZ_CSS", "STATUS_CSS", "BOX_ICON"):
    m = re.search(rf'^{name} = (\(.*?\)|""".*?""")\n', SRC, re.S | re.M)
    ns[name] = eval(m.group(1))
CSS = ns["WIZ_CSS"] + ns["STATUS_CSS"] + """
body { margin:0; }
.wiz .bd p { margin:0 0 8px; }
.wiz .opt { display:flex; gap:8px; margin-top:12px; align-items:flex-start; }
.wiz .cb { width:13px; height:13px; border:1px solid #333; flex:none; margin-top:1px; box-sizing:border-box; display:grid; place-items:center; font-size:10px; line-height:1; background:#fff; }
.wiz .cb.on { background:#0078d7; border-color:#0078d7; color:#fff; }
.wiz .rb { width:13px; height:13px; border:1px solid #333; border-radius:50%; flex:none; margin-top:1px; box-sizing:border-box; display:grid; place-items:center; background:#fff; }
.wiz .rb.on::after { content:""; width:7px; height:7px; border-radius:50%; background:#0078d7; }
.wiz .rb.on { border-color:#0078d7; }
.wiz .opt .d { color:#555; font-size:11.5px; display:block; margin-top:2px; }
.wiz .opt b { font-weight:600; }
.wiz .st.info { color:#444; } .wiz .st.info .dot { background:#0078d7; font-style:italic; font-family:Georgia,serif; }
.wiz .st.warn { color:#444; } .wiz .st.warn .dot { background:#e0a100; }
.wiz .bar { width:514px; height:15px; border:1px solid #bcbcbc; background:#e6e6e6; margin-top:6px; }
.wiz .bar i { display:block; height:100%; width:78%; background:#06b025; }
.wiz .small { color:#555; font-size:11.5px; margin-top:14px; }
.wiz .btn.wide { width:auto; padding:0 14px; }
.wiz .side { position:absolute; left:0; top:31px; bottom:49px; width:164px; background:linear-gradient(160deg,#1d5a99,#0e7490); display:grid; place-items:center; }
.wiz .fin { position:absolute; left:164px; right:0; top:31px; padding:22px 24px 0 24px; }
.wiz .fin h1 { font-size:16px; font-weight:400; margin:0 0 14px; color:#000; }
.wiz .fin .st { position:static; margin-top:8px !important; }
.wiz .redline { margin-top:10px; }
.tbico { width:16px; height:16px; border-radius:4px; background:#0e7490 radial-gradient(circle,#fff 0 2px,transparent 2.5px 4px,#fff 4.5px 5.3px,transparent 5.8px); display:inline-block; }
.wiz .codewrap { text-align:center; } .wiz .codewrap .coderow2 { justify-content:center; padding-left:0; }
.wiz .codelbl { font-weight:600; margin-top:18px; }
.wiz .coderow2 { display:flex; align-items:center; gap:10px; margin-top:6px; }
.wiz .bigcode { width:270px; height:44px; box-sizing:border-box; background:#f3f7fc; border:2px solid #c9d8ec; border-radius:10px;
  display:flex; align-items:center; justify-content:center; gap:9px; font: 600 21px/1 Consolas, "DejaVu Sans Mono", monospace; color:#164a80; letter-spacing:2px; }
.wiz .bigcode i { width:10px; height:2.5px; background:#5b6575; border-radius:1.5px; display:block; }
.wiz .copy { width:44px; height:44px; box-sizing:border-box; border:2px solid #c9d8ec; border-radius:10px; background:#f3f7fc; display:grid; place-items:center; }

"""

def ico(path):
    return (f'<svg class="ico" viewBox="0 0 48 48" fill="none" stroke="#3b78c2" stroke-width="1.6" '
            f'stroke-linecap="round" stroke-linejoin="round">{path}</svg>')

BOX = ns["BOX_ICON"]
LIST = ico('<rect x="9" y="7" width="30" height="35" rx="3" fill="#e8f1fb"/><path d="M16 17l2.5 2.5L23 15M16 27l2.5 2.5L23 25M27 18h6M27 28h6M16 36h17"/>')
TRASH = ico('<path d="M10 14h28M19 14V10h10v4" /><path d="M13 14l2 27h18l2-27z" fill="#e8f1fb"/><path d="M21 20v15M27 20v15"/>')
PROG = ico('<rect x="6" y="10" width="36" height="26" rx="2" fill="#e8f1fb"/><path d="M17 42h14M24 36v6"/><path d="M14 27h20" stroke-width="4" stroke="#bcd3ee"/><path d="M14 27h13" stroke-width="4"/>')
APP = ('<svg viewBox="0 0 64 64" width="92" height="92"><rect x="2" y="2" width="60" height="60" rx="14" fill="#ffffff" fill-opacity=".14"/>'
       '<g fill="none" stroke="#fff" stroke-width="3"><circle cx="32" cy="32" r="6"/><circle cx="32" cy="32" r="14" opacity=".85"/><circle cx="32" cy="32" r="22" opacity=".6"/></g></svg>')
VER = "1.0.7"

def frame(title, sub, icon, body, *, back=True, nxt="Επόμενο &gt;", product="Manager", nxt_ok=True, cancel=True):
    b = '<span class="btn">&lt; Πίσω</span>' if back is True else ""
    n = f'<span class="btn def{"" if nxt_ok else " dis"}{" wide" if len(nxt) > 9 else ""}">{nxt}</span>' if nxt else ""
    c = '<span class="btn" style="margin-left:6px">Ακύρωση</span>' if cancel else ""
    return f"""<div class="wiz"><div class="tb"><span class='tbico'></span>Εγκατάσταση - School Intercom {product} {VER}<span class="ctl"><span>—</span><span>☐</span><span>✕</span></span></div>
<div class="hd"><b>{title}</b><div class="sub">{sub}</div>{icon}</div>
<div class="bd">{body}</div><div class="ft">{b}{n}{c}</div></div>"""

def opt(kind, on, label, desc=""):
    box = f'<span class="{kind}{" on" if on else ""}">{"✓" if (on and kind == "cb") else ""}</span>'
    d = f'<span class="d">{desc}</span>' if desc else ""
    return f'<div class="opt">{box}<span><b>{label}</b>{d}</span></div>'

def st(kind, text, sub=""):
    dot = {"ok": "✓", "bad": "✕", "info": "i", "warn": "!"}[kind]
    s = f'<span class="sub2">{sub}</span>' if sub else ""
    return f'<div class="st {kind}"><span class="dot">{dot}</span><span>{text}{s}</span></div>'

CODE = ('<div class="codewrap"><div class="codelbl">Κωδικός εγκατάστασης για τους Clients</div><div class="coderow2"><div class="bigcode">K7QF-M2XP-9ARD</div>'
        '</div><div class="note2">Τον βρίσκετε πάντα στον Manager: Ασφάλεια → Πιστοποιητικά.</div></div>')

def finish(lines, launch=True):
    chk = opt("cb", launch, "Άνοιγμα του School Intercom Manager") if launch is not None else ""
    return f"""<div class="wiz"><div class="tb"><span class='tbico'></span>Εγκατάσταση - School Intercom Manager {VER}<span class="ctl"><span>—</span><span>☐</span><span>✕</span></span></div>
<div class="side">{APP}</div><div class="fin"><h1>Η εγκατάσταση του School Intercom Manager ολοκληρώθηκε</h1>{lines}</div><div style="position:absolute;left:188px;bottom:68px">{chk}</div>
<div class="ft"><span class="btn def">Τέλος</span></div></div>"""

VIEWS = {
 "m1-neos": frame("Βήμα 1: Εγκατάσταση", "Ο School Intercom Manager θα εγκατασταθεί σε αυτόν τον υπολογιστή.", BOX,
     f"<p>Θα εγκατασταθεί ο <b>School Intercom Manager {VER}</b> για τον λογαριασμό <b>Γραμματεία</b>.</p>"
     "<p>Στο τέλος δημιουργούνται η ταυτότητα του σχολείου και ο κωδικός εγκατάστασης για τους Clients.</p>",
     back="dis"),
 "m1-yparxei": frame("Βήμα 1: Εγκατάσταση", "Βρέθηκε εγκατεστημένος Manager σε αυτόν τον υπολογιστή.", BOX,
     f"<p>Εγκατεστημένη έκδοση: <b>1.0.6</b></p>"
     + opt("rb", True, f"Ενημέρωση σε {VER}", "Η ταυτότητα, οι αίθουσες, οι υπολογιστές, τα σενάρια και οι ρυθμίσεις διατηρούνται.")
     + opt("rb", False, "Απεγκατάσταση", "Αφαιρείται το πρόγραμμα. Τα δεδομένα του Manager διατηρούνται."),
     back="dis"),
 "m2-epiloges": frame("Βήμα 2: Επιλογές", "Τι θα γίνει επιπλέον κατά την εγκατάσταση;", LIST,
     opt("cb", True, "Συντόμευση στην επιφάνεια εργασίας")
     + opt("cb", True, "Αυτόματη εκκίνηση με τα Windows", "Ο Manager ξεκινά στην περιοχή ειδοποιήσεων (systray), χωρίς παράθυρο.")
     + opt("cb", True, "Ορισμός του δικτύου του σχολείου ως ιδιωτικού", "Το δίκτυο «Σχολείο-LAN» είναι τώρα δημόσιο. Σε δημόσιο δίκτυο οι αίθουσες δεν συνδέονται.")
     + st("info", "Θα ζητηθεί κωδικός διαχειριστή μία φορά,", "για το Windows Firewall και τη ρύθμιση δικτύου."),
     nxt="Εγκατάσταση"),
 "m3-proodos": frame("Εγκατάσταση", "Παρακαλώ περιμένετε όσο εγκαθίσταται ο School Intercom Manager.", PROG,
     "<p>Ρύθμιση Windows Firewall…</p><div class='bar'><i></i></div>", back=False, nxt=""),
 "m4-telos": finish(st("ok", "Το πρόγραμμα εγκαταστάθηκε.") + st("ok", "Το Windows Firewall ρυθμίστηκε. Το δίκτυο είναι ιδιωτικό.")
     + st("ok", "Αυτόματη εκκίνηση στο systray.") + CODE),
 "m4-apotyxia": finish(st("ok", "Το πρόγραμμα εγκαταστάθηκε.")
     + st("bad", "Δεν ρυθμίστηκε το Windows Firewall.", "Δεν δόθηκε κωδικός διαχειριστή. Οι αίθουσες δεν θα συνδέονται μέχρι να τρέξετε ξανά το setup.") + CODE),
 "m2-apegkatastasi": frame("Βήμα 2: Απεγκατάσταση", "Αφαίρεση του School Intercom Manager από αυτόν τον υπολογιστή.", TRASH,
     "<p>Θα αφαιρεθούν το πρόγραμμα, οι συντομεύσεις, η αυτόματη εκκίνηση και οι κανόνες του Windows Firewall.</p>"
     + opt("cb", False, "Διαγραφή και όλων των δεδομένων του Manager", "Ταυτότητα, αίθουσες, υπολογιστές, σενάρια, ήχοι, καταγραφές και ρυθμίσεις.")
     + st("ok", "Τα δεδομένα του Manager διατηρούνται.", "Μια νέα εγκατάσταση θα συνεχίσει με αυτά."),
     nxt="Απεγκατάσταση"),
 "m2-apegkatastasi-diagrafi": frame("Βήμα 2: Απεγκατάσταση", "Αφαίρεση του School Intercom Manager από αυτόν τον υπολογιστή.", TRASH,
     "<p>Θα αφαιρεθούν το πρόγραμμα, οι συντομεύσεις, η αυτόματη εκκίνηση και οι κανόνες του Windows Firewall.</p>"
     + opt("cb", True, "Διαγραφή και όλων των δεδομένων του Manager", "Ταυτότητα, αίθουσες, υπολογιστές, σενάρια, ήχοι, καταγραφές και ρυθμίσεις.")
     + st("bad", "Τα δεδομένα θα διαγραφούν οριστικά.", "Χωρίς backup δεν επανέρχονται και οι Clients δεν θα συνδέονται σε νέο Manager. "
          "Για backup: Ακύρωση, και στον Manager Ρυθμίσεις → Συντήρηση → Δημιουργία backup."),
     nxt="Απεγκατάσταση και διαγραφή"),
 "c4-epiloges": frame("Βήμα 4: Επιπλέον ενέργειες", "Τι θα γίνει επιπλέον κατά την εγκατάσταση;", LIST,
     opt("cb", True, "Ορισμός του δικτύου του σχολείου ως ιδιωτικού", "Το δίκτυο «Σχολείο-LAN» είναι τώρα δημόσιο.")
     + opt("cb", False, "Εξαίρεση του φακέλου στο Windows Defender")
     + st("info", "Θα ζητηθεί κωδικός διαχειριστή μία φορά.", "Αν δεν δοθεί, η εγκατάσταση ολοκληρώνεται κανονικά."),
     product="Client", nxt="Εγκατάσταση"),
}

if __name__ == "__main__":
    for k, v in VIEWS.items():
        html = f'<html><head><meta charset="utf-8"><style>{CSS}</style></head><body><div class="stage">{v}</div></body></html>'
        (HERE / f"{k}.html").write_text(html, encoding="utf-8")
    print("HTML γράφτηκαν· PNG με: node shot.js")
    sys.exit(0)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(viewport={"width": 760, "height": 560}, device_scale_factor=2)
        for k, v in VIEWS.items():
            html = f'<html><head><meta charset="utf-8"><style>{CSS}</style></head><body><div class="stage">{v}</div></body></html>'
            (HERE / f"{k}.html").write_text(html, encoding="utf-8") if "--html" in sys.argv else None
            pg.set_content(html); pg.wait_for_timeout(150); pg.screenshot(path=str(HERE / f"{k}.png"))
        b.close()
