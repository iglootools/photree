"""
What the names of albums, collections and GPS tracks share: issues, and checks.

The grammar of each kind of name is in the ``naming`` module of its domain. This
module only inspects name strings: no filesystem access.
"""

import re
from dataclasses import dataclass
from enum import StrEnum, auto

from photree.common.unicode import nfc
from photree.dates import is_valid_date
from photree.foundation.name_rules import (
    find_spaced_dashes,
    find_unportable_characters,
    has_unportable_ending,
    is_device_name,
    normalize_text,
)

_TAGS_RE = re.compile(r"\s*\[([^\]]+)\]\s*$")

_KEBAB_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

PART_DIGITS = 2
"""The number of digits in a part number."""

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

    The message is rendered by :func:`photree.foundation.output.format_naming_issue`.
    """

    code: NamingIssueCode
    text: str = ""
    name_bytes: int = 0
    field: NameField | None = None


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
