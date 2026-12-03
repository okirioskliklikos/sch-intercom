"""Γεγονότα υπολογιστών στις Καταγραφές (απόφαση χρήστη 3/12/2026), χωρίς Qt.

Ό,τι μπαίνει στη στήλη «Αιτήσεις» (αυτόματες εγκρίσεις, αιτήσεις αλλαγής) και οι ανακλήσεις
γράφονται και στις Καταγραφές, ανάμεσα στις ανακοινώσεις, με τη σειρά της ώρας. Το κλικ στη
γραμμή ανοίγει το Ασφάλεια → Υπολογιστές (``ref`` = η κάρτα στις «Αιτήσεις»).
"""
from __future__ import annotations

from director import announcement_log as al


class ComputerEvents:
    """``log``: `director.announcement_log.AnnouncementLog` (ή None: τίποτα)."""

    def __init__(self, log: "al.AnnouncementLog | None"):
        self.log = log

    def approved(self, record: dict) -> None:
        """Από το `AutoApprovals.add` (κωδικός εγκατάστασης, κλώνος, νέα ταυτότητα)."""
        if self.log is None:
            return
        self.log.computer(al.EVENT_APPROVED, via=record.get("via") or "code",
                          client_id=record.get("client_id"), ref=record.get("id"),
                          room=record.get("room"), name=record.get("name"),
                          hostname=record.get("hostname"), ip=record.get("ip"),
                          origin_room=record.get("origin_room"),
                          origin_name=record.get("origin_name"))

    def change(self, kind: str, request) -> None:
        """``ChangeRequests.on_event``: νέα αίτηση ή απάντηση σε αίτηση."""
        if self.log is None:
            return
        if kind == "submitted":
            self.log.computer(al.EVENT_CHANGE, client_id=request.client_id,
                              ref=request.client_id, room=request.old_room,
                              name=request.old_name, to_room=request.room,
                              to_name=request.name, state=request.state,
                              created=request.created)
        elif kind == "decided":
            self.log.change_decided(request.client_id, request.created, request.state)

    def revoked(self, entry: dict, *, new_code: bool = False) -> None:
        """``entry``: η εγγραφή του μητρώου πριν από την ανάκληση."""
        if self.log is None:
            return
        self.log.computer(al.EVENT_REVOKED, client_id=entry.get("client_id"),
                          ref=entry.get("client_id"), room=entry.get("room"),
                          name=entry.get("name"), new_code=new_code)


def approved_hook(approvals, events: ComputerEvents):
    """Για το ``on_approved`` της θύρας εγγραφής: κάρτα στις «Αιτήσεις» και γραμμή στις
    Καταγραφές με το ίδιο id."""
    def on_approved(record: dict) -> dict:
        item = approvals.add(record)
        events.approved(item)
        return item
    return on_approved
