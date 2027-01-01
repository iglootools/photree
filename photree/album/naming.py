"""
Album naming convention parsing and validation.

Target format::

    DATE - [PART - ] [Series - ] Title [@ Location] [tags]

Where:
- DATE is a date spec (``YYYY``, ``YYYY-MM``, ``YYYY-MM-DD``, or a ``--``
  range of mixed precision); its grammar lives in :mod:`photree.dates`
- PART is a zero-padded two-digit number (``01``, ``02``, …)
- ``@`` is reserved for the `` @ `` that separates the title from the location
- Tags are one ``[tag, ...]`` group at the end; only ``[private]`` is
  currently allowed
- Parenthesised content (e.g. ``(Day 2)``, ``(bis)``) is ordinary title text

This module only inspects name strings: no filesystem access. EXIF date
matching lives in :mod:`.check.exif_date`.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from itertools import accumulate, groupby, pairwise

from photree.common.unicode import nfc
from photree.dates import DATE_PREFIX_RE, is_day_precision
from photree.foundation.name_rules import (
    NO_REPLACEMENTS,
    NameRules,
    normalize_text,
)
from photree.foundation.naming import (
    PART_DIGITS,
    NamingIssue,
    NamingIssueCode,
    check_date,
    check_name_fields,
    check_name_length,
    check_normalized,
    check_portable_name,
    check_separators,
    check_tags,
    is_legacy_date_name,
    split_tags,
)

_PREFIX_PART_RE = re.compile(r"^(\d{2}) - (.+)$")

# A bare two-digit segment: the part number in "Series - XX - Title"
_PART_SEGMENT_RE = re.compile(r"^\d{2}$")

# An all-digit first segment after the date: a part number, which must be
# two digits; any other length would otherwise be read as a series
_DIGITS_SEGMENT_RE = re.compile(r"^(\d+) - ")


@dataclass(frozen=True)
class ParsedAlbumName:
    """
    The components of an album name.

    *date* is the raw date spec, *part* the two-digit part number, and
    *location* the text after `` @ `` in the title; *private* is set by the
    ``[private]`` tag.
    """

    date: str
    part: str | None
    private: bool
    series: str | None
    title: str
    location: str | None


@dataclass(frozen=True)
class BatchNamingResult:
    """Cross-album naming checks (date collision detection)."""

    date_collisions: tuple[tuple[str, tuple[str, ...]], ...]

    @property
    def success(self) -> bool:
        """Return whether no two albums collide on a date."""
        return not self.date_collisions


def _split_part_prefix(remainder: str) -> tuple[str | None, str]:
    """Split ``"XX - body"`` into ``(part, body)``; ``(None, remainder)`` otherwise."""
    m = _PREFIX_PART_RE.match(remainder)
    return (str(m.group(1)), str(m.group(2))) if m is not None else (None, remainder)


def _split_series(body: str, part: str | None) -> tuple[str | None, str | None, str]:
    """
    Split the body into ``(series, part, raw_title)``.

    With two or more `` - `` segments the first is the series; a following
    bare two-digit segment is a ``Series - XX - Title`` part number (only when
    no prefix part was found and a title follows it).
    """
    segments = [seg.strip() for seg in body.split(" - ") if seg.strip()]
    match segments:
        case []:
            return None, part, ""
        case [title]:
            return None, part, title
        case [series, maybe_part, *rest] if (
            part is None and rest and _PART_SEGMENT_RE.match(maybe_part)
        ):
            return series, maybe_part, " ".join(rest)
        case _:
            return segments[0], part, " ".join(segments[1:])


def _split_location(raw_title: str) -> tuple[str, str | None]:
    """Split ``"Title @ Location"`` into ``(title, location)``."""
    if " @ " not in raw_title:
        return raw_title, None
    title, location = raw_title.split(" @ ", 1)
    return title.strip(), location.strip()


def parse_album_name(name: str) -> ParsedAlbumName | None:
    """Parse an album name, or return ``None`` if it lacks a valid date prefix."""
    without_tags, tags = split_tags(name)
    dm = DATE_PREFIX_RE.match(without_tags)
    if dm is None:
        return None
    prefix_part, body = _split_part_prefix(without_tags[dm.end() :])
    series, part, raw_title = _split_series(body, prefix_part)
    title, location = _split_location(raw_title)
    return ParsedAlbumName(
        date=dm.group(1),
        part=part,
        private="private" in tags,
        series=series,
        title=title,
        location=location,
    )


def reconstruct_name(parsed: ParsedAlbumName) -> str:
    """Build the canonical album name from parsed components."""
    title_with_location = (
        f"{parsed.title} @ {parsed.location}"
        if parsed.location is not None
        else parsed.title
    )
    parts = [
        parsed.date,
        *([f"{int(parsed.part):02d}"] if parsed.part is not None else []),
        *([parsed.series] if parsed.series is not None else []),
        title_with_location,
    ]
    name = " - ".join(parts)
    return f"{name} [private]" if parsed.private else name


def normalize_album_name(name: str, rules: NameRules = NO_REPLACEMENTS) -> str:
    """
    Return *name* as the naming rules write it.

    The text rules apply to the whole name, and the replacements of *rules* to
    its series, title and location. A name whose fields do not build it back is
    not one photree reads right, so the replacements leave it alone.
    """
    text = normalize_text(name)
    parsed = parse_album_name(text)
    if parsed is None or reconstruct_name(parsed) != text:
        return text
    return reconstruct_name(
        replace(
            parsed,
            series=(
                rules.replace_words(parsed.series)
                if parsed.series is not None
                else None
            ),
            title=rules.replace_words(parsed.title),
            location=(
                rules.replace_places(parsed.location)
                if parsed.location is not None
                else None
            ),
        ),
    )


def _unparseable_issue(album_name: str) -> NamingIssue:
    """Explain why a name failed to parse, recognizing legacy date formats."""
    return (
        NamingIssue(NamingIssueCode.INVALID_DATE_FORMAT)
        if is_legacy_date_name(album_name)
        else NamingIssue(NamingIssueCode.UNPARSEABLE)
    )


def _date_issues(parsed: ParsedAlbumName) -> list[NamingIssue]:
    """Calendar validity of the date, and part numbers on non-day dates."""
    return [
        *check_date(parsed.date),
        *(
            [
                NamingIssue(NamingIssueCode.PART_REQUIRES_DAY_DATE, parsed.date),
            ]
            if parsed.part is not None and not is_day_precision(parsed.date)
            else []
        ),
    ]


def _spacing_issues(album_name: str, parsed: ParsedAlbumName) -> list[NamingIssue]:
    """Canonical spacing: parse → reconstruct must be the identity."""
    canonical = reconstruct_name(parsed)
    return (
        [
            NamingIssue(NamingIssueCode.NON_CANONICAL_SPACING, canonical),
        ]
        if album_name != canonical
        else []
    )


def _part_issues(album_name: str) -> list[NamingIssue]:
    """Find a part number that is not two digits, e.g. ``1`` or ``001``."""
    without_tags, _ = split_tags(album_name)
    dm = DATE_PREFIX_RE.match(without_tags)
    m = _DIGITS_SEGMENT_RE.match(without_tags[dm.end() :]) if dm is not None else None
    return (
        [NamingIssue(NamingIssueCode.MALFORMED_PART, m.group(1))]
        if m is not None and len(m.group(1)) != PART_DIGITS
        else []
    )


def check_album_naming(
    name: str,
    rules: NameRules = NO_REPLACEMENTS,
) -> tuple[NamingIssue, ...]:
    """
    Check an album name against the naming rules, and the gallery's own *rules*.

    Inspects only the name string — no filesystem access needed.
    Suitable as a pre-import check. The issues after the first are those of the
    normalized name: what is left to fix once it is normalized.
    """
    album_name = normalize_album_name(name, rules)
    normalization = check_normalized(name, album_name)
    parsed = parse_album_name(album_name)
    if parsed is None:
        return (
            *normalization,
            *check_name_length(album_name),
            _unparseable_issue(album_name),
        )
    return (
        *normalization,
        *check_name_length(album_name),
        *check_portable_name(album_name),
        *check_tags(album_name),
        *_date_issues(parsed),
        *_part_issues(album_name),
        *check_name_fields(
            title=parsed.title,
            series=parsed.series,
            location=parsed.location,
        ),
        *check_separators(album_name),
        *_spacing_issues(album_name, parsed),
    )


def _album_date(album: tuple[str, ParsedAlbumName]) -> str:
    return album[1].date


def check_batch_date_collisions(
    albums: list[tuple[str, ParsedAlbumName]],
) -> BatchNamingResult:
    """
    Find albums on the same single-day date that their part numbers do not tell apart.

    Flags groups where either some album lacks a part, or two albums share the
    same part value.

    *albums* is a list of ``(album_name, parsed)`` tuples.
    """
    # Date ranges are excluded: parts are not valid for ranges, so
    # collisions cannot be resolved by adding a part number.
    day_albums = sorted(
        (
            (name, parsed)
            for name, parsed in albums
            if not parsed.private and is_day_precision(parsed.date)
        ),
        key=_album_date,
    )
    by_date = [
        (album_date, tuple(group))
        for album_date, group in groupby(day_albums, key=_album_date)
    ]

    collisions = tuple(
        (album_date, tuple(name for name, _ in group))
        for album_date, group in by_date
        if len(group) > 1
        and (
            any(parsed.part is None for _, parsed in group)
            or len({parsed.part for _, parsed in group}) != len(group)
        )
    )

    return BatchNamingResult(date_collisions=collisions)


def interrupts_series(date: str) -> bool:
    """
    Whether an album of *date* ends the series of the albums before it.

    One that covers several days does not: it is named after the first of them,
    and the series goes on during the others.
    """
    return is_day_precision(date)


def find_lone_series(
    albums: Sequence[tuple[str, ParsedAlbumName]],
) -> tuple[str, ...]:
    """
    Return the names of the albums whose series groups no other of *albums*.

    Another album counts when no album of something else comes between the two, in
    the order of the names, which is what puts both in one event on import.

    *albums* is a list of ``(album_name, parsed)`` tuples.
    """
    by_name = sorted(albums, key=lambda album: nfc(album[0]))
    # Those of a series are counted too: two in a row are then one apart.
    counts = accumulate(interrupts_series(parsed.date) for _, parsed in by_name)
    in_series = sorted(
        (
            (normalize_text(parsed.series), i, count, parsed.date, name)
            for i, ((name, parsed), count) in enumerate(
                zip(by_name, counts, strict=True),
            )
            if parsed.series is not None
        ),
    )
    grouped = {
        album[1]
        for one, other in pairwise(in_series)
        if one[0] == other[0] and other[2] - interrupts_series(other[3]) == one[2]
        for album in (one, other)
    }
    return tuple(sorted(name for _, i, _, _, name in in_series if i not in grouped))
