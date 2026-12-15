"""build-release: μία εντολή για τις εκδόσεις (σήμερα ο Client· αργότερα και ο Manager, με
την ίδια έκδοση). Το αρχείο του Client κάνει πρώτη εγκατάσταση ΚΑΙ ενημέρωση.

Στα Windows, από τον φάκελο του repository:

    build-release <κλειδί.pem>           (στο PowerShell: .\\build-release ...)  επόμενη έκδοση αυτόματα
    build-release <κλειδί.pem> 1.1.0                                            ακριβώς αυτή

Το <κλειδί.pem> είναι το ιδιωτικό κλειδί υπογραφής εκδόσεων (tools/release_keygen.py).

Βγάζει το dist\\sch-intercom-client-<έκδοση>.exe: setup.exe (Inno Setup) με κολλημένο στο
τέλος το υπογεγραμμένο πακέτο ενημέρωσης (.sicu). Σε νέο υπολογιστή το τρέχετε· στον Manager
το βάζετε από Ρυθμίσεις → Ενημερώσεις → «Εισαγωγή…» (κρατιέται μόνο το .sicu).

Πριν φτιαχτεί, τρέχουν οι έλεγχοι του πακέτου (tools/client_build_check.py). Η τελευταία
έκδοση κρατιέται στο .build-release.json στη ρίζα (εκτός git). Ο κωδικός του κλειδιού
ζητείται κάθε φορά και δεν αποθηκεύεται.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shared.version import APP_VERSION, parse_version  # noqa: E402

USAGE = ("Σύνταξη: build-release <κλειδί.pem> [έκδοση]\n"
         "  π.χ.    build-release release-key.pem            (επόμενη έκδοση αυτόματα)\n"
         "          build-release release-key.pem 1.1.0      (ακριβώς αυτή)\n"
         "  <κλειδί.pem> = το ιδιωτικό κλειδί υπογραφής εκδόσεων\n"
         "  (στο PowerShell: .\\build-release ...)")
#: Τελευταία επιτυχημένη έκδοση (εκτός git, .gitignore).
STATE_FILE = ROOT / ".build-release.json"
DIST = ROOT / "dist"
#: Οι αυτόματες δοκιμές δεν αλλάζουν την αποθηκευμένη κατάσταση.
NO_REMEMBER_ENV = "SCH_BUILD_RELEASE_NO_REMEMBER"
#: Ο κωδικός του κλειδιού περνά στο client_build_check μόνο μέσω της μνήμης της διεργασίας.
PASSPHRASE_ENV = "SCH_BUILD_RELEASE_PASSPHRASE"
BUILT_PATTERN = re.compile(r"^sch-intercom-client-(\d+\.\d+\.\d+)(?:-setup)?\.exe$")


class UsageError(ValueError):
    pass


def output_name(version: str) -> str:
    return f"sch-intercom-client-{version}.exe"


def _valid(text) -> tuple[int, int, int] | None:
    try:
        return parse_version(str(text).strip())
    except ValueError:
        return None


def load_state(state_file: Path = STATE_FILE) -> dict:
    try:
        data = json.loads(Path(state_file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_state(state: dict, state_file: Path = STATE_FILE) -> None:
    Path(state_file).write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n",
                                encoding="utf-8")


def last_version(state: dict, dist: Path = DIST) -> str | None:
    """Η τελευταία έκδοση: από την κατάσταση, αλλιώς το μεγαλύτερο αρχείο Client στο dist."""
    saved = state.get("last_version")
    if _valid(saved):
        return str(saved)
    found = []
    if Path(dist).is_dir():
        for path in Path(dist).iterdir():
            match = BUILT_PATTERN.match(path.name)
            if match and _valid(match.group(1)):
                found.append(match.group(1))
    return max(found, key=parse_version) if found else None


def next_version(last: str | None) -> str:
    major, minor, patch = parse_version(last or APP_VERSION)
    return f"{major}.{minor}.{patch + 1}"


def remember(state: dict, version: str, state_file: Path = STATE_FILE) -> None:
    """Κρατά τη μεγαλύτερη έκδοση (μια παλιότερη ρητή έκδοση δεν γυρίζει πίσω τη μέτρηση)."""
    last = state.get("last_version")
    if not _valid(last) or parse_version(version) > parse_version(str(last)):
        state["last_version"] = version
    state.pop("sign_key", None)
    save_state(state, state_file)


def parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="build-release", add_help=False)
    parser.add_argument("key", nargs="?")
    parser.add_argument("version", nargs="?")
    # Μόνο για τις αυτόματες δοκιμές.
    parser.add_argument("--passphrase-env", default=None)
    parser.add_argument("--state-file", type=Path, default=None)
    parser.add_argument("--dist", type=Path, default=None)
    args, extra = parser.parse_known_args(argv)
    if extra:
        raise UsageError(f"Περιττές παράμετροι: {' '.join(extra)}")
    if args.key is None:
        raise UsageError("Δώστε πρώτα το αρχείο του κλειδιού υπογραφής (.pem).")
    if _valid(args.key) is not None:
        raise UsageError("Πρώτα το κλειδί υπογραφής (.pem) και μετά η έκδοση.")
    if args.version is not None and _valid(args.version) is None:
        raise UsageError(f"Μη έγκυρη έκδοση «{args.version}»· γράψτε τη ως x.y.z, π.χ. 1.0.1.")
    key = Path(args.key.strip().strip('"'))
    if not key.is_file():
        raise UsageError(f"Δεν βρέθηκε το κλειδί υπογραφής: {key}")
    try:
        text = key.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise UsageError(f"Δεν διαβάζεται το {key}: {exc}") from None
    if "PRIVATE KEY-----" not in text:
        raise UsageError(f"Το {key.name} δεν είναι ιδιωτικό κλειδί υπογραφής (π.χ. είναι "
                         "πιστοποιητικό του Manager). Δώστε το κλειδί εκδόσεων (release_keygen).")
    args.key = key
    return args


def check_key(key: Path, passphrase: str) -> str:
    """Ξεκλειδώνει το κλειδί πριν από το μεγάλο build· επιστρέφει το δημόσιο κλειδί (hex)."""
    from shared.package import PackageError, load_private_key, public_hex
    try:
        return public_hex(load_private_key(key, passphrase))
    except (PackageError, ValueError, TypeError) as exc:
        raise UsageError(f"Το κλειδί δεν ξεκλείδωσε (λάθος κωδικός;): {exc}") from None


def bundle(version: str, dist: Path) -> Path:
    """setup.exe + .sicu → dist/sch-intercom-client-<έκδοση>.exe· τα δύο μέρη στο dist/parts/."""
    from shared.package import write_bundle
    setup = dist / f"sch-intercom-client-{version}-setup.exe"
    package = dist / f"sch-intercom-client-{version}.sicu"
    for path in (setup, package):
        if not path.is_file():
            raise FileNotFoundError(f"Λείπει το {path}")
    out = write_bundle(setup, package, dist / output_name(version))
    parts = dist / "parts"
    parts.mkdir(exist_ok=True)
    for path in (setup, package):
        os.replace(path, parts / path.name)
    return out


def main(argv: list[str] | None = None, *, build=None, ask_secret=None, manager_build=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("-h", "--help", "/?", "-?"):
        print(USAGE)
        return 0
    try:
        from tools.network_commands import generate
        generate(ROOT)
        args = parse(argv)
        state_file = args.state_file or STATE_FILE
        dist = args.dist or DIST
        state = load_state(state_file)
        last = last_version(state, dist)
        version = args.version or next_version(last)
        if args.version is None:
            print(f"Έκδοση {version} (αυτόματα· τελευταία {last or 'καμία'})", flush=True)
        else:
            print(f"Έκδοση {version}", flush=True)
            if last is not None and parse_version(version) <= parse_version(last):
                print(f"ΠΡΟΣΟΧΗ: η {version} δεν είναι μεγαλύτερη από την τελευταία ({last}). "
                      "Οι ήδη εγκατεστημένοι Clients δεν θα την πάρουν ως ενημέρωση.", flush=True)
        key = args.key
        print(f"Κλειδί υπογραφής: {key}", flush=True)
        if args.passphrase_env:
            passphrase = os.environ.get(args.passphrase_env, "")
        else:
            from tools.release_sign import ask_passphrase
            passphrase = (ask_secret or (lambda: ask_passphrase(None)))()
        public = check_key(key, passphrase)
        from shared.release_keys import TRUSTED_KEYS
        if public not in TRUSTED_KEYS:
            print("ΠΡΟΣΟΧΗ: το κλειδί δεν είναι στο shared/release_keys.py· οι Clients και ο "
                  "Manager θα απορρίψουν την ενημέρωση (η εγκατάσταση δουλεύει).", flush=True)
    except UsageError as exc:
        print(f"ΣΦΑΛΜΑ: {exc}\n\n{USAGE}", file=sys.stderr, flush=True)
        return 2
    real_build = build is None
    if real_build:
        from tools import client_build_check
        build = client_build_check.main
    if real_build and manager_build is None:
        from tools import manager_build_check
        manager_build = manager_build_check.main
    dist.mkdir(parents=True, exist_ok=True)
    stage_context = tempfile.TemporaryDirectory(prefix='release-', dir=dist) if manager_build else None
    stage = Path(stage_context.name) if stage_context else dist
    os.environ[PASSPHRASE_ENV] = passphrase
    try:
        code = build(["--version", version, "--out", str(stage), "--sign", str(key),
                      "--passphrase-env", PASSPHRASE_ENV])
    finally:
        os.environ.pop(PASSPHRASE_ENV, None)
    if code == 0 and manager_build is not None:
        code = manager_build(["--version", version, "--out", str(stage)])
    if code != 0:
        if stage_context: stage_context.cleanup()
        print("\nΔεν φτιάχτηκαν οι εκδόσεις Manager/Client: απέτυχε κάποιος έλεγχος (δείτε πάνω).", flush=True)
        return code
    try:
        out = bundle(version, stage)
        if stage_context:
            # Δημοσίευση αφού ολοκληρωθούν όλοι οι έλεγχοι και τα δύο builds.
            for name in (out.name, f"sch-intercom-manager-{version}.exe"):
                if not (stage / name).is_file(): raise FileNotFoundError(name)
            for name in (out.name, f"sch-intercom-manager-{version}.exe"):
                os.replace(stage / name, dist / name)
            for name in ("parts", "release", "manager-release"):
                src = stage / name
                if src.exists(): shutil.copytree(src, dist / name, dirs_exist_ok=True)
            out = dist / out.name
            stage_context.cleanup()
    except (OSError, ValueError) as exc:
        print(f"ΣΦΑΛΜΑ: ένωση setup.exe και πακέτου ενημέρωσης: {exc}", file=sys.stderr, flush=True)
        return 1
    if not os.environ.get(NO_REMEMBER_ENV):
        remember(state, version, state_file)
    print(f"\nΈΤΟΙΜΟ: {out.resolve()} ({out.stat().st_size / 1e6:.0f} MB)\n"
          "  - Νέος υπολογιστής: τρέξτε το (χωρίς δικαιώματα διαχειριστή).\n"
          "  - Ενημέρωση: Manager → Ρυθμίσεις → Ενημερώσεις → «Εισαγωγή…» και επιλέξτε το.",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
