"""
Bring recordings into a gallery's GPS tracks.

A recording goes into a track of its own, named after what it says. One that starts
at the very second another does is the same outing, saved by another app, and
joins its track. A file the gallery has already is not kept twice.
"""

import filecmp
import shutil
import tempfile
import zipfile
from collections import defaultdict
from collections.abc import Generator, Iterable, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from itertools import count
from pathlib import Path

from photree.common.filechanges import creating, make_dirs, rename_path
from photree.common.fs import temp_path
from photree.common.unicode import nfc
from photree.foundation.activity import Activity
from photree.foundation.ids import GpsTrackId
from photree.foundation.layout import GPS_TRACKS_DIR
from photree.foundation.metadata_io import read_or_none
from photree.gps_track.id import generate_gps_track_id
from photree.gps_track.naming import (
    choose_free_name,
    compute_gps_track_name,
    format_start,
)
from photree.gps_track.parsing import RECORDING_EXTENSIONS, read_recording
from photree.gps_track.parsing.protocol import (
    RecordingError,
    RecordingErrorKind,
    RecordingFacts,
)
from photree.gps_track.recordings import build_recording, with_recordings
from photree.gps_track.store.discovery import discover_gps_tracks
from photree.gps_track.store.metadata import (
    load_gps_track_metadata,
    save_gps_track_metadata,
)
from photree.gps_track.store.protocol import GpsTrackMetadata


@dataclass(frozen=True)
class GpsImport:
    """What importing *file*, which the user gave, does: the track it ends up in."""

    file: Path
    track_dir: Path
    track_id: GpsTrackId
    is_known: bool
    """Whether the gallery had it already."""

    activities: tuple[Activity, ...] = ()
    """What was done, by all the recordings of the track."""


@dataclass(frozen=True)
class GpsImportPlan:
    """
    What importing a set of files does, and the files refused.

    Nothing of a refused file is imported, not even the other recordings of an
    archive.
    """

    imports: tuple[GpsImport, ...]
    refused: tuple[RecordingError, ...]
    changes: tuple[_Track, ...]
    """The tracks that get a recording, for :func:`carry_out_gps_import`."""


@dataclass(frozen=True)
class _Recording:
    """A recording at *path*, of a *file* the user gave: itself, or its archive."""

    file: Path
    path: Path
    facts: RecordingFacts


@dataclass(frozen=True)
class _Track:
    """A track, new or not, its metadata to save, and the files it gets."""

    path: Path
    metadata: GpsTrackMetadata
    new_files: tuple[tuple[Path, str], ...] = ()
    """Each file to copy, and the name it gets."""


def _unpack(archive_path: Path, directory: Path) -> list[Path]:
    """Extract the recordings of a ZIP file, as Garmin Connect gives them."""
    try:
        with zipfile.ZipFile(archive_path) as archive:
            members = [
                name
                for name in archive.namelist()
                if not name.endswith("/")
                and not Path(name).name.startswith(".")
                and "__MACOSX" not in Path(name).parts
            ]
            # Else a caller could take the archive for what was imported of it.
            if any(Path(m).suffix.lower() not in RECORDING_EXTENSIONS for m in members):
                raise RecordingError(archive_path, RecordingErrorKind.OTHER_FILES)
            # Under their names alone: a path in the archive could lead anywhere.
            for number, name in enumerate(members):
                target = directory / str(number) / Path(name).name
                target.parent.mkdir(parents=True)
                with archive.open(name) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
    except (zipfile.BadZipFile, RuntimeError) as exc:
        raise RecordingError(archive_path, RecordingErrorKind.MALFORMED) from exc
    if not members:
        raise RecordingError(archive_path, RecordingErrorKind.UNKNOWN_FORMAT)
    return [directory / str(n) / Path(m).name for n, m in enumerate(members)]


def _read(file: Path, directory: Path) -> tuple[_Recording, ...] | RecordingError:
    """Read *file*, or each recording of it when it is an archive."""
    try:
        paths = _unpack(file, directory) if file.suffix.lower() == ".zip" else [file]
        return tuple(_Recording(file, path, read_recording(path)) for path in paths)
    except RecordingError as exc:
        return RecordingError(file, exc.kind)


def _free_file_name(name: str, taken: Iterable[str]) -> str:
    """Return *name*, numbered when the track has another file of that name."""
    known = {nfc(t).casefold() for t in taken}
    path = Path(name)
    names = (
        name if number == 1 else f"{path.stem} - {number:02}{path.suffix}"
        for number in count(1)
    )
    return next(n for n in names if nfc(n).casefold() not in known)


class _Tracks:
    """
    The tracks of a gallery as an import adds to them, found by start or content.

    It changes as it goes: a gallery may have thousands of tracks, and an import
    thousands of files.
    """

    def __init__(self, gallery_dir: Path) -> None:
        """Load the tracks of the gallery that can be read."""
        self._root = gallery_dir / GPS_TRACKS_DIR
        self._names = {path.name for path in discover_gps_tracks(gallery_dir)}
        self._tracks = {
            path: _Track(path, metadata)
            for path in discover_gps_tracks(gallery_dir)
            if (metadata := read_or_none(load_gps_track_metadata, path)) is not None
        }
        self._by_start = {
            recording.start: path
            for path, track in self._tracks.items()
            for recording in track.metadata.recordings.values()
            if recording.start is not None
        }
        self._by_size: defaultdict[int, list[tuple[Path, Path]]] = defaultdict(list)
        for path, track in self._tracks.items():
            for recording in track.metadata.recordings.values():
                file = path / recording.file
                if file.is_file():
                    self._by_size[file.stat().st_size].append((file, path))

    @property
    def changed(self) -> tuple[_Track, ...]:
        """Return the tracks that get a recording."""
        return tuple(track for track in self._tracks.values() if track.new_files)

    def add(self, recording: _Recording) -> GpsImport:
        """Put *recording* in the track it belongs to, a new one when it has none."""
        same_size = self._by_size[recording.path.stat().st_size]
        holder = next(
            (
                path
                for file, path in same_size
                if filecmp.cmp(recording.path, file, shallow=False)
            ),
            None,
        )
        path = holder if holder is not None else self._add_new(recording)
        return GpsImport(
            recording.file,
            path,
            self._tracks[path].metadata.id,
            is_known=holder is not None,
            activities=self._tracks[path].metadata.find_activities(),
        )

    def _add_new(self, recording: _Recording) -> Path:
        """Add a recording no track has, and return the track it goes into."""
        start = recording.facts.start
        same_outing = self._by_start.get(start)
        track = (
            _with_recording(self._tracks[same_outing], recording)
            if same_outing is not None
            else self._new_track(recording)
        )
        self._tracks[track.path] = track
        self._by_start[start] = track.path
        self._by_size[recording.path.stat().st_size].append(
            (recording.path, track.path),
        )
        return track.path

    def _new_track(self, recording: _Recording) -> _Track:
        start = recording.facts.start
        track = _with_recording(
            _Track(self._root, GpsTrackMetadata(id=generate_gps_track_id())),
            recording,
        )
        expected = compute_gps_track_name(track.metadata) or format_start(start)
        name = choose_free_name(expected, self._names)
        self._names.add(name)
        return replace(track, path=self._root / name[:4] / name)


def _with_recording(track: _Track, recording: _Recording) -> _Track:
    name = _free_file_name(
        recording.path.name,
        (r.file for r in track.metadata.recordings.values()),
    )
    return _Track(
        track.path,
        with_recordings(track.metadata, [build_recording(name, recording.facts)]),
        (*track.new_files, (recording.path, name)),
    )


@contextmanager
def planned_gps_import(
    files: Sequence[Path],
    gallery_dir: Path,
) -> Generator[GpsImportPlan]:
    """
    Decide where each recording of *files* goes, writing nothing to the gallery.

    The plan can be carried out inside the block only: the recordings of an
    archive are extracted for that long.
    """
    with tempfile.TemporaryDirectory(prefix="photree-") as unpacked:
        read = [
            _read(file, Path(unpacked) / str(number))
            for number, file in enumerate(files)
        ]
        tracks = _Tracks(gallery_dir)
        yield GpsImportPlan(
            tuple(
                tracks.add(recording)
                for found in read
                if isinstance(found, tuple)
                for recording in found
            ),
            tuple(found for found in read if isinstance(found, RecordingError)),
            tracks.changed,
        )


def carry_out_gps_import(plan: GpsImportPlan) -> None:
    """Copy each recording into its track, then save what the track holds."""
    for track in plan.changes:
        make_dirs(track.path)
        for path, name in track.new_files:
            copy = temp_path(track.path / name)
            with creating(copy):
                shutil.copy2(path, copy)
            rename_path(copy, track.path / name)
        save_gps_track_metadata(track.path, track.metadata)
