"""Factories for the files, albums, galleries and collections the tests set up."""

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TypedDict, Unpack

import cv2
import numpy as np

from photree.album.id import generate_album_id
from photree.album.refresh import refresh_album_derived_data
from photree.album.store.curated import (
    AlbumKind,
    activities_path,
    set_album_kind,
)
from photree.album.store.media_source import MAIN_MEDIA_SOURCE
from photree.album.store.metadata import save_album_metadata
from photree.album.store.needs_rebuild import mark_for_rebuild
from photree.album.store.protocol import AlbumMetadata
from photree.collection.eras.members import compute_era_date
from photree.collection.id import generate_collection_id
from photree.collection.init import init_collection
from photree.collection.naming import dated_name, event_target_dir
from photree.collection.settings import GivenSettings, parse_period
from photree.collection.store.metadata import save_collection_metadata
from photree.collection.store.protocol import (
    CATEGORY_DIRS,
    CollectionMetadata,
    ThemeCategory,
    Thread,
)
from photree.common.exif import exiftool_session, set_exif_date_time
from photree.common.journal import Journal
from photree.foundation.activity import Activity
from photree.foundation.gallery_metadata import GalleryMetadata, save_gallery_metadata
from photree.foundation.ids import AlbumId, CollectionId
from photree.foundation.layout import (
    ALBUMS_DIR,
    COLLECTIONS_DIR,
    ERAS_DIR,
    GPS_TRACKS_DIR,
    SELECTIONS_DIR,
    THEMES_DIR,
)
from photree.foundation.linking import LinkMode
from photree.foundation.staging import is_staged
from photree.gps_track.naming import compute_gps_track_name, format_start
from photree.gps_track.recordings import init_gps_track
from photree.gps_track.store.protocol import GpsTrackMetadata
from tests.gps_files import write_fit, write_gpx


def write_file(path: Path, content: str = "data") -> None:
    """Write *content* to *path*, creating its parent directories."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def write_files(directory: Path, names: list[str]) -> Path:
    """
    Create *directory* holding a file per name, and return it.

    Each file holds ``data-<name>``, so files with different names differ.
    """
    directory.mkdir(parents=True, exist_ok=True)
    for name in names:
        (directory / name).write_text(f"data-{name}", encoding="utf-8")
    return directory


def file_names(directory: Path) -> set[str]:
    """Return the names of the files in *directory*, none when it does not exist."""
    if not directory.is_dir():
        return set()
    return {f.name for f in directory.iterdir() if f.is_file()}


def mark_album(album_dir: Path, album_id: str | None = None) -> AlbumId:
    """Write the album's ``album.yaml`` with *album_id*, or a new ID; return the ID."""
    aid = AlbumId(album_id) if album_id is not None else generate_album_id()
    save_album_metadata(album_dir, AlbumMetadata(id=aid))
    return aid


def add_ios_media_source(album_dir: Path) -> None:
    """Give the album a minimal iOS media source: one original, empty browsable dirs."""
    write_file(album_dir / "ios-main" / "orig-img" / "IMG_0001.HEIC")
    (album_dir / "main-img").mkdir(parents=True, exist_ok=True)
    (album_dir / "main-jpg").mkdir(parents=True, exist_ok=True)


def add_emptied_std_media_source(album_dir: Path) -> None:
    """
    Give the album a std media source whose browsable directory is empty.

    The archive keeps one video (``std-nelu/orig-vid/clip.mov``) while
    ``nelu-vid/`` holds nothing, so ``fix --rm-upstream`` refuses to delete
    the whole archive unless forced.
    """
    write_file(album_dir / "std-nelu" / "orig-vid" / "clip.mov")
    (album_dir / "nelu-vid").mkdir(parents=True)


def add_jpg_dir_to_rebuild(album_dir: Path) -> None:
    """
    Give the album an iOS media source whose ``main-jpg/`` a refresh left incomplete.

    Two images are archived and browsable, but ``main-jpg/`` holds only the
    first one and carries the incomplete marker, as after sips failed on the
    second: ``fix --rm-upstream`` must refuse rather than delete its original.
    """
    write_file(album_dir / "ios-main/orig-img/IMG_0001.HEIC")
    write_file(album_dir / "ios-main/orig-img/IMG_0002.HEIC")
    write_file(album_dir / "main-img/IMG_0001.HEIC")
    write_file(album_dir / "main-img/IMG_0002.HEIC")
    write_file(album_dir / "main-jpg/IMG_0001.jpg")
    mark_for_rebuild(album_dir, "main-jpg")


def add_consistent_ios_album(album: Path) -> None:
    """
    Give *album* a well-formed iOS media source, consistent across every directory.

    Two images (a HEIC with its edit and AAE sidecars, a PNG) and a video,
    with matching browsable and JPEG copies, so every check passes on it.
    """
    # ios/orig-img: IMG_0001.HEIC + AAE, IMG_0002.PNG (no AAE for PNG)
    write_file(album / MAIN_MEDIA_SOURCE.orig_img_dir / "IMG_0001.HEIC", "heic-orig")
    write_file(album / MAIN_MEDIA_SOURCE.orig_img_dir / "IMG_0001.AAE", "aae-orig")
    write_file(album / MAIN_MEDIA_SOURCE.orig_img_dir / "IMG_0002.PNG", "png-orig")

    write_file(
        album / MAIN_MEDIA_SOURCE.edit_img_dir / "IMG_E0001.HEIC",
        "heic-rendered",
    )
    write_file(album / MAIN_MEDIA_SOURCE.edit_img_dir / "IMG_O0001.AAE", "aae-rendered")

    # main-img: rendered for 0001, orig PNG for 0002
    write_file(album / MAIN_MEDIA_SOURCE.img_dir / "IMG_E0001.HEIC", "heic-rendered")
    write_file(album / MAIN_MEDIA_SOURCE.img_dir / "IMG_0002.PNG", "png-orig")

    write_file(album / MAIN_MEDIA_SOURCE.orig_vid_dir / "IMG_0003.MOV", "mov-orig")
    write_file(album / MAIN_MEDIA_SOURCE.vid_dir / "IMG_0003.MOV", "mov-orig")

    (album / MAIN_MEDIA_SOURCE.edit_vid_dir).mkdir(parents=True, exist_ok=True)

    write_file(album / MAIN_MEDIA_SOURCE.jpg_dir / "IMG_E0001.jpg", "jpeg-converted")
    write_file(album / MAIN_MEDIA_SOURCE.jpg_dir / "IMG_0002.PNG", "png-copied")


def make_album(
    parent: Path,
    name: str,
    *,
    album_id: str | None = None,
) -> tuple[Path, AlbumId]:
    """
    Create album *name* under *parent*, with a minimal iOS media source.

    Returns the album's directory and its ID (*album_id*, or a new one).
    """
    album_dir = parent / name
    add_ios_media_source(album_dir)
    return album_dir, mark_album(album_dir, album_id)


def make_timed_album(
    album_dir: Path,
    sources: Mapping[str, Mapping[str, str]],
) -> Path:
    """
    Create an album of dated JPEGs, whose capture times the fakes can read.

    *sources* maps an archive directory (``std-main``) to its photos: the ISO
    capture time of each, by name without extension. The time is the start of
    the file (``tests.fakes.read_written_timestamps``).
    """
    for archive, photos in sources.items():
        for stem, captured in photos.items():
            content = f"{captured}\n{album_dir.name}/{archive}/{stem}"
            write_file(album_dir / archive / "orig-img" / f"{stem}.jpg", content)
    mark_album(album_dir)
    return album_dir


def make_album_with_exif_mismatch(parent: Path) -> Path:
    """
    Build a std album dated 2024-07-20 holding a picture taken on 2023-01-01.

    Needs exiftool, which writes the picture's date and fills the EXIF cache.
    """
    album = parent / "2024-07-20 - Beach"
    img = album / "std-main" / "orig-img" / "DSC_0001.jpg"
    img.parent.mkdir(parents=True)
    cv2.imwrite(str(img), np.zeros((8, 8, 3), dtype=np.uint8))
    set_exif_date_time([img], "2023-01-01T10:00:00")
    save_album_metadata(album, AlbumMetadata(id=generate_album_id()))
    # Not `album refresh`, whose face detection needs sips for its thumbnails.
    with exiftool_session() as exiftool:
        refresh_album_derived_data(
            album,
            link_mode=LinkMode.HARDLINK,
            exiftool=exiftool,
        )
    return album


def make_gallery(
    parent: Path,
    *,
    link_mode: LinkMode = LinkMode.HARDLINK,
    faces_enabled: bool = True,
) -> Path:
    """Create a ``gallery`` directory under *parent* with its ``gallery.yaml``."""
    gallery = parent / "gallery"
    gallery.mkdir(parents=True)
    save_gallery_metadata(
        gallery,
        GalleryMetadata(link_mode=link_mode, faces_enabled=faces_enabled),
    )
    return gallery


def make_gallery_album(
    gallery: Path,
    name: str,
    *,
    album_id: str | None = None,
    activities: Sequence[str] = (),
    kind: AlbumKind | None = None,
) -> tuple[Path, AlbumId]:
    """
    :func:`make_album` in the gallery's year directory, ``albums/<year>/``.

    With *activities* or a *kind*, its ``curated/`` says so.
    """
    album_dir, made_id = make_album(
        gallery / ALBUMS_DIR / name[:4],
        name,
        album_id=album_id,
    )
    if activities:
        write_file(
            activities_path(album_dir),
            "\n".join(["activities:", *(f"- type: {a}" for a in activities), ""]),
        )
    if kind is not None:
        set_album_kind(album_dir, kind)
    return album_dir, made_id


class CollectionFields(TypedDict, total=False):
    """The member lists of :class:`CollectionMetadata` :func:`make_collection` takes."""

    albums: Sequence[str]
    collections: Sequence[str]
    images: Sequence[str]
    videos: Sequence[str]


def make_collection(
    parent: Path,
    name: str,
    *,
    albums: Sequence[str] = (),
    collections: Sequence[str] = (),
    images: Sequence[str] = (),
    videos: Sequence[str] = (),
) -> tuple[Path, CollectionId]:
    """
    Create collection *name* under *parent*, holding the given member IDs.

    Returns the collection's directory and its new ID.
    """
    collection_dir = parent / name
    collection_dir.mkdir(parents=True)
    collection_id = generate_collection_id()
    save_collection_metadata(
        collection_dir,
        CollectionMetadata(
            id=collection_id,
            albums=list(albums),
            collections=list(collections),
            images=list(images),
            videos=list(videos),
        ),
    )
    return collection_dir, collection_id


def make_event(
    gallery: Path,
    name: str,
    **fields: Unpack[CollectionFields],
) -> tuple[Path, CollectionId]:
    """:func:`make_collection` where the gallery keeps an event of that name."""
    return make_collection(event_target_dir(gallery, name).parent, name, **fields)


def make_era(
    gallery: Path,
    name: str,
    *,
    periods: Sequence[str],
    thread: Thread = Thread.HOME,
) -> Path:
    """
    Create an era, named after its periods as the gallery keeps it, not refreshed.

    *periods* are as ``--period`` takes them.
    """
    era_date = compute_era_date([parse_period(period) for period in periods])
    era_dir = gallery / COLLECTIONS_DIR / ERAS_DIR / dated_name(name, era_date)
    era_dir.mkdir(parents=True)
    init_collection(era_dir, settings=GivenSettings(thread=thread, periods=periods))
    return era_dir


def make_theme(
    gallery: Path,
    name: str,
    *,
    category: ThemeCategory = ThemeCategory.OUTDOORS_AND_SPORTS,
    activities: Sequence[str] = ("knitting",),
    suggestion_words: Sequence[str] = (),
) -> Path:
    """Create a theme of that *category* with those settings, not refreshed."""
    theme_dir = gallery / COLLECTIONS_DIR / THEMES_DIR / CATEGORY_DIRS[category] / name
    theme_dir.mkdir(parents=True)
    init_collection(
        theme_dir,
        settings=GivenSettings(
            activities=tuple(map(Activity, activities)),
            suggestion_words=suggestion_words,
        ),
    )
    return theme_dir


def make_selection(
    gallery: Path,
    name: str,
    **fields: Unpack[CollectionFields],
) -> tuple[Path, CollectionId]:
    """:func:`make_collection` in the gallery's ``collections/selections/``."""
    return make_collection(
        gallery / COLLECTIONS_DIR / SELECTIONS_DIR,
        name,
        **fields,
    )


HIKE_START = datetime(2024, 7, 14, 7, 30, tzinfo=timezone(timedelta(hours=-6)))


def write_recording(path: Path, start: datetime = HIKE_START) -> Path:
    """Write a hike that starts at *start* in Calgary, in the format of *path*."""
    return (write_fit if path.suffix == ".fit" else write_gpx)(path, start)


def make_gps_track(
    gallery: Path,
    start: datetime | None = None,
    *,
    files: Sequence[str] = ("lake.gpx",),
) -> tuple[Path, GpsTrackMetadata]:
    """
    Create an initialized GPS track in the gallery's ``gps-tracks/<year>/``.

    Each of *files* is a hike from *start*, by default :data:`HIKE_START`.
    """
    start = start or HIKE_START
    year_dir = gallery / GPS_TRACKS_DIR / f"{start:%Y}"
    gps_track_dir = year_dir / format_start(start)
    gps_track_dir.mkdir(parents=True)
    for file in files:
        write_recording(gps_track_dir / file, start)
    metadata = init_gps_track(gps_track_dir)
    named = year_dir / (compute_gps_track_name(metadata) or gps_track_dir.name)
    gps_track_dir.rename(named)
    return named, metadata


def tree_snapshot(root: Path) -> dict[str, str]:
    """Return what *root* holds: each path, with a file's content or what it is."""
    return {
        str(path.relative_to(root)): (
            f"link to {path.readlink()}"
            if path.is_symlink()
            else "directory"
            if path.is_dir()
            else path.read_bytes().hex()
        )
        for path in root.rglob("*")
    }


def make_journal(directory: Path) -> Journal:
    """Return the journal of a command, kept in *directory* with what it undoes."""
    directory.mkdir()
    return Journal(
        directory / "log",
        {"command": "test"},
        backup_dir_for=lambda _path: directory / "undo",
        is_scratch=is_staged,
    )
