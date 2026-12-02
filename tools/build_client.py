"""setup.exe του Client με το πιστοποιητικό του Manager μέσα: το pem και (προαιρετικά) η έκδοση.

Στα Windows, από τον φάκελο του repository:

    build-client C:\\κάπου\\manager-ca.pem [1.0.1]      (στο PowerShell: .\\build-client ...)

Χωρίς έκδοση: η επόμενη από την τελευταία επιτυχημένη (αρχείο .build-client-version στη ρίζα,
εκτός git· την πρώτη φορά από το μεγαλύτερο setup.exe στο dist, αλλιώς από την 1.0.0).

Ελέγχει το πιστοποιητικό (τυπώνει το αποτύπωμα για σύγκριση με το Ασφάλεια →
Πιστοποιητικά του Manager), τρέχει τους ελέγχους του πακέτου (tools/client_build_check.py)
και βγάζει το dist\\sch-intercom-client-<έκδοση>-setup.exe. Το setup.exe δεν χρειάζεται
πλέον manager-ca.pem δίπλα του· το /MANAGERCERT=<αρχείο> υπερισχύει αν δοθεί.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shared.version import APP_VERSION, parse_version  # noqa: E402

USAGE = ("Σύνταξη: build-client <manager-ca.pem> [έκδοση]\n"
         "  π.χ.    build-client C:\\certs\\manager-ca.pem          (επόμενη έκδοση αυτόματα)\n"
         "          build-client C:\\certs\\manager-ca.pem 1.1.0    (ακριβώς αυτή)\n"
         "  (στο PowerShell: .\\build-client ...)")
#: Τελευταία επιτυχημένη έκδοση (εκτός git, .gitignore).
STATE_FILE = ROOT / ".build-client-version"
DIST = ROOT / "dist"
#: Οι αυτόματες δοκιμές δεν αλλάζουν την αποθηκευμένη έκδοση.
NO_REMEMBER_ENV = "SCH_BUILD_CLIENT_NO_REMEMBER"
SETUP_PATTERN = re.compile(r"^sch-intercom-client-(\d+\.\d+\.\d+)-setup\.exe$")


class CertificateError(ValueError):
    pass


def fingerprint_text(fingerprint: str) -> str:
    """Αποτύπωμα σε δύο γραμμές των 16 bytes, όπως στο Ασφάλεια → Πιστοποιητικά."""
    parts = fingerprint.split(":")
    half = (len(parts) + 1) // 2
    return ":".join(parts[:half]) + "\n" + ":".join(parts[half:])


def check_manager_cert(path: Path) -> str:
    """Ελέγχει ότι το αρχείο είναι μόνο ένα πιστοποιητικό PEM· επιστρέφει το SHA-256
    αποτύπωμά του (AA:BB:…), ίδιο με αυτό που δείχνει ο Manager."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    path = Path(path)
    if not path.is_file():
        raise CertificateError(f"Δεν βρέθηκε το αρχείο: {path}")
    data = path.read_bytes()
    if len(data) > 64 * 1024:
        raise CertificateError(f"Πολύ μεγάλο για πιστοποιητικό ({len(data)} bytes): {path}")
    text = data.decode("utf-8", errors="replace")
    if "PRIVATE KEY" in text:
        raise CertificateError("Το αρχείο περιέχει ΙΔΙΩΤΙΚΟ ΚΛΕΙΔΙ· δεν μπαίνει ποτέ σε setup.exe. "
                               "Δώστε μόνο το πιστοποιητικό (manager-ca.pem).")
    count = text.count("-----BEGIN CERTIFICATE-----")
    if count != 1:
        raise CertificateError("Το αρχείο δεν είναι πιστοποιητικό PEM" if count == 0 else
                               f"Το αρχείο έχει {count} πιστοποιητικά· χρειάζεται ένα")
    try:
        certificate = x509.load_pem_x509_certificate(data)
    except ValueError as exc:
        raise CertificateError(f"Χαλασμένο πιστοποιητικό PEM: {exc}") from None
    return certificate.fingerprint(hashes.SHA256()).hex(":").upper()


def _valid(text: str) -> tuple[int, int, int] | None:
    try:
        return parse_version(text.strip())
    except (ValueError, AttributeError):
        return None


def saved_version(state_file: Path = STATE_FILE) -> str | None:
    try:
        text = state_file.read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return text if _valid(text) else None


def last_version(state_file: Path = STATE_FILE, dist: Path = DIST) -> str | None:
    """Η τελευταία έκδοση: από το αρχείο κατάστασης, αλλιώς το μεγαλύτερο setup.exe στο dist."""
    saved = saved_version(state_file)
    if saved:
        return saved
    found = []
    if dist.is_dir():
        for path in dist.iterdir():
            match = SETUP_PATTERN.match(path.name)
            if match and _valid(match.group(1)):
                found.append(match.group(1))
    return max(found, key=parse_version) if found else None


def next_version(last: str | None) -> str:
    major, minor, patch = parse_version(last or APP_VERSION)
    return f"{major}.{minor}.{patch + 1}"


def remember(version: str, state_file: Path = STATE_FILE) -> None:
    """Κρατά τη μεγαλύτερη έκδοση (μια παλιότερη ρητή έκδοση δεν «γυρίζει πίσω» τη μέτρηση)."""
    last = saved_version(state_file)
    if last is None or parse_version(version) > parse_version(last):
        state_file.write_text(version + "\n", encoding="ascii")


def parse(argv: list[str]) -> tuple[Path, str | None]:
    if len(argv) not in (1, 2):
        raise ValueError("Δώστε το αρχείο pem και, προαιρετικά, την έκδοση.")
    if Path(argv[0]).suffix.lower() != ".pem" and _valid(argv[0]):
        raise ValueError("Πρώτα το αρχείο pem και μετά η έκδοση.")
    if len(argv) == 1:
        return Path(argv[0]), None
    cert, version = argv
    if _valid(version) is None:
        raise ValueError(f"Μη έγκυρη έκδοση «{version}»· γράψτε τη ως x.y.z, π.χ. 1.0.1.")
    return Path(cert), version


def main(argv: list[str] | None = None, *, build=None, state_file: Path | None = None,
         dist: Path | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("-h", "--help", "/?", "-?"):
        print(USAGE)
        return 0
    try:
        cert, version = parse(argv)
        fingerprint = check_manager_cert(cert)
    except ValueError as exc:
        print(f"ΣΦΑΛΜΑ: {exc}\n\n{USAGE}", file=sys.stderr, flush=True)
        return 2
    state_file = STATE_FILE if state_file is None else state_file
    last = last_version(state_file, DIST if dist is None else dist)
    if version is None:
        version = next_version(last)
        print(f"Έκδοση {version} (αυτόματα· τελευταία {last or 'καμία'})", flush=True)
    else:
        print(f"Έκδοση {version}", flush=True)
        if last is not None and parse_version(version) <= parse_version(last):
            print(f"ΠΡΟΣΟΧΗ: η {version} δεν είναι μεγαλύτερη από την τελευταία ({last}). Οι ήδη "
                  "εγκατεστημένοι Clients δεν θα την πάρουν ως ενημέρωση.", flush=True)
    print(f"Πιστοποιητικό Manager: {cert.resolve()}\nΑποτύπωμα SHA-256 (συγκρίνετε με "
          f"Ασφάλεια → Πιστοποιητικά στον Manager):\n{fingerprint_text(fingerprint)}\n", flush=True)
    if build is None:
        from tools import client_build_check
        build = client_build_check.main
    code = build(["--version", version, "--manager-cert", str(cert.resolve())])
    if code == 0 and not os.environ.get(NO_REMEMBER_ENV):
        remember(version, state_file)
        print(f"Αποθηκεύτηκε ως τελευταία έκδοση: {version}", flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
