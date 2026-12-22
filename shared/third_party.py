"""Εικονίδια και λογισμικό τρίτων: η κοινή λίστα ``shared/third_party.json`` (χωρίς Qt).

Από τη λίστα βγαίνουν (docs/third-party-assets.md):

- η σελίδα «Πληροφορίες» του Client και η καρτέλα «Πληροφορίες» του Director
  (:func:`icon_groups`, :func:`software`, :func:`license_text`),
- το ``THIRD-PARTY.txt`` μέσα στο πακέτο του Client (:func:`third_party_txt`),
- η ενότητα «Εικονίδια και λογισμικό τρίτων» του README (:func:`readme_section`).

Οι αναφορές δεν γράφονται με το χέρι πουθενά αλλού· στη σελίδα ομαδοποιούνται ανά πηγή και
δημιουργό (απόφαση χρήστη 6/12/2026), οπότε όταν φύγει το τελευταίο εικονίδιο ενός
δημιουργού φεύγει και η γραμμή του.
"""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "third_party.json"
ICONS_DIR = ROOT / "ui" / "assets" / "third_party"
LICENSES_DIR = ROOT / "licenses"
CLIENT = "client"
DIRECTOR = "director"
APPS = (CLIENT, DIRECTOR, "editor")
README_BEGIN = "<!-- third-party:begin (παράγεται από shared/third_party.json) -->"
README_END = "<!-- third-party:end -->"
APP_NAMES = {CLIENT: "School Intercom Client", DIRECTOR: "School Intercom Manager"}


@lru_cache(maxsize=1)
def data() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))


def icon_path(file: str) -> Path:
    return ICONS_DIR / file


def icons(app: str | None = None) -> list[dict]:
    """Όλα τα εικονίδια τρίτων (και τα λογότυπα πηγών) ή μόνο όσα χρησιμοποιεί η εφαρμογή."""
    return [entry for entry in data()["icons"] if app is None or app in entry["apps"]]


def icon(file: str) -> dict:
    for entry in data()["icons"]:
        if entry["file"] == file:
            return entry
    raise KeyError(file)


def logo(source: str) -> dict | None:
    """Το λογότυπο μιας πηγής (π.χ. Flaticon) για τη γραμμή της στη σελίδα."""
    for entry in data()["icons"]:
        if entry.get("logo_of") == source:
            return entry
    return None


def icon_groups(app: str) -> list[dict]:
    """Μία γραμμή ανά πηγή και δημιουργό, για τα εικονίδια που χρησιμοποιεί η εφαρμογή.

    Τα λογότυπα πηγών μετρούν μόνο μαζί με άλλα εικονίδια της ίδιας πηγής: χωρίς κανένα
    εικονίδιο τρίτων η κάρτα «Εικονίδια» δεν εμφανίζεται."""
    used = [entry for entry in icons(app) if not entry.get("logo_of")]
    sources = {entry["source"] for entry in used}
    entries = used + [entry for entry in icons(app)
                      if entry.get("logo_of") and entry["source"] in sources]
    groups: dict[tuple[str, str], dict] = {}
    for entry in entries:
        key = (entry["source"], entry["author"])
        group = groups.setdefault(key, {
            "source": entry["source"], "author": entry["author"],
            "source_url": entry["source_url"], "packs": [], "licenses": [],
            "files": [], "logo": None})
        if entry.get("pack") and entry["pack"] not in group["packs"]:
            group["packs"].append(entry["pack"])
        if entry["license"] not in group["licenses"]:
            group["licenses"].append(entry["license"])
        group["files"].append(entry["file"])
    for group in groups.values():
        found = logo(group["source"])
        group["logo"] = found["file"] if found else None
        group["title"] = f"Icons created by {group['author']} - {group['source']}"
        group["detail"] = detail_line(group)
    return list(groups.values())


def detail_line(group: dict) -> str:
    """«Πακέτο GDPR · Flaticon License, δωρεάν χρήση με αναφορά»."""
    parts = []
    if group["packs"]:
        word = "Πακέτο" if len(group["packs"]) == 1 else "Πακέτα"
        parts.append(f"{word} {', '.join(group['packs'])}")
    licenses = data()["licenses"]
    names = []
    for key in group["licenses"]:
        info = licenses[key]
        names.append(f"{info['name']}, {info['summary']}" if info.get("summary")
                     else info["name"])
    parts.append("; ".join(names))
    return " · ".join(parts)


def software(app: str) -> list[dict]:
    return [entry for entry in data()["software"] if app in entry["apps"]]


def link_text(url: str) -> str:
    """Μόνο ο τόπος: «https://www.qt.io» → «qt.io», «https://github.com/a/b» → «github.com»
    (η πλήρης διεύθυνση στο tooltip· η σελίδα χωρά και σε στενό παράθυρο)."""
    host = url.split("://", 1)[-1].split("/", 1)[0]
    return host[4:] if host.startswith("www.") else host


def attributions(app: str | None = None) -> list[tuple[str, str]]:
    """(φράση, link) κάθε εικονιδίου, όπως ακριβώς τη δίνει η πηγή."""
    return [(entry["attribution"], entry["attribution_url"]) for entry in icons(app)]


def _read_license(name: str, app: str | None) -> str:
    text = (LICENSES_DIR / name).read_text(encoding="utf-8")
    if "{attributions}" in text:
        lines = "\n".join(f"- {phrase} ({url})" for phrase, url in attributions(app))
        text = text.replace("{attributions}", lines)
    return text.rstrip() + "\n"


def license_text(entry: dict, app: str | None = None) -> str:
    """Πλήρες κείμενο άδειας ενός λογισμικού ή μιας άδειας εικονιδίων (π.χ. LGPL + GPL)."""
    return "\n\n".join(_read_license(name, app) for name in entry["texts"])


def license_entries(app: str) -> list[dict]:
    """Ό,τι δείχνει ο διάλογος «Κείμενα αδειών…»: λογισμικό, μετά οι άδειες εικονιδίων."""
    found = [{"name": entry["name"], "texts": entry["texts"]} for entry in software(app)]
    licenses = data()["licenses"]
    seen = []
    for group in icon_groups(app):
        for key in group["licenses"]:
            if key not in seen:
                seen.append(key)
                found.append({"name": licenses[key]["name"], "texts": licenses[key]["texts"]})
    return found


def third_party_txt(app: str = CLIENT) -> str:
    """Το THIRD-PARTY.txt του πακέτου: αναφορές εικονιδίων, λίστα λογισμικού, πλήρη κείμενα."""
    rule = "=" * 72
    out = [f"{APP_NAMES[app]} — εικονίδια και λογισμικό τρίτων", rule, ""]
    used = icons(app)
    if used:
        out += ["ΕΙΚΟΝΙΔΙΑ", ""]
        for entry in used:
            out.append(f"{entry['attribution']}: {entry['attribution_url']}")
            out.append(f"    {entry['file']} · {entry['used_in']}")
        out.append("")
    out += ["ΛΟΓΙΣΜΙΚΟ", ""]
    for entry in software(app):
        out.append(f"{entry['name']} — {entry['license']} — {entry['url']}")
    out.append("")
    for entry in license_entries(app):
        out += [rule, entry["name"], rule, "", license_text(entry, app)]
    return "\n".join(out).rstrip() + "\n"


def readme_section() -> str:
    """Η ενότητα του README ανάμεσα στα README_BEGIN/README_END."""
    lines = [README_BEGIN, ""]
    if icons():
        lines += ["### Εικονίδια", ""]
    for entry in icons():
        lines.append(f'- <a href="{entry["attribution_url"]}" '
                     f'title="{entry["attribution"].split(" icons ", 1)[0].lower()} icons">'
                     f'{entry["attribution"]}</a> ({entry["file"]}: {entry["used_in"]})')
    if icons():
        lines.append("")
    lines += ["### Λογισμικό ανοιχτού κώδικα", "",
              "| Λογισμικό | Άδεια | Εφαρμογές |", "|---|---|---|"]
    for entry in data()["software"]:
        apps = ", ".join({CLIENT:"Client", DIRECTOR:"Manager","editor":"Editor"}[app] for app in entry["apps"])
        lines.append(f"| [{entry['name']}]({entry['url']}) | {entry['license']} | {apps} |")
    lines += ["", "Τα πλήρη κείμενα των αδειών είναι στο `shared/licenses/`, στη σελίδα "
              "«Πληροφορίες» των εφαρμογών και στο `THIRD-PARTY.txt` του πακέτου του Client.",
              "", README_END]
    return "\n".join(lines)


def update_readme(text: str) -> str:
    """Αντικαθιστά την ενότητα του README (ή την προσθέτει στο τέλος)."""
    section = readme_section()
    if README_BEGIN in text and README_END in text:
        head, rest = text.split(README_BEGIN, 1)
        tail = rest.split(README_END, 1)[1]
        return head + section + tail
    return text.rstrip() + "\n\n## Εικονίδια και λογισμικό τρίτων\n\n" + section + "\n"


def problems() -> list[str]:
    """Ελέγχει ότι λίστα και αρχεία συμφωνούν (tests/test_third_party.py)."""
    found = []
    files = ({path.name for path in ICONS_DIR.iterdir() if path.is_file()}
             if ICONS_DIR.is_dir() else set())
    listed = [entry["file"] for entry in data()["icons"]]
    for name in sorted(files - set(listed)):
        found.append(f"εικονίδιο χωρίς εγγραφή: {name}")
    for name in listed:
        if name not in files:
            found.append(f"εγγραφή χωρίς αρχείο: {name}")
    if len(listed) != len(set(listed)):
        found.append("διπλή εγγραφή εικονιδίου")
    keys = ("file", "used_in", "apps", "source", "source_url", "author", "license",
            "attribution", "attribution_url")
    for entry in data()["icons"]:
        for key in keys:
            if not entry.get(key):
                found.append(f"{entry.get('file')}: λείπει το {key}")
        if entry.get("license") not in data()["licenses"]:
            found.append(f"{entry.get('file')}: άγνωστη άδεια {entry.get('license')}")
        if not set(entry.get("apps", [])) <= set(APPS):
            found.append(f"{entry.get('file')}: άγνωστη εφαρμογή")
    texts = [name for entry in data()["software"] for name in entry["texts"]]
    texts += [name for info in data()["licenses"].values() for name in info["texts"]]
    for name in texts:
        if not (LICENSES_DIR / name).is_file():
            found.append(f"λείπει το κείμενο άδειας {name}")
    for path in LICENSES_DIR.iterdir():
        if path.is_file() and path.name not in texts:
            found.append(f"κείμενο άδειας που δεν χρησιμοποιείται: {path.name}")
    return found


def main(argv: list[str] | None = None) -> int:
    """``python -m shared.third_party --readme`` ενημερώνει το README·
    ``--txt [client|director]`` τυπώνει το THIRD-PARTY.txt· χωρίς όρισμα ελέγχει τη λίστα."""
    import argparse
    parser = argparse.ArgumentParser(description="Εικονίδια και λογισμικό τρίτων")
    parser.add_argument("--readme", action="store_true", help="ενημέρωση της ενότητας του README")
    parser.add_argument("--txt", choices=APPS, default=None, help="τύπωσε το THIRD-PARTY.txt")
    args = parser.parse_args(argv)
    if args.readme:
        readme = ROOT.parent / "README.md"
        readme.write_text(update_readme(readme.read_text(encoding="utf-8")), encoding="utf-8")
        print(f"Ενημερώθηκε: {readme}")
    if args.txt:
        print(third_party_txt(args.txt), end="")
    found = problems()
    for problem in found:
        print(f"ΠΡΟΒΛΗΜΑ: {problem}")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
