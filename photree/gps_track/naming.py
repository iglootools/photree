"""
GPS track naming convention parsing and validation.

Target format::

    YYYY-MM-DD[ - PART][ - Title]

The date is the day the outing started, and PART the two-digit number telling
apart the outings of one day. This module only inspects name strings.
"""

import re
from dataclasses import dataclass

from photree.album.naming import (
    PART_DIGITS,
    NamingIssue,
    NamingIssueCode,
    check_date,
    check_name_length,
)

_NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?: - (.+))?$")
_PART_RE = re.compile(r"^(\d+)(?: - (.+))?$")
_SOURCE_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def is_source_name(text: str) -> bool:
    """Whether *text* can name a recording after its source: a kebab-case slug."""
    return _SOURCE_RE.match(text) is not None


@dataclass(frozen=True)
class ParsedGpsTrackName:
    """The components of a GPS track name; *title* is empty when there is none."""

    date: str
    part: str | None
    title: str


def parse_gps_track_name(name: str) -> ParsedGpsTrackName | None:
    """Parse a GPS track name, or return ``None`` if it does not start with a day."""
    match = _NAME_RE.match(name)
    if match is None:
        return None
    body = match.group(2) or ""
    part = _PART_RE.match(body)
    return (
        ParsedGpsTrackName(match.group(1), part.group(1), part.group(2) or "")
        if part is not None
        else ParsedGpsTrackName(match.group(1), None, body)
    )


def check_gps_track_naming(name: str) -> tuple[NamingIssue, ...]:
    """Check a GPS track name against the naming convention."""
    parsed = parse_gps_track_name(name)
    if parsed is None:
        return (NamingIssue(NamingIssueCode.UNPARSEABLE),)
    canonical = " ".join(name.split())
    return (
        *check_name_length(name),
        *check_date(parsed.date),
        *(
            (NamingIssue(NamingIssueCode.MALFORMED_PART, parsed.part),)
            if parsed.part is not None and len(parsed.part) != PART_DIGITS
            else ()
        ),
        *(
            (NamingIssue(NamingIssueCode.NON_CANONICAL_SPACING, canonical),)
            if name != canonical
            else ()
        ),
    )
