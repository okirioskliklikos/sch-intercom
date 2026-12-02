"""setup.exe του Client με το πιστοποιητικό του Manager μέσα: δύο παράμετροι μόνο.

Στα Windows, από τον φάκελο του repository:

    build-client C:\\κάπου\\manager-ca.pem 1.0.1        (στο PowerShell: .\\build-client ...)

Ελέγχει το πιστοποιητικό (τυπώνει το αποτύπωμα για σύγκριση με το Ασφάλεια →
Πιστοποιητικά του Manager), τρέχει τους ελέγχους του πακέτου (tools/client_build_check.py)
και βγάζει το dist\\sch-intercom-client-<έκδοση>-setup.exe. Το setup.exe δεν χρειάζεται
πλέον manager-ca.pem δίπλα του· το /MANAGERCERT=<αρχείο> υπερισχύει αν δοθεί.
"""
from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shared.version import parse_version  # noqa: E402

USAGE = ("Σύνταξη: build-client <manager-ca.pem> <έκδοση>\n"
         "  π.χ.    build-client C:\\certs\\manager-ca.pem 1.0.1\n"
         "  (στο PowerShell: .\\build-client C:\\certs\\manager-ca.pem 1.0.1)")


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


def parse(argv: list[str]) -> tuple[Path, str]:
    if len(argv) != 2:
        raise ValueError("Χρειάζονται ακριβώς δύο παράμετροι: το αρχείο pem και η έκδοση.")
    cert, version = argv
    if Path(version).suffix.lower() == ".pem":
        raise ValueError("Πρώτα το αρχείο pem και μετά η έκδοση.")
    try:
        parse_version(version)
    except ValueError:
        raise ValueError(f"Μη έγκυρη έκδοση «{version}»· γράψτε τη ως x.y.z, π.χ. 1.0.1.") from None
    return Path(cert), version


def main(argv: list[str] | None = None, *, build=None) -> int:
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
    print(f"Πιστοποιητικό Manager: {cert.resolve()}\nΑποτύπωμα SHA-256 (συγκρίνετε με "
          f"Ασφάλεια → Πιστοποιητικά στον Manager):\n{fingerprint_text(fingerprint)}\n", flush=True)
    if build is None:
        from tools import client_build_check
        build = client_build_check.main
    return build(["--version", version, "--manager-cert", str(cert.resolve())])


if __name__ == "__main__":
    sys.exit(main())
