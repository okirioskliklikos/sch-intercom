"""run-manager: ξεκινά τον Manager με το GUI από τη ρίζα του repository.

    Windows:  .\\run-manager [επιπλέον παράμετροι]      (στο cmd: run-manager)
    Linux:    ./run-manager.sh [επιπλέον παράμετροι]

Βρίσκει μόνο του στο ~/.school-intercom/tls/ το πιστοποιητικό και το ιδιωτικό κλειδί TLS
από το περιεχόμενο των αρχείων (όχι από το όνομα). Ό,τι γράψετε μετά περνά στο
director.main (π.χ. --device 3). Με δικό σας --tls-cert/--tls-key δεν γίνεται αναζήτηση.
"""
from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TLS_DIR = Path.home() / ".school-intercom" / "tls"
MAX_PEM = 64 * 1024


class SetupError(RuntimeError):
    pass


def classify(path: Path) -> str | None:
    """«cert», «key» ή None (π.χ. το αρχείο κωδικού του κλειδιού)."""
    try:
        if not path.is_file() or path.stat().st_size > MAX_PEM:
            return None
        text = path.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return None
    if "PRIVATE KEY-----" in text:
        return "key"
    if "-----BEGIN CERTIFICATE-----" in text:
        return "cert"
    return None


def _venv_python() -> str:
    """Η εντολή python του .venv, όπως τη γράφει ο χρήστης στο τερματικό."""
    if sys.platform == "win32":
        return r".\.venv\Scripts\python"
    return ".venv/bin/python"


def find_tls(folder: Path = TLS_DIR) -> tuple[Path, Path]:
    if not folder.is_dir():
        raise SetupError(f"Δεν υπάρχει ο φάκελος {folder}. Φτιάξτε ταυτότητα TLS με:\n"
                         f"  {_venv_python()} -m director.tls_identity --cert {folder / 'director.crt'} "
                         f"--key {folder / 'director.key'}")
    found: dict[str, list[Path]] = {"cert": [], "key": []}
    for path in sorted(folder.iterdir()):
        kind = classify(path)
        if kind:
            found[kind].append(path)
    for kind, label in (("cert", "πιστοποιητικό"), ("key", "ιδιωτικό κλειδί")):
        if not found[kind]:
            raise SetupError(f"Δεν βρέθηκε {label} TLS στο {folder}.")
        if len(found[kind]) > 1:
            names = ", ".join(path.name for path in found[kind])
            raise SetupError(f"Βρέθηκαν {len(found[kind])} αρχεία με {label} στο {folder} ({names}). "
                             "Αφήστε ένα, ή δώστε --tls-cert / --tls-key.")
    return found["cert"][0], found["key"][0]


def director_args(extra: list[str], folder: Path = TLS_DIR) -> list[str]:
    args = ["--gui", *[arg for arg in extra if arg != "--gui"]]
    given = {arg.split("=", 1)[0] for arg in extra}
    if "--tls-cert" in given or "--tls-key" in given:
        return args
    cert, key = find_tls(folder)
    print(f"TLS: {cert}\n     {key}", flush=True)
    return [*args, "--tls-cert", str(cert), "--tls-key", str(key)]


def main(argv: list[str] | None = None) -> int:
    extra = list(sys.argv[1:] if argv is None else argv)
    try:
        args = director_args(extra)
    except SetupError as exc:
        print(f"ΣΦΑΛΜΑ: {exc}", file=sys.stderr, flush=True)
        return 2
    from director import main as director_main
    sys.argv = ["director.main", *args]
    director_main.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
