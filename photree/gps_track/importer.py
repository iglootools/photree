"""
Import recordings into a GPS track, creating its metadata when it is new.

They are a file given by the user, which is copied, or the files of the track's
``to-import-<source>/`` directories, which are moved out of them, as an album's
import does with its own.
"""

import os
import re
import shutil
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum, auto
from pathlib import Path

from photree.album.importer.staging_cleanup import remove_dir_if_only_hidden_files
from photree.album.naming import NamingIssue
from photree.album.staging import TO_IMPORT_PREFIX
from photree.common.filechanges import creating, make_dirs, move_file, rename_path
from photree.common.fs import list_dirs, temp_path
from photree.common.unicode import nfc
from photree.gps_track.naming import check_gps_track_naming
from photree.gps_track.recordings import plan_gps_track_init, with_recordings
from photree.gps_track.store.metadata import (
    load_gps_track_metadata,
    save_gps_track_metadata,
)
from photree.gps_track.store.protocol import (
    SOURCE_NAME_PATTERN,
    GpsRecording,
    GpsTrackMetadata,
)


class RecordingImportErrorKind(StrEnum):
    """Why recordings cannot be imported."""

    TRACK_NAME = auto()
    """The track's directory name breaks the naming convention."""
    SOURCE_NAME = auto()
    """A staging directory names no valid source."""
    NOTHING_STAGED = auto()
    """The track has no staging directory, or one of them holds no file."""
    NOT_A_RECORDING = auto()
    """A directory is staged, or the file is hidden: it would be left out."""
    EXISTS = auto()
    """The track already has, or lists, a file of that name."""
    SAME_NAME = auto()
    """Two staged files have that name."""


@dataclass(frozen=True)
class RecordingImportProblem:
    """One reason to refuse an import, and the *path* it is about."""

    kind: RecordingImportErrorKind
    path: Path
    naming_issue: NamingIssue | None = None


@dataclass(frozen=True)
class RecordingImportRefusal:
    """Every reason an import into one track is refused."""

    problems: tuple[RecordingImportProblem, ...]


@dataclass(frozen=True)
class ImportedRecording:
    """The *file* to bring to *target*, and the device or app it is from."""

    file: Path
    target: Path
    source: str


@dataclass(frozen=True)
class RecordingImportPlan:
    """
    The recordings to bring into *gps_track_dir*, and the metadata to write.

    *staging_dirs* are emptied: with none, the files are copied, not moved.
    """

    gps_track_dir: Path
    recordings: tuple[ImportedRecording, ...]
    metadata: GpsTrackMetadata
    staging_dirs: tuple[Path, ...] = ()


def find_staging_dirs(gps_track_dir: Path) -> tuple[Path, ...]:
    """Return the ``to-import-<source>/`` directories of *gps_track_dir*."""
    return tuple(
        gps_track_dir / name
        for name in list_dirs(gps_track_dir)
        if name.startswith(TO_IMPORT_PREFIX)
    )


def _naming_problems(gps_track_dir: Path) -> list[RecordingImportProblem]:
    return [
        RecordingImportProblem(
            RecordingImportErrorKind.TRACK_NAME,
            gps_track_dir,
            naming_issue=issue,
        )
        for issue in check_gps_track_naming(gps_track_dir.resolve().name)
    ]


def _plan(
    gps_track_dir: Path,
    recordings: Sequence[ImportedRecording],
    problems: Sequence[RecordingImportProblem],
    staging_dirs: tuple[Path, ...] = (),
) -> RecordingImportPlan | RecordingImportRefusal:
    metadata = load_gps_track_metadata(gps_track_dir) or plan_gps_track_init(
        gps_track_dir,
    )
    listed = {nfc(r.file) for r in metadata.recordings.values()}
    # Without case: some filesystems find a name in another case.
    names = Counter(nfc(r.file.name).casefold() for r in recordings)
    kinds: list[tuple[RecordingImportErrorKind, Callable[[ImportedRecording], bool]]]
    kinds = [
        (
            RecordingImportErrorKind.NOT_A_RECORDING,
            lambda r: r.file.name.startswith("."),
        ),
        (
            RecordingImportErrorKind.EXISTS,
            lambda r: nfc(r.file.name) in listed or os.path.lexists(r.target),
        ),
        (
            RecordingImportErrorKind.SAME_NAME,
            lambda r: names[nfc(r.file.name).casefold()] > 1,
        ),
    ]
    found = (
        *_naming_problems(gps_track_dir),
        *problems,
        *(
            RecordingImportProblem(kind, r.file)
            for r in recordings
            for kind, applies in kinds
            if applies(r)
        ),
    )
    if found:
        return RecordingImportRefusal(found)
    return RecordingImportPlan(
        gps_track_dir,
        tuple(recordings),
        with_recordings(
            metadata,
            [GpsRecording(file=r.file.name, source=r.source) for r in recordings],
        ),
        staging_dirs,
    )


def plan_file_import(
    file: Path,
    gps_track_dir: Path,
    source: str,
) -> RecordingImportPlan | RecordingImportRefusal:
    """
    Decide how *file*, recorded by *source*, joins *gps_track_dir*.

    Raises :class:`~photree.foundation.metadata_io.InvalidMetadataError` when the
    track's metadata is unusable.
    """
    recording = ImportedRecording(file, gps_track_dir / file.name, source)
    return _plan(gps_track_dir, [recording], [])


def _staging_problems(staging_dir: Path) -> list[RecordingImportProblem]:
    source = staging_dir.name.removeprefix(TO_IMPORT_PREFIX)
    entries = [p for p in staging_dir.iterdir() if not p.name.startswith(".")]
    return [
        RecordingImportProblem(kind, path)
        for kind, path in (
            *(
                [(RecordingImportErrorKind.SOURCE_NAME, staging_dir)]
                if re.match(SOURCE_NAME_PATTERN, source) is None
                else []
            ),
            *(
                [(RecordingImportErrorKind.NOTHING_STAGED, staging_dir)]
                if not entries
                else []
            ),
            *(
                (RecordingImportErrorKind.NOT_A_RECORDING, p)
                for p in entries
                if not p.is_file()
            ),
        )
    ]


def plan_staged_import(
    gps_track_dir: Path,
) -> RecordingImportPlan | RecordingImportRefusal:
    """
    Decide how the files of the ``to-import-<source>/`` directories join the track.

    Raises as :func:`plan_file_import` does.
    """
    staging_dirs = find_staging_dirs(gps_track_dir)
    recordings = [
        ImportedRecording(
            file,
            gps_track_dir / file.name,
            staging_dir.name.removeprefix(TO_IMPORT_PREFIX),
        )
        for staging_dir in staging_dirs
        for file in sorted(staging_dir.iterdir())
        if file.is_file() and not file.name.startswith(".")
    ]
    nothing = RecordingImportProblem(
        RecordingImportErrorKind.NOTHING_STAGED,
        gps_track_dir,
    )
    return _plan(
        gps_track_dir,
        recordings,
        [
            *([nothing] if not staging_dirs else []),
            *(problem for d in staging_dirs for problem in _staging_problems(d)),
        ],
        staging_dirs,
    )


def _copy(recording: ImportedRecording) -> None:
    copy = temp_path(recording.target)
    with creating(copy):
        shutil.copy2(recording.file, copy)
    rename_path(copy, recording.target)


def carry_out_recording_import(plan: RecordingImportPlan) -> None:
    """Bring each file in, then write the metadata that gives it its ID."""
    make_dirs(plan.gps_track_dir)
    for recording in plan.recordings:
        if plan.staging_dirs:
            move_file(recording.file, recording.target)
        else:
            _copy(recording)
    save_gps_track_metadata(plan.gps_track_dir, plan.metadata)
    for staging_dir in plan.staging_dirs:
        remove_dir_if_only_hidden_files(staging_dir)
