"""Κοινά για τα live tests: εγγραφή με κωδικό εγκατάστασης (Δ, απόφαση χρήστη 2/12/2026).

Ο δοκιμαστικός Manager ξεκινά με γνωστό κωδικό (κρυφό ``--test-install-code``) και ο Client
εγγράφεται με ``client.main --install-code`` (εγκρίνεται αμέσως). Ο Manager γράφει τότε
«[Εγγραφή] Εγκρίθηκε αυτόματα (…): <αίθουσα> · <υπολογιστής> (…)».
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess

#: Ο κωδικός των live tests (ίδιος με τα mockups· ποτέ σε πραγματική εγκατάσταση).
TEST_CODE = "K7QF-M2XP-9ARD"
APPROVED = "Εγκρίθηκε αυτόματα"


def manager_args(code: str = TEST_CODE) -> list[str]:
    return ["--test-install-code", code]


def with_own_ca(args: list[str], folder: Path) -> list[str]:
    """Ο Client κρατά το πιστοποιητικό του Manager στον δικό του φάκελο (όπως στην
    εγκατάσταση), ώστε η εγγραφή να μη γράφει ποτέ πάνω στο αρχείο του Manager."""
    args = list(args)
    if "--tls-ca" in args:
        args[args.index("--tls-ca") + 1] = str(Path(folder) / "manager-ca.pem")
    return args


def install(process_class, args: list[str], folder: Path, *, room: str, name: str,
            code: str = TEST_CODE, label: str = "", timeout: float = 60) -> tuple[int, object]:
    """``client.main --install-code``· επιστρέφει (κωδικός εξόδου, διεργασία)."""
    process = process_class(["-m", "client.main", *with_own_ca(args, folder),
                             "--install-code", code, "--room", room, "--computer-name", name],
                            label=label or f"Εγγραφή {name}")
    try:
        rc = process.proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.stop()
        rc = -1
    if rc == 0:   # να διαβαστεί όλη η έξοδος πριν από τους ελέγχους
        process.wait_for("Ο υπολογιστής εγκρίθηκε.", timeout=3)
    return rc, process


def client_id(identity_file: Path) -> str | None:
    try:
        return json.loads(Path(identity_file).read_text(encoding="utf-8"))["client_id"]
    except (OSError, ValueError, KeyError):
        return None


def wait_approved(director, room: str, name: str, *, since: int = 0,
                  timeout: float = 15) -> str | None:
    """Η γραμμή αυτόματης έγκρισης του Manager για αυτόν τον υπολογιστή (ή None)."""
    return director.wait_for(APPROVED, f"{room} · {name} (", since=since, timeout=timeout)


def enrollment_server(cert: Path, key: Path, trust, registry_file: Path, *,
                      code: str = TEST_CODE, **options):
    """Θύρα εγγραφής για Manager μέσα στη διεργασία της δοκιμής, όπως στο ``director.main``.

    Ο κωδικός ορίζεται μόνο αν δεν υπάρχει ήδη αποθηκευμένος (π.χ. μετά από επαναφορά
    μένει ο κωδικός του backup). Επιστρέφει (EnrollmentServer, AutoApprovals)."""
    from director.auto_approvals import AutoApprovals, path_for
    from shared.enrollment import EnrollmentServer
    from shared.install_code import InstallCodeStore, store_path

    path = store_path(registry_file)
    codes = InstallCodeStore(path, iterations=10_000)   # γρηγορότερο στις δοκιμές
    if not path.exists():
        codes.regenerate(code)
    approvals = AutoApprovals(path_for(registry_file))
    server = EnrollmentServer(cert, key, trust, codes, on_approved=approvals.add, **options)
    return server, approvals
