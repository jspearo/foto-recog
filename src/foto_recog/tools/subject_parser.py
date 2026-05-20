"""Parse trail-cam e-mail subjects of the form 'May 11 2026 12:48:13, F3 S378'."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

_SUBJECT_RE = re.compile(
    r"""
    (?P<month>Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)
    \s+
    (?P<day>\d{1,2})
    \s+
    (?P<year>\d{4})
    \s+
    (?P<time>\d{2}:\d{2}:\d{2})
    \s*,\s*
    (?P<camera>[A-Z]\d+\s+[A-Z]\d+)
    """,
    re.IGNORECASE | re.VERBOSE,
)

_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


@dataclass(frozen=True)
class ParsedSubject:
    captured_at: datetime  # naive local time
    camera_id: str  # raw form, e.g. "F3 S378"

    @property
    def date_bucket(self) -> str:
        return self.captured_at.strftime("%Y%m%d")

    @property
    def time_prefix(self) -> str:
        return self.captured_at.strftime("%H%M%S")

    @property
    def camera_slug(self) -> str:
        return self.camera_id.lower().replace(" ", "-")


def parse_subject(subject: str) -> ParsedSubject | None:
    """Strict regex parse. Returns None on miss — caller decides fallback."""
    if not subject:
        return None
    m = _SUBJECT_RE.search(subject)
    if not m:
        return None
    try:
        captured = datetime(
            year=int(m.group("year")),
            month=_MONTHS[m.group("month").lower()],
            day=int(m.group("day")),
            hour=int(m.group("time")[0:2]),
            minute=int(m.group("time")[3:5]),
            second=int(m.group("time")[6:8]),
        )
    except (KeyError, ValueError):
        return None
    return ParsedSubject(captured_at=captured, camera_id=m.group("camera").upper())


def fallback_from_date(date_header: datetime, camera_id: str = "unknown") -> ParsedSubject:
    """Used when the subject regex misses — derive bucketing from the e-mail Date header."""
    return ParsedSubject(
        captured_at=date_header.replace(tzinfo=None),
        camera_id=camera_id,
    )
