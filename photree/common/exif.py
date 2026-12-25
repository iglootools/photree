"""
Generic EXIF metadata extraction and writing via exiftool.

This module provides exiftool process management and timestamp
extraction/writing helpers that are not specific to any album
layout or naming convention.
"""

import json
import shutil
import subprocess
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol, cast

# PyExifTool ships neither stubs nor a py.typed marker. This module is the only one
# that imports it: the others take an ExifTagReader.
from exiftool import ExifToolHelper

from photree.common.filechanges import rewriting
from photree.common.sysdeps import SystemDependency, WhichFn, is_available, require

_EXIF_DATE_FORMAT = "%Y:%m:%d %H:%M:%S"
_EXIF_DATE_TZ_FORMAT = "%Y:%m:%d %H:%M:%S%z"
_WALL_CLOCK_LENGTH = len("YYYY:MM:DD HH:MM:SS")


# exiftool signs these by hemisphere, which the plain EXIF tags leave to a second tag,
# and fills them for photos and QuickTime videos alike.
_LATITUDE_TAG = "Composite:GPSLatitude"
_LONGITUDE_TAG = "Composite:GPSLongitude"
POSITION_TAGS = [_LATITUDE_TAG, _LONGITUDE_TAG]
"""The tags :func:`extract_position` reads."""
_MAX_LATITUDE = 90
_MAX_LONGITUDE = 180


class ExifTagReader(Protocol):
    """Reads EXIF tags from files: a running ``ExifToolHelper``, or a test fake."""

    def get_tags(self, files: list[str], tags: list[str]) -> list[dict[str, object]]:
        """Return one ``{tag: value}`` mapping per file, in the order of *files*."""
        ...


def try_start_exiftool(*, which: WhichFn = shutil.which) -> ExifToolHelper | None:
    """
    Start a persistent exiftool process if the binary is installed.

    Returns ``None`` only when ``exiftool`` is not on PATH (EXIF checks are
    optional and degrade to "skipped"). A binary that is installed but fails
    to start raises: treating it as absent would silently skip every EXIF
    check on a machine that believes it has them. The caller must close the
    returned helper; prefer :func:`exiftool_session`.
    """
    if not is_available(SystemDependency.EXIFTOOL, which=which):
        return None
    et = ExifToolHelper()
    et.__enter__()
    return et


@contextmanager
def exiftool_session(
    *,
    enabled: bool = True,
    which: WhichFn = shutil.which,
) -> Generator[ExifToolHelper | None]:
    """
    Yield a running exiftool helper (or ``None``), closing it on exit.

    ``None`` when *enabled* is false or exiftool is not installed. Use this
    instead of pairing :func:`try_start_exiftool` with a manual
    ``__exit__`` in a ``finally``: an early ``typer.Exit`` between the two
    leaks the process.
    """
    et = try_start_exiftool(which=which) if enabled else None
    try:
        yield et
    finally:
        if et is not None:
            # PyExifTool leaves __exit__'s parameters unannotated.
            et.__exit__(None, None, None)


def parse_timestamp(value: str) -> datetime | None:
    """
    Parse an exiftool timestamp, with or without timezone.

    Always returns a **naive wall-clock** datetime: an offset, when present,
    is parsed and then dropped, keeping the local time as recorded by the
    camera. Album dates are wall-clock dates, so the local time is what the
    date checks need; and mixing aware values (``CreationDate``) with naive
    ones (``DateTimeOriginal``) would make ``min()``/comparisons raise.
    """
    for fmt in (_EXIF_DATE_TZ_FORMAT, _EXIF_DATE_FORMAT):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=None)
        except ValueError:
            pass
    return None


def extract_timestamp(
    metadata: Mapping[str, object],
    tags: list[str],
) -> datetime | None:
    """
    Extract the best timestamp from a single file's metadata dict.

    Tries *tags* in priority order.  Tag keys are group-prefixed
    (e.g. ``EXIF:DateTimeOriginal``) due to ExifToolHelper's
    default ``-G`` flag.
    """
    for tag in tags:
        for key, value in metadata.items():
            if key.endswith(f":{tag}") and isinstance(value, str) and value.strip():
                ts = parse_timestamp(value.strip())
                if ts is not None:
                    return ts
    return None


@dataclass(frozen=True)
class GpsPosition:
    """A position in decimal degrees, negative south of the equator and west."""

    latitude: float
    longitude: float


def extract_position(metadata: Mapping[str, object]) -> GpsPosition | None:
    """
    Extract the GPS position from a single file's metadata dict.

    Returns ``None`` when there is none, when it is out of range, or when it is
    exactly 0, 0, which a camera writes when it had no fix.
    """
    latitude = metadata.get(_LATITUDE_TAG)
    longitude = metadata.get(_LONGITUDE_TAG)
    return (
        GpsPosition(latitude=float(latitude), longitude=float(longitude))
        if isinstance(latitude, int | float)
        and isinstance(longitude, int | float)
        and abs(latitude) <= _MAX_LATITUDE
        and abs(longitude) <= _MAX_LONGITUDE
        and (latitude, longitude) != (0, 0)
        else None
    )


def get_metadata(
    files: list[Path],
    tags: list[str],
    *,
    exiftool: ExifTagReader | None = None,
    which: WhichFn = shutil.which,
) -> list[dict[str, object]]:
    """
    Fetch *tags* for *files* via exiftool.

    Raises :class:`~photree.common.sysdeps.MissingSystemDependencyError` when no
    helper is supplied and *which* does not find the binary — ``ExifToolHelper()`` would
    otherwise surface a bare ``FileNotFoundError`` that reads like a missing
    media file rather than a missing tool.

    Hands exiftool absolute paths: ``ExifToolHelper`` puts the files after the
    options with no end-of-options marker, so a relative path starting with a
    dash would be read as an option. An absolute path never starts with one.
    """
    if not files:
        return []
    str_files = [str(f.absolute()) for f in files]
    if exiftool is not None:
        return exiftool.get_tags(str_files, tags)
    else:
        require((SystemDependency.EXIFTOOL,), which=which)
        with ExifToolHelper() as et:
            return get_metadata(files, tags, exiftool=et)


def read_exif_timestamps(
    files: list[Path],
    tags: list[str],
    *,
    exiftool: ExifTagReader | None = None,
) -> list[datetime]:
    """Read timestamps from files, returning only successfully parsed ones."""
    return [
        ts
        for metadata in get_metadata(files, tags, exiftool=exiftool)
        if (ts := extract_timestamp(metadata, tags)) is not None
    ]


def read_exif_timestamps_by_file(
    files: list[Path],
    tags: list[str],
    *,
    exiftool: ExifTagReader | None = None,
) -> list[tuple[Path, datetime]]:
    """
    Read timestamps from files, returning ``(file, timestamp)`` pairs.

    Files whose timestamp cannot be read are silently skipped.
    """
    metadata_list = get_metadata(files, tags, exiftool=exiftool)
    return [
        (files[i], ts)
        for i, metadata in enumerate(metadata_list)
        if (ts := extract_timestamp(metadata, tags)) is not None
    ]


class ExifToolError(OSError):
    """
    An ``exiftool`` invocation exited non-zero.

    Carries the files it was run on, the exit code, and exiftool's stderr so
    the CLI layer can report *which* files failed and why. A plain class (not
    a frozen dataclass) because Python assigns ``__traceback__`` on raise.
    """

    def __init__(self, paths: Sequence[Path], returncode: int, stderr: str) -> None:
        """Build the error from the files, exiftool's exit code and its stderr."""
        super().__init__(f"exiftool exited with status {returncode}")
        self.paths = tuple(paths)
        self.returncode = returncode
        self.stderr = stderr


@dataclass(frozen=True)
class ExifDateChange:
    """
    One file's EXIF timestamp before and after a date change, and what is written.

    *original* and *new_value* are the timestamp shown to the user;
    *original* is ``None`` for a file with no timestamp yet. *tag_values*
    are the ``(tag, value)`` pairs written to the file, each an absolute
    value, so writing the change twice gives the same file. A tag may be
    group-qualified (``ExifIFD:DateTimeOriginal``) to write that one
    instance only.
    """

    path: Path
    original: str | None
    new_value: str
    tag_values: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class ExiftoolInvocation:
    """An exiftool command line, and the argfile it reads from stdin."""

    argv: tuple[str, ...]
    stdin: str


def build_exiftool_invocation(
    args: Sequence[str],
    paths: Sequence[Path],
) -> ExiftoolInvocation:
    """
    Return the invocation running exiftool with *args* on *paths*.

    The paths go in an argfile on stdin, not on the command line: the
    absolute paths of a large album exceed the OS argument limit, and
    ``subprocess.run`` would fail with "Argument list too long". Each line is
    an absolute path (:func:`_argfile_path`), so a file named like
    ``-AllDates=x.jpg`` is never read as an option or a tag assignment.
    """
    return ExiftoolInvocation(
        argv=("exiftool", *args, "-@", "-"),
        stdin="".join(f"{_argfile_path(p)}\n" for p in paths),
    )


def _run_exiftool(args: Sequence[str], paths: Sequence[Path]) -> str:
    """
    Run ``exiftool *args*`` on *paths* and return its stdout.

    The command is :func:`build_exiftool_invocation`'s. Raises
    :class:`ExifToolError` on a non-zero exit: exiftool reports per-file
    failures (unwritable file, unsupported format) through its exit status
    and stderr, and ignoring them would report unchanged files as updated.
    """
    invocation = build_exiftool_invocation(args, paths)
    result = subprocess.run(
        invocation.argv,
        input=invocation.stdin,
        check=False,  # returncode is inspected below
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise ExifToolError(paths, result.returncode, result.stderr.strip())
    return result.stdout


# Writes each file in place, keeping its inode: ``-overwrite_original`` renames
# a new file over the old one, which silently detaches every hardlinked copy
# (the browsable dirs link the archive) and leaves it with the old dates.
_OVERWRITE_IN_PLACE = "-overwrite_original_in_place"


# The date tags fix-exif writes: those exiftool's AllDates shortcut stands for,
# and QuickTime's CreationDate, which carries the capture date of edited videos.
_DATE_TAGS = ("DateTimeOriginal", "CreateDate", "ModifyDate", "CreationDate")


def _all_dates_values(value: str) -> tuple[tuple[str, str], ...]:
    """Return the ``(tag, value)`` pairs setting every date tag to *value*."""
    return (("AllDates", value), ("CreationDate", value))


def _all_dates_change(
    path: Path,
    original: str | None,
    new_value: str,
) -> ExifDateChange:
    """Return the change setting every date tag of *path* to *new_value*."""
    return ExifDateChange(
        path=path,
        original=original,
        new_value=new_value,
        tag_values=_all_dates_values(new_value),
    )


def _all_dates_args(value: str) -> list[str]:
    """Return the exiftool arguments setting every date tag to *value*."""
    return [f"-{tag}={v}" for tag, v in _all_dates_values(value)]


def _argfile_path(path: Path) -> str:
    """
    Return *path* as an exiftool argfile line that reads back verbatim.

    Absolute, so it never reads as an option: ``--`` cannot be used in an
    argfile, where it would swallow the ``-execute`` separators too.
    ``#[CSTR]`` makes exiftool unescape the line as a C string, so a newline,
    a tab or edge whitespace in a file name survives instead of being split
    or stripped.
    """
    escaped = (
        str(path.absolute())
        .replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f"#[CSTR]{escaped}"


def write_exif_date_changes(changes: Sequence[ExifDateChange]) -> None:
    """
    Write each change's own tag values, all in one exiftool run.

    Starting exiftool costs 0.1-0.3 s, too much to pay per file. The run
    reads an argfile from stdin holding one ``-execute`` block per file;
    each block echoes its own exit status, so a failure is pinned on its file
    while the other files are still written.

    Raises :class:`ExifToolError` naming the files that failed.
    """
    if not changes:
        return
    rewriting([c.path for c in changes])
    blocks = [
        [
            *(f"-{tag}={value}" for tag, value in c.tag_values),
            "-echo3",
            "${status}",
            _argfile_path(c.path),
        ]
        for c in changes
    ]
    argfile = [
        *blocks[0],
        *(line for block in blocks[1:] for line in ("-execute", *block)),
    ]
    result = subprocess.run(
        ["exiftool", "-@", "-", "-common_args", "-q", _OVERWRITE_IN_PLACE],
        input="".join(f"{line}\n" for line in argfile),
        check=False,  # the per-file statuses and returncode are inspected below
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    failed = classify_failed_writes(
        [c.path for c in changes],
        result.stdout.split(),
        result.returncode,
    )
    if failed:
        raise ExifToolError(failed, result.returncode, result.stderr.strip())


def classify_failed_writes(
    paths: Sequence[Path],
    statuses: Sequence[str],
    returncode: int,
) -> tuple[Path, ...]:
    """
    Return the *paths* whose write failed, from the exit statuses echoed per file.

    *statuses* are the words of the run's stdout, one per path in order. When
    they cannot be matched to the paths (exiftool died mid-run, or is too old
    to expand ``${status}``), a non-zero *returncode* blames every path:
    which of them were written is unknown.
    """
    attributable = len(statuses) == len(paths) and all(s.isdigit() for s in statuses)
    match (attributable, returncode):
        case (True, _):
            return tuple(p for p, s in zip(paths, statuses, strict=True) if s != "0")
        case (False, 0):
            return ()
        case _:
            return tuple(paths)


def _first_timestamp(entry: dict[str, object], tags: Sequence[str]) -> str | None:
    """Return the first non-blank string value among *tags* in *entry*."""
    return next(
        (
            value
            for t in tags
            if isinstance(value := entry.get(t), str) and value.strip()
        ),
        None,
    )


def read_first_timestamps(
    files: list[Path],
    tags: Sequence[str],
) -> tuple[tuple[Path, str | None], ...]:
    """
    Return each file with its first timestamp among *tags*, as exiftool prints it.

    ``None`` for a file with none of *tags*. Each file is returned as given,
    though exiftool was handed its absolute path. Raises
    :class:`ExifToolError` when exiftool fails to read a file.
    """
    return tuple(
        (path, _first_timestamp(entry, tags))
        for path, entry in _read_tags(files, [f"-{t}" for t in tags])
    )


def _read_tags(
    files: list[Path],
    args: Sequence[str],
) -> tuple[tuple[Path, dict[str, object]], ...]:
    """
    Return each file, as given, with the tags ``exiftool -json *args*`` reads from it.

    Raises :class:`ExifToolError` when exiftool fails to read a file.
    """
    entries = cast(
        "list[dict[str, object]]",
        json.loads(_run_exiftool(["-json", *args], files)),
    )
    given = {str(f.absolute()): f for f in files}
    return tuple(
        (given.get(source := str(entry.get("SourceFile", "")), Path(source)), entry)
        for entry in entries
    )


def _with_date(original: str, exif_date: str) -> str:
    """Return *original* with its date replaced by *exif_date*, keeping the time."""
    _, sep, time = original.partition(" ")
    return f"{exif_date} {time if sep else '00:00:00'}"


def plan_exif_date(
    files: list[Path],
    date: str,
    tags: Sequence[str],
) -> tuple[ExifDateChange, ...]:
    """
    Plan setting the date portion of each file's timestamp, keeping its time.

    *date* is ``YYYY-MM-DD``. Reads the files and writes nothing; files with
    none of *tags* are left out, since there is no time to keep.
    """
    exif_date = date.replace("-", ":")  # "2024:07:20"
    return tuple(
        _all_dates_change(path, original, _with_date(original, exif_date))
        for path, original in read_first_timestamps(files, tags)
        if original is not None
    )


def _exif_timestamp(timestamp: str) -> str:
    """Return an ISO *timestamp* in exiftool's form: ``2024:07:20 13:55:20``."""
    return timestamp.replace("T", " ").replace("-", ":", 2)


def plan_exif_date_time(
    files: list[Path],
    timestamp: str,
    tags: Sequence[str],
) -> tuple[ExifDateChange, ...]:
    """Plan :func:`set_exif_date_time` on every file: reads them, writes nothing."""
    new_value = _exif_timestamp(timestamp)
    return tuple(
        _all_dates_change(path, original, new_value)
        for path, original in read_first_timestamps(files, tags)
    )


def plan_exif_shift(
    files: list[Path],
    delta: timedelta,
    tags: Sequence[str],
) -> tuple[ExifDateChange, ...]:
    """
    Plan shifting each file's date tags by *delta*: reads them, writes nothing.

    Each instance of a date tag (``ExifIFD:DateTimeOriginal``,
    ``XMP-exif:DateTimeOriginal``, ``Keys:CreationDate``, ...) gets its own
    value shifted, as an absolute value rather than exiftool's relative
    ``+=``: :func:`write_exif_date_changes` then reports which files it
    wrote, and writing the plan again gives the same dates. Planning again
    reads the dates as they are now, so it shifts an already written file a
    second time. Files with no readable date tag are left out, since a shift
    has nothing to move there. The value shown is the first of *tags*.
    """
    return tuple(
        change
        for path, entry in _read_tags(
            files,
            ["-a", "-G1", *(f"-{t}" for t in _DATE_TAGS)],
        )
        if (change := _shift_change(path, entry, delta, tags)) is not None
    )


def _shift_change(
    path: Path,
    entry: Mapping[str, object],
    delta: timedelta,
    tags: Sequence[str],
) -> ExifDateChange | None:
    """Return the change shifting every date tag in *entry* by *delta*, if any."""
    shifted = {
        key: (value, new_value)
        for key, value in entry.items()
        if key.rpartition(":")[2] in _DATE_TAGS
        and isinstance(value, str)
        and (new_value := shift_exif_timestamp(value.strip(), delta)) is not None
    }
    priority = [*tags, *_DATE_TAGS]
    shown = min(
        shifted,
        key=lambda key: priority.index(key.rpartition(":")[2]),
        default=None,
    )
    return (
        ExifDateChange(
            path=path,
            original=shifted[shown][0],
            new_value=shifted[shown][1],
            tag_values=tuple((key, new) for key, (_, new) in shifted.items()),
        )
        if shown is not None
        else None
    )


def shift_exif_timestamp(value: str, delta: timedelta) -> str | None:
    """
    Return the exiftool timestamp *value* moved by *delta*, or ``None`` if unparseable.

    Only the date and time move: what follows the seconds, a timezone offset
    (``-06:00``) or subseconds, is kept as it is, as exiftool's own shift
    keeps it.
    """
    wall_clock, rest = value[:_WALL_CLOCK_LENGTH], value[_WALL_CLOCK_LENGTH:]
    try:
        parsed = datetime.strptime(wall_clock, _EXIF_DATE_FORMAT)
    except ValueError:
        return None
    return f"{(parsed + delta).strftime(_EXIF_DATE_FORMAT)}{rest}"


def write_exif_date(
    files: list[Path],
    date: str,
    tags: list[str],
) -> tuple[ExifDateChange, ...]:
    """
    Set the date portion of EXIF timestamps, preserving the original time.

    Plans with :func:`plan_exif_date`, then writes with
    :func:`write_exif_date_changes`, whose errors it raises.
    """
    changes = plan_exif_date(files, date, tags)
    write_exif_date_changes(changes)
    return changes


def set_exif_date_time(files: list[Path], timestamp: str) -> None:
    """
    Set the full EXIF timestamp on all files.

    *timestamp* is an ISO-like string (e.g. ``2024-07-20T13:55:20``
    or ``2024-07-20T13:55:20-06:00``). Raises :class:`ExifToolError` on
    failure.
    """
    _run_exiftool(
        [*_all_dates_args(_exif_timestamp(timestamp)), _OVERWRITE_IN_PLACE],
        files,
    )
