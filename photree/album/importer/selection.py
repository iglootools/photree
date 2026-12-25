"""
Read and merge an iOS photo selection from a staging dir and/or a CSV.

The staging dir is ``to-import-ios-<name>/`` and the CSV is
``to-import-ios-<name>.csv``. Both are optional; when both are present their
entries are merged and deduplicated by image number.
"""

import csv
import os
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from photree.album.store.media_source import ios_img_number
from photree.common.filechanges import replacing
from photree.common.fs import list_files, temp_path
from photree.common.kebab import kebab
from photree.foundation.layout import PHOTREE_DIR


@dataclass(frozen=True)
class SelectionSources:
    """
    An iOS selection's entries from each source, and both merged.

    *merged* holds one entry per image number, the staging dir's winning.
    """

    dir_files: tuple[str, ...]
    csv_files: tuple[str, ...]
    merged: tuple[str, ...]


class SelectionCsvErrorKind(StrEnum):
    """Why a selection CSV that exists cannot be read."""

    NOT_UTF8 = "not-utf8"
    MALFORMED = "malformed"


@dataclass(frozen=True)
class SelectionCsvProblem:
    """
    A selection CSV that exists but cannot be read.

    *line* is the 1-based line the CSV parser rejected, ``None`` when the
    problem is the whole file's (not UTF-8); *cause* is the parser's error.
    """

    kind: SelectionCsvErrorKind
    csv_path: Path
    line: int | None = None
    cause: csv.Error | None = None


class SelectionCsvError(ValueError):
    """Raised when a selection CSV exists but is not UTF-8 or not valid CSV."""

    def __init__(self, problem: SelectionCsvProblem) -> None:
        """Build the error from the *problem* found in the CSV."""
        self.problem = problem
        super().__init__(f"{problem.csv_path}: {kebab(problem.kind)}")


def read_selection_csv(csv_path: Path) -> list[str]:
    """
    Read a selection CSV, returning an empty list when it is absent or empty.

    Blank lines and leading/trailing whitespace are ignored. Raises
    :class:`SelectionCsvError` when the file exists but is not UTF-8 or not
    valid CSV: read as empty, the import would skip the album, or succeed on
    the staging dir alone, without a word about the rows it never saw.
    """
    if not csv_path.is_file():
        return []
    try:
        # utf-8-sig: a spreadsheet that saves "CSV UTF-8" writes a byte order
        # mark, which would otherwise stick to the first filename.
        with Path(csv_path).open(encoding="utf-8-sig", newline="") as f:
            rows = csv.reader(f)
            try:
                return sorted(
                    cell.strip()
                    for row in rows
                    if row
                    for cell in row[:1]
                    if cell.strip()
                )
            except csv.Error as exc:
                raise SelectionCsvError(
                    SelectionCsvProblem(
                        SelectionCsvErrorKind.MALFORMED,
                        csv_path,
                        line=rows.line_num,
                        cause=exc,
                    ),
                ) from exc
    except UnicodeDecodeError as exc:
        raise SelectionCsvError(
            SelectionCsvProblem(SelectionCsvErrorKind.NOT_UTF8, csv_path),
        ) from exc


def write_selection_csv(csv_path: Path, filenames: list[str]) -> None:
    """
    Write *filenames* as a one-column, no-header CSV (the format read back).

    The rows go to a temporary file in the album's ``.photree/``, flushed to
    disk, then renamed over *csv_path*, so a reader sees either the old
    selection or the new one whole. Writing in place truncates first: a kill
    or a full disk mid-write lost the rows the user still had to import. The
    temporary file is photree's, so it stays out of the album directory,
    which is the user's.
    """
    tmp_path = temp_path(csv_path.parent / PHOTREE_DIR / csv_path.name)
    try:
        tmp_path.parent.mkdir(exist_ok=True)
        with tmp_path.open("w", encoding="utf-8", newline="") as f:
            csv.writer(f).writerows([name] for name in filenames)
            f.flush()
            os.fsync(f.fileno())
        with replacing(csv_path):
            tmp_path.replace(csv_path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _merge_selections(dir_files: list[str], csv_files: list[str]) -> tuple[str, ...]:
    """
    Merge the directory and CSV selections, one entry per image number.

    When the same image number appears in both sources, the directory entry
    is preferred (actual exported file is more canonical than a CSV row).
    """
    # Later keys overwrite earlier ones in a dict, so building it from the
    # reversed sequence lets the first occurrence (dir entries first) win.
    by_number = {ios_img_number(f): f for f in reversed([*dir_files, *csv_files])}
    return tuple(sorted(by_number.values()))


def read_selection(
    selection_dir: Path | None,
    csv_path: Path | None,
) -> SelectionSources:
    """
    Read the selection from the staging directory and the CSV.

    Either source may be ``None`` (absent). Merges both with silent
    deduplication by image number. Raises :class:`SelectionCsvError` when
    the CSV exists but cannot be read.
    """
    dir_files = list_files(selection_dir) if selection_dir is not None else []
    csv_files = read_selection_csv(csv_path) if csv_path is not None else []
    merged = _merge_selections(dir_files, csv_files)
    return SelectionSources(
        dir_files=tuple(dir_files),
        csv_files=tuple(csv_files),
        merged=merged,
    )


def has_selection(
    selection_dir: Path | None,
    csv_path: Path | None,
) -> bool:
    """
    Return whether the staging dir and CSV together select any file.

    Raises :class:`SelectionCsvError` when the CSV exists but cannot be read.
    """
    return len(read_selection(selection_dir, csv_path).merged) > 0
