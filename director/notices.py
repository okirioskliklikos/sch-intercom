"""4.3C2: κείμενα των κόκκινων ειδοποιήσεων «γεμάτος» και «ίδια ταυτότητα» (χωρίς Qt).

Οι ειδοποιήσεις εμφανίζονται κάτω από τον τίτλο, σε όλες τις σελίδες, όπως του ρόλου
Manager (mockup 4.3C2, απόφαση χρήστη 24/11/2026). Τα δεδομένα έρχονται από τον
`director.broadcast.AudioBroadcaster` (`full_waiting`, `duplicate_identities`).
"""
from __future__ import annotations

from collections.abc import Callable
from html import escape
from shared.room_names import room_title

#: Πόσοι υπολογιστές σε αναμονή ονομάζονται· οι υπόλοιποι γίνονται «και N ακόμη».
FULL_NAMES_SHOWN = 3
TEXT_DUPLICATE_STATE = "Σε 2 υπολογιστές"
TEXT_SHOW = "Προβολή"
DUPLICATE_HINT = "Στον έναν από τους δύο:"
#: 5C3 (mockup 5C): η ενέργεια είναι στο ⋮ του υπολογιστή, όχι πια εντολή στον Client.
DUPLICATE_COMMAND = "«Νέα ταυτότητα στο <IP>»"
DUPLICATE_HINT_END = "από το ⋮ του υπολογιστή και νέα έγκριση"


def address_label(ip: str, host: str = "", *, html: bool = False) -> str:
    """«192.168.1.40 · LAB-PC05» (όνομα Windows σε bold στο HTML)· σκέτη IP χωρίς όνομα."""
    if not html:
        return f"{ip} · {host}" if host else ip
    return f"{escape(ip)} · <b>{escape(host)}</b>" if host else escape(ip)


def _label(room: str, name: str | None) -> str:
    return room_title(room, name)


def full_html(waiting: list[tuple[str, str, str]], limit: int) -> str | None:
    """«Συμπληρώθηκε το όριο των 70 υπολογιστών. Δεν συνδέονται: Γ3 · Board1, …» ή None."""
    if not waiting:
        return None
    from director.room_order import position_key
    position = position_key(room for _client_id, room, _name in waiting)
    labels = [_label(room, name) for _client_id, room, name in
              sorted(waiting, key=lambda item: (position(item[1]), str(item[2]).casefold()))]
    shown = ", ".join(f"<b>{escape(label)}</b>" for label in labels[:FULL_NAMES_SHOWN])
    rest = len(labels) - FULL_NAMES_SHOWN
    if rest > 0:
        shown += f" και {rest} ακόμη"
    return (f"Συμπληρώθηκε το όριο των <b>{limit}</b> υπολογιστών. "
            f"Δεν συνδέονται: {shown}.")


def duplicate_html(duplicates: list[tuple[str, str, tuple[str, ...]]],
                   names: dict[str, str] | None = None, *, hint_size: str = "small",
                   hosts: Callable[[str, str], str] | None = None) -> str | None:
    """Ίδια ταυτότητα σε 2 υπολογιστές (αίθουσα · όνομα, IP) και τι κάνει ο χρήστης, ή None.

    ``names``: όνομα υπολογιστή ανά UUID (από το μητρώο ή τη σύνδεση). ``hint_size``:
    μέγεθος της δεύτερης γραμμής (CSS, π.χ. "10.8pt"). ``hosts(client_id, ip)``: όνομα
    Windows κάθε σύνδεσης (mockup aithouses/v2: «IP · **όνομα**»).
    """
    if not duplicates:
        return None
    names = names or {}
    def shown(client_id: str, addresses: tuple[str, ...]) -> str:
        return ", ".join(address_label(ip, hosts(client_id, ip) if hosts else "", html=True)
                         for ip in addresses)

    items = "· ".join(
        f"<b>{escape(_label(room, names.get(client_id)))}</b> ({shown(client_id, addresses)})"
        for client_id, room, addresses in duplicates)
    return (f"Ίδια ταυτότητα σε 2 υπολογιστές: {items}"
            f"<br><span style='font-size:{hint_size}'>{DUPLICATE_HINT} "
            f"{escape(DUPLICATE_COMMAND)} "
            f"{DUPLICATE_HINT_END}</span>")


def duplicate_tooltip(addresses: tuple[str, ...], hosts: dict[str, str] | None = None) -> str:
    """Tooltip της γραμμής υπολογιστή: «Ίδια ταυτότητα από <b>IP</b> · <b>όνομα</b> και …»."""
    hosts = hosts or {}
    shown = [f"<b>{escape(address)}</b>" + (f" · <b>{escape(hosts[address])}</b>"
                                             if hosts.get(address) else "")
             for address in addresses]
    joined = ", ".join(shown[:-1]) + " και " + shown[-1] if len(shown) > 1 else "".join(shown)
    return f"Ίδια ταυτότητα από {joined}"
