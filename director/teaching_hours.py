"""Διδακτικές ώρες και σχολικό ωράριο, με ώρα αποκλειστικά του Manager."""
from director.messages_store import transactional
from datetime import datetime, time
import re

DEFAULT_HOURS = (("08:15", "09:00"), ("09:00", "09:40"), ("10:00", "10:45"),
                 ("10:45", "11:30"), ("11:45", "12:25"), ("12:35", "13:15"))
GROUPS = {"early": "Πρωινή Ζώνη", "morning": "Πρωινό", "meal": "Γεύμα",
          "afternoon": "Ολοήμερο", "extended": "Διευρυμένο"}
_INTERVAL = re.compile(r"(\d{2}:\d{2})\s*[-–—]\s*(\d{2}:\d{2})")

def validate(hours):
    if not 1 <= len(hours) <= 15:
        raise ValueError("Ορίστε από 1 έως 15 ώρες.")
    result = []
    for start, end in hours:
        for value in (start, end):
            if not isinstance(value, str) or not re.fullmatch(r"\d{2}:\d{2}", value):
                raise ValueError("Χρησιμοποιήστε ΩΩ:ΛΛ.")
            time.fromisoformat(value)
        if start >= end:
            raise ValueError("Η αρχή πρέπει να προηγείται του τέλους.")
        result.append((start, end))
    result.sort()
    if any(a[1] > b[0] for a, b in zip(result, result[1:])):
        raise ValueError("Οι διδακτικές ώρες επικαλύπτονται.")
    return result

class TeachingHours:
    def __init__(self, store):
        self.store = store

    def all(self):
        return [tuple(x) for x in self.store.load().get("teaching_hours", DEFAULT_HOURS)]

    @transactional
    def save(self, hours):
        content = self.store.load()
        content["teaching_hours"] = validate(hours)
        self.store.save(content)

    def remaining(self, now, content=None):
        if now.weekday() >= 5:
            return []
        return [(i + 1, datetime.combine(now.date(), time.fromisoformat(end)))
                for i, (_, end) in enumerate(self.all() if content is None else content.get("teaching_hours", DEFAULT_HOURS))
                if now < datetime.combine(now.date(), time.fromisoformat(end))]

def from_schapps(source, year):
    value = source.payload.get("teachingHoursByYear", {}).get(year, {})
    out = []
    for hour in value.get("hours", []):
        if not isinstance(hour, dict):
            continue
        kind = hour.get("type", hour.get("kind", hour.get("category", "")))
        if kind not in GROUPS:
            continue
        name = str(hour.get("name", ""))
        match = _INTERVAL.search(str(hour.get("longName") or name)) or _INTERVAL.search(name)
        pair = None
        if match:
            try:
                pair = validate([match.groups()])[0]
            except ValueError:
                pass
        out.append((kind, name, pair))
    return out
