"""
Collection naming convention parsing and validation.

Target format::

    [DATE - ] Title [@ Location] [tags]

Where:
- DATE is optional: ``YYYY``, ``YYYY-MM``, ``YYYY-MM-DD``, or a range with ``--``,
  which only an era may leave without an end (``2024--``)
- Title is required free text (must not contain `` - ``)
- Location is optional, preceded by `` @ ``
- Tags are one ``[tag, ...]`` group at the end; only ``[private]`` is
  currently allowed

The date, location and tags follow the album grammar, so
:func:`check_collection_naming` reuses the album name checks.

This module performs **no** filesystem mutations.
"""

from dataclasses import dataclass, replace
from pathlib import Path

from photree.dates import PERIOD_PREFIX_RE, is_open_ended, parse_year_prefix
from photree.foundation.layout import COLLECTIONS_DIR, EVENTS_DIR
from photree.foundation.name_rules import NO_REPLACEMENTS, NameRules, normalize_text
from photree.foundation.naming import (
    NameField,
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


@dataclass(frozen=True)
class ParsedCollectionName:
    """The parts of a collection folder name: date, title, location and private tag."""

    date: str | None
    title: str
    location: str | None = None
    private: bool = False


def parse_collection_name(name: str) -> ParsedCollectionName:
    """
    Parse a collection folder name into components.

    Unlike album names, the date prefix is optional. A name without a
    recognized date prefix is treated as a dateless collection.
    """
    remaining, tags = split_tags(name)
    private = "private" in tags

    dm = PERIOD_PREFIX_RE.match(remaining)
    if dm is not None:
        collection_date: str | None = str(dm.group(1))
        body = remaining[dm.end() :].strip()
    else:
        collection_date = None
        body = remaining

    location: str | None = None
    if " @ " in body:
        title, location = body.split(" @ ", 1)
        title = title.strip()
        location = location.strip()
    else:
        title = body

    return ParsedCollectionName(
        date=collection_date,
        title=title,
        location=location,
        private=private,
    )


def reconstruct_collection_name(parsed: ParsedCollectionName) -> str:
    """Return the collection folder name for *parsed*, the inverse of parsing it."""
    title_with_location = (
        f"{parsed.title} @ {parsed.location}"
        if parsed.location is not None
        else parsed.title
    )
    parts = [
        *([parsed.date] if parsed.date is not None else []),
        title_with_location,
    ]
    name = " - ".join(parts)
    return f"{name} [private]" if parsed.private else name


def dated_name(name: str, collection_date: str) -> str:
    """Return *name* with *collection_date* in place of its date, if it has one."""
    return reconstruct_collection_name(
        replace(parse_collection_name(name), date=collection_date),
    )


def normalize_collection_name(
    name: str,
    rules: NameRules = NO_REPLACEMENTS,
) -> str:
    """
    Return *name* as the naming rules write it.

    The album rules, so an event is written as the series of its albums is: see
    :func:`~photree.album.naming.normalize_album_name`.
    """
    text = normalize_text(name)
    parsed = parse_collection_name(text)
    if reconstruct_collection_name(parsed) != text:
        return text
    return reconstruct_collection_name(
        replace(
            parsed,
            title=rules.replace_words(parsed.title),
            location=(
                rules.replace_places(parsed.location)
                if parsed.location is not None
                else None
            ),
        ),
    )


def parse_collection_year(name: str) -> str | None:
    """
    Extract the start year from a collection name, or ``None`` for dateless.

    Used for placing events in ``collections/events/YYYY/`` directories.
    """
    parsed = parse_collection_name(name)
    # A parsed date always matches the date grammar, so it starts with a year.
    return parse_year_prefix(parsed.date) if parsed.date is not None else None


def event_target_dir(gallery_dir: Path, name: str) -> Path:
    """Return where an event named *name* goes: under its start year, if dated."""
    events_dir = gallery_dir / COLLECTIONS_DIR / EVENTS_DIR
    match parse_collection_year(name):
        case None:
            return events_dir / name
        case year:
            return events_dir / year / name


def _date_issues(
    name: str,
    parsed: ParsedCollectionName,
    *,
    era: bool,
) -> list[NamingIssue]:
    """Check the date is a real one, and flag a date in a format not accepted."""
    match parsed.date:
        case str() as collection_date if is_open_ended(collection_date) and not era:
            return [NamingIssue(NamingIssueCode.INVALID_DATE_FORMAT)]
        case str() as collection_date:
            return check_date(collection_date)
        case None if is_legacy_date_name(name):
            return [NamingIssue(NamingIssueCode.INVALID_DATE_FORMAT)]
        case None:
            return []


def _title_separator_issues(parsed: ParsedCollectionName) -> list[NamingIssue]:
    """
    Report a `` - `` in the title.

    A collection name has no part or series, so a separator after the date
    can only be a mistake, such as an album-style name.
    """
    return (
        [
            NamingIssue(
                NamingIssueCode.SEPARATOR_IN_FIELD,
                parsed.title,
                field=NameField.TITLE,
            ),
        ]
        if " - " in parsed.title
        else []
    )


def _separator_issues(name: str, parsed: ParsedCollectionName) -> list[NamingIssue]:
    """Report a separator missing a space, but not the open end of an era's date."""
    match parsed.date:
        case str() as open_date if is_open_ended(open_date):
            return check_separators(name.removeprefix(f"{open_date} - "))
        case _:
            return check_separators(name)


def _spacing_issues(name: str, parsed: ParsedCollectionName) -> list[NamingIssue]:
    """Canonical spacing: the name must be what its parsed fields build."""
    canonical = reconstruct_collection_name(replace(parsed, title=parsed.title.strip()))
    return (
        [NamingIssue(NamingIssueCode.NON_CANONICAL_SPACING, canonical)]
        if name != canonical
        else []
    )


def check_collection_naming(
    folder_name: str,
    rules: NameRules = NO_REPLACEMENTS,
    *,
    era: bool = False,
) -> tuple[NamingIssue, ...]:
    """
    Check a collection folder name against the naming rules, and the gallery's *rules*.

    The rules are the album ones minus the part number and series: a real
    calendar date when there is one, a required title without `` - ``, ``@``
    only in the `` @ `` before the location, one tag group of allowed tags,
    canonical spacing, the 255-byte limit and what Windows can use. The date of
    an *era* may have no end. Inspects only the string.
    """
    name = normalize_collection_name(folder_name, rules)
    parsed = parse_collection_name(name)
    return (
        *check_normalized(folder_name, name),
        *check_name_length(name),
        *check_portable_name(name),
        *check_tags(name),
        *_date_issues(name, parsed, era=era),
        *check_name_fields(title=parsed.title, location=parsed.location),
        *_title_separator_issues(parsed),
        *_separator_issues(name, parsed),
        *_spacing_issues(name, parsed),
    )
