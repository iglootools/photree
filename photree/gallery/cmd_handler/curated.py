"""Export the curated files of a gallery's albums, and import them back."""

from collections.abc import Mapping
from pathlib import Path

from photree.album.store.album_discovery import discover_gallery_albums
from photree.album.store.curated import read_curated_files
from photree.foundation.ids import AlbumId
from photree.gallery.curated import (
    CuratedAlbum,
    CuratedImportPlan,
    CuratedImportRefusal,
    find_curated_dirs,
    plan_curated_import,
    read_curated_albums,
    write_curated_changes,
    write_curated_copy,
)


def export_curated(
    gallery_dir: Path,
    copy_dir: Path,
    *,
    dry_run: bool = False,
) -> tuple[CuratedAlbum, ...]:
    """
    Copy the curated files of *gallery_dir*'s albums to the new *copy_dir*.

    Returns the albums that have some. When none has, nothing is written.
    """
    albums = tuple(read_curated_albums(discover_gallery_albums(gallery_dir)))
    if albums and not dry_run:
        write_curated_copy(albums, gallery_dir, copy_dir)
    return albums


def import_curated(
    copy_dir: Path,
    id_to_path: Mapping[AlbumId, Path],
    *,
    overwrite: bool = False,
    dry_run: bool = False,
) -> CuratedImportPlan | CuratedImportRefusal:
    """
    Copy the curated files of *copy_dir* to the gallery's albums of the same IDs.

    *id_to_path* is the gallery's album index. A refusal writes nothing.
    """
    albums = read_curated_albums(find_curated_dirs(copy_dir))
    current = {
        album_id: CuratedAlbum(
            id_to_path[album_id],
            album_id,
            read_curated_files(id_to_path[album_id]),
        )
        for album in albums
        if (album_id := album.album_id) is not None and album_id in id_to_path
    }
    plan = plan_curated_import(albums, current, overwrite=overwrite)
    if isinstance(plan, CuratedImportPlan) and not dry_run:
        write_curated_changes(plan.changes)
    return plan
