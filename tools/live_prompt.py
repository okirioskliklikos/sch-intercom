"""Κοινή ερώτηση επιβεβαίωσης για τις πραγματικές δοκιμές."""


def ask_yes_no(question: str, *, allow_unknown: bool = False) -> str:
    prompt = f"{question} [y/n]" + (" (Enter = δεν ξέρω)" if allow_unknown else "") + ": "
    while True:
        answer = input(prompt).strip().lower()
        if answer in ("y", "yes", "ν", "ναι"):
            return "ναι"
        if answer in ("n", "no", "ο", "όχι", "οχι"):
            return "όχι"
        if allow_unknown and not answer:
            return "δεν ξέρω"
        print("Πληκτρολογήστε y για Ναι ή n για Όχι.")
