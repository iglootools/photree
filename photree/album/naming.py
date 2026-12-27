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
from enum import StrEnum, auto
from itertools import accumulate, groupby, pairwise

from photree.common.unicode import nfc
from photree.dates import DATE_PREFIX_RE, is_day_precision, is_valid_date
from photree.foundation.name_rules import (
    NO_REPLACEMENTS,
    NameRules,
    find_spaced_dashes,
    find_unportable_characters,
    has_unportable_ending,
    is_device_name,
    normalize_text,
)

_TAGS_RE = re.compile(r"\s*\[([^\]]+)\]\s*$")

_PREFIX_PART_RE = re.compile(r"^(\d{2}) - (.+)$")

_KEBAB_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

# A bare two-digit segment: the part number in "Series - XX - Title"
_PART_SEGMENT_RE = re.compile(r"^\d{2}$")

PART_DIGITS = 2
"""The number of digits in a part number."""

# An all-digit first segment after the date: a part number, which must be
# two digits; any other length would otherwise be read as a series
_DIGITS_SEGMENT_RE = re.compile(r"^(\d+) - ")

# A dash spaced on one side only ("01- Title", "Series -Title"): a " - "
# separator missing a space, which would otherwise be read as title text and
# silently drop a part number or series. An arrow ("Here -> There") is not a
# separator, so a dash followed by ">" is left alone: normalizing rewrites it.
_LOPSIDED_SEPARATOR_RE = re.compile(r"\S+- \S*|\S* -(?!>)\S+")

# Date-like prefixes that predate the accepted forms (day ranges, enumerated
# days, old-style dash-separated ranges). Matched only to give a better error
# than "unparseable".
_LEGACY_DATE_RE = re.compile(
    r"^("
    r"\d{4}-\d{2}-\d{2}-\d{4}-\d{2}-\d{2}"  # YYYY-MM-DD-YYYY-MM-DD (old range)
    r"|\d{4}-\d{2}-\d{2}-\d{2}-\d{2}"  # YYYY-MM-DD-MM-DD
    r"|\d{4}-\d{2}-\d{2}-\d{2}"  # YYYY-MM-DD-DD
    r"|\d{4}-\d{2}-\d{2}(?:,\d{2})+"  # YYYY-MM-DD,DD,... an enumerated list of days
    r") *- *",
)

VALID_TAGS = frozenset({"private"})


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


class NamingIssueCode(StrEnum):
    """The kinds of problem an album or collection name check reports."""

    NAME_TOO_LONG = auto()
    INVALID_DATE_FORMAT = auto()
    INVALID_DATE = auto()
    UNPARSEABLE = auto()
    INVALID_TAG_FORMAT = auto()
    INVALID_TAG = auto()
    PART_REQUIRES_DAY_DATE = auto()
    MALFORMED_PART = auto()
    NON_CANONICAL_SPACING = auto()
    MALFORMED_SEPARATOR = auto()
    RESERVED_AT_SIGN = auto()
    EMPTY_TITLE = auto()
    MULTIPLE_TAG_GROUPS = auto()
    SERIES_ENDS_WITH_TAG_GROUP = auto()
    SEPARATOR_IN_FIELD = auto()
    NOT_NORMALIZED = auto()
    SPACED_DASH = auto()
    UNPORTABLE_CHARACTER = auto()
    UNPORTABLE_ENDING = auto()
    DEVICE_NAME = auto()


class NameField(StrEnum):
    """What a naming issue may point at: a free-text field, or the whole name."""

    SERIES = auto()
    TITLE = auto()
    LOCATION = auto()
    NAME = auto()
    """The whole name of a directory that no other rule normalizes."""
    MEDIA_SOURCE = "media source"
    """The name of a media source, which is in the names of its directories."""


@dataclass(frozen=True)
class NamingIssue:
    """
    One problem found in an album or collection name: its kind and its fields.

    Fields beyond ``code`` are only set for some codes:

    - ``name_bytes`` for NAME_TOO_LONG
    - ``text`` for INVALID_TAG_FORMAT and INVALID_TAG (the tag), INVALID_DATE
      and PART_REQUIRES_DAY_DATE (the date), MALFORMED_PART (the digits),
      NON_CANONICAL_SPACING (the
      canonical name) and MALFORMED_SEPARATOR (the lopsided dash with the
      words around it), MULTIPLE_TAG_GROUPS (the group before the last one),
      SERIES_ENDS_WITH_TAG_GROUP (the series), NOT_NORMALIZED (the normalized
      name), SPACED_DASH (the dash with the words around it), and
      UNPORTABLE_ENDING and DEVICE_NAME (the name)
    - ``field`` and ``text`` (that field's value) for RESERVED_AT_SIGN,
      SEPARATOR_IN_FIELD and UNPORTABLE_CHARACTER

    The message is rendered by :func:`photree.album.output.format_naming_issue`.
    """

    code: NamingIssueCode
    text: str = ""
    name_bytes: int = 0
    field: NameField | None = None


@dataclass(frozen=True)
class BatchNamingResult:
    """Cross-album naming checks (date collision detection)."""

    date_collisions: tuple[tuple[str, tuple[str, ...]], ...]

    @property
    def success(self) -> bool:
        """Return whether no two albums collide on a date."""
        return not self.date_collisions


def split_tags(name: str) -> tuple[str, tuple[str, ...]]:
    """
    Split ``"... [a, b]"`` into the name without tags and the tag list.

    Shared with collection names, whose tags follow the same grammar.
    """
    tags_match = _TAGS_RE.search(name)
    if tags_match is None:
        return name, ()
    return (
        name[: tags_match.start()],
        tuple(t.strip() for t in str(tags_match.group(1)).split(",")),
    )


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


def check_normalized(name: str, normalized: str) -> tuple[NamingIssue, ...]:
    """
    Report a *name* that differs from its *normalized* form, and spaced long dashes.

    The Unicode form of accents alone is no issue: some filesystems, such as
    HFS+ and exFAT, store the decomposed one whatever they are given, and
    photree reads both as the same name.
    """
    return (
        *(
            (NamingIssue(NamingIssueCode.NOT_NORMALIZED, normalized),)
            if nfc(name) != normalized
            else ()
        ),
        *(
            NamingIssue(NamingIssueCode.SPACED_DASH, dash)
            for dash in find_spaced_dashes(normalized)
        ),
    )


# Most Linux and macOS filesystems limit directory names to 255 bytes.
MAX_NAME_BYTES = 255


def check_name_length(name: str) -> list[NamingIssue]:
    """Report a name longer than :data:`MAX_NAME_BYTES` in UTF-8."""
    name_bytes = len(name.encode("utf-8"))
    return (
        [
            NamingIssue(NamingIssueCode.NAME_TOO_LONG, name_bytes=name_bytes),
        ]
        if name_bytes > MAX_NAME_BYTES
        else []
    )


def check_portable_name(name: str) -> tuple[NamingIssue, ...]:
    """
    Report a whole *name* that Windows cannot use as it is.

    The characters it refuses are found field by field: see
    :func:`check_name_fields`.
    """
    return (
        *(
            (NamingIssue(NamingIssueCode.UNPORTABLE_ENDING, name),)
            # A name ending with a space has no title: check_name_fields says so.
            if has_unportable_ending(name.rstrip(" "))
            else ()
        ),
        *(
            (NamingIssue(NamingIssueCode.DEVICE_NAME, name),)
            if is_device_name(name)
            else ()
        ),
    )


def check_portable_dir_name(
    name: str,
    field: NameField = NameField.NAME,
) -> tuple[NamingIssue, ...]:
    """
    Report what some filesystems refuse in *name*, taken as it is.

    For the names that no text rule normalizes, unlike those of albums and
    collections. *field* says what the name is, for the message.
    """
    return (
        *(
            (NamingIssue(NamingIssueCode.UNPORTABLE_CHARACTER, name, field=field),)
            if find_unportable_characters(name)
            else ()
        ),
        *(
            (NamingIssue(NamingIssueCode.UNPORTABLE_ENDING, name),)
            if has_unportable_ending(name)
            else ()
        ),
        *(
            (NamingIssue(NamingIssueCode.DEVICE_NAME, name),)
            if is_device_name(name)
            else ()
        ),
    )


def is_legacy_date_name(name: str) -> bool:
    """Return whether *name* starts with a date in a format no longer accepted."""
    return _LEGACY_DATE_RE.match(name) is not None


def _unparseable_issue(album_name: str) -> NamingIssue:
    """Explain why a name failed to parse, recognizing legacy date formats."""
    return (
        NamingIssue(NamingIssueCode.INVALID_DATE_FORMAT)
        if is_legacy_date_name(album_name)
        else NamingIssue(NamingIssueCode.UNPARSEABLE)
    )


def _tag_issue(tag: str) -> NamingIssue | None:
    if not _KEBAB_SLUG_RE.match(tag):
        return NamingIssue(NamingIssueCode.INVALID_TAG_FORMAT, tag)
    elif tag not in VALID_TAGS:
        return NamingIssue(NamingIssueCode.INVALID_TAG, tag)
    else:
        return None


def check_date(date: str) -> list[NamingIssue]:
    """Report a date spec that is not a real calendar date or ends before it starts."""
    return (
        [NamingIssue(NamingIssueCode.INVALID_DATE, date)]
        if not is_valid_date(date)
        else []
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


def check_separators(name: str) -> list[NamingIssue]:
    """Find a `` - `` separator missing a space, e.g. ``01- Title``."""
    without_tags, _ = split_tags(name)
    return [
        NamingIssue(NamingIssueCode.MALFORMED_SEPARATOR, m.group(0))
        for m in _LOPSIDED_SEPARATOR_RE.finditer(without_tags)
    ]


def check_name_fields(
    *,
    title: str,
    series: str | None = None,
    location: str | None = None,
) -> tuple[NamingIssue, ...]:
    """
    Check the free-text fields of a parsed album or collection name.

    The title is required, so an empty or blank one is an issue. ``@`` is
    reserved for the `` @ `` between the title and the location, so
    a field holding one means a stray ``@`` (``Title@Place``, ``@ Place``) or
    a second `` @ ``, which the parser folds into a field. No field may hold a
    character that some filesystems refuse, once normalized: ``->`` is written
    ``→``. A series ending with a ``[...]`` group is an issue too: an event named
    after the series would read that group as its tags. Shared by the
    album and collection name checks and by ``rename-from-csv``, which builds
    names from fields.
    """
    fields = {
        NameField.SERIES: series,
        NameField.TITLE: title,
        NameField.LOCATION: location,
    }
    return (
        *((NamingIssue(NamingIssueCode.EMPTY_TITLE),) if not title.strip() else ()),
        *(
            NamingIssue(NamingIssueCode.RESERVED_AT_SIGN, value, field=field)
            for field, value in fields.items()
            if value is not None and "@" in value
        ),
        *(
            NamingIssue(NamingIssueCode.UNPORTABLE_CHARACTER, text, field=field)
            for field, value in fields.items()
            for text in [normalize_text(value or "")]
            if find_unportable_characters(text)
        ),
        *(
            (NamingIssue(NamingIssueCode.SERIES_ENDS_WITH_TAG_GROUP, series),)
            if series is not None and _TAGS_RE.search(series) is not None
            else ()
        ),
    )


def check_tag_groups(name: str) -> tuple[NamingIssue, ...]:
    """
    Report a name whose tags are split over more than one ``[...]`` group.

    Only the last group is read as tags, so in ``Title [private] [private]``
    the first group silently becomes title text. A bracketed group elsewhere
    in a field (``Trip [day 2] Hike``) is ordinary text: only one ending the
    text before the tags reads as a second tag group.
    """
    without_tags, _ = split_tags(name)
    extra = _TAGS_RE.search(without_tags) if without_tags != name else None
    return (
        (NamingIssue(NamingIssueCode.MULTIPLE_TAG_GROUPS, extra.group(0).strip()),)
        if extra is not None
        else ()
    )


def check_tags(name: str) -> tuple[NamingIssue, ...]:
    """Check that a name's tags form one group of allowed kebab-case slugs."""
    _, tags = split_tags(name)
    return (
        *check_tag_groups(name),
        *(issue for tag in tags if (issue := _tag_issue(tag)) is not None),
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
