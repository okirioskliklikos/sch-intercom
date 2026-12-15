import sys
sys.path.insert(0, "/home/user/sch-intercom")
import director.notices as n
import director.qt_gui as g
TEXT = ("Το δίκτυο αυτού του υπολογιστή είναι <b>δημόσιο</b>. "
        "Οι αίθουσες δεν μπορούν να συνδεθούν.")
n.full_html = lambda waiting, limit: TEXT
orig = g.DirectorWindow._build_capacity_bars
def patched(self, layout):
    orig(self, layout)
    self.full_bar.add_button(g.action_button("Ορισμός ως ιδιωτικού…", "secondaryAction"))
g.DirectorWindow._build_capacity_bars = patched
from tools import security_demo
sys.argv = ["security_demo"] + sys.argv[1:]
security_demo.main()
