from pathlib import Path

from photree.album.store.hidden_names import import_staging_dir
from photree.collection.store.hidden_names import StrandedCollectionMove, moving_dir
from photree.collection.store.protocol import COLLECTION_YAML
from photree.common.fs import temp_path
from photree.foundation.gallery_metadata import GALLERY_YAML
from photree.foundation.layout import PHOTREE_DIR
from photree.gallery.faces.manifest import gallery_faces_dir, manifest_path
from photree.gallery.leftovers import GalleryLeftovers, find_gallery_leftovers
from tests.testkit import (
    make_gallery,
    make_gallery_album,
    make_gallery_collection,
    write_file,
)


class TestFindGalleryLeftovers:
    def test_gallery_without_leftovers_has_none(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - Trip")
        make_gallery_collection(gallery, "2024-07 - Summer")

        assert find_gallery_leftovers(gallery) == GalleryLeftovers()

    def test_collection_in_the_staging_area_is_a_stranded_move(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        col_dir, col_id = make_gallery_collection(gallery, "2024-07 - Summer")
        stranded = moving_dir(gallery, col_dir, col_id)
        stranded.parent.mkdir(parents=True)
        col_dir.rename(stranded)

        leftovers = find_gallery_leftovers(gallery)

        assert leftovers.stranded_collection_moves == (
            StrandedCollectionMove(stranded, col_dir),
        )
        assert leftovers.has_errors

    def test_dateless_collection_belongs_directly_under_collections(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        stranded = moving_dir(gallery, gallery / "Best Of", "abc")
        stranded.mkdir(parents=True)

        assert find_gallery_leftovers(gallery).stranded_collection_moves == (
            StrandedCollectionMove(stranded, gallery / "collections" / "Best Of"),
        )

    def test_empty_staging_directories_are_no_leftover(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        (gallery / ".photree" / "staging" / "moving" / "abc").mkdir(parents=True)

        assert find_gallery_leftovers(gallery) == GalleryLeftovers()

    def test_copy_a_killed_import_left_is_a_warning(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        album_dir = gallery / "albums" / "2024" / "2024-07-14 - Trip"
        staging = import_staging_dir(gallery, album_dir)
        staging.mkdir(parents=True)

        leftovers = find_gallery_leftovers(gallery)

        assert leftovers.interrupted_imports == (staging,)
        assert leftovers.has_warnings
        assert not leftovers.has_errors

    def test_temp_files_beside_gallery_and_collection_metadata_are_warnings(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        col_dir, _ = make_gallery_collection(gallery, "2024-07 - Summer")
        new_col_dir = gallery / "collections" / "2024" / "2024-08 - Beach"
        temps = (
            temp_path(gallery / PHOTREE_DIR / GALLERY_YAML),
            gallery_faces_dir(gallery) / f"{manifest_path(gallery).name}.tmp",
            temp_path(col_dir / PHOTREE_DIR / COLLECTION_YAML),
            temp_path(new_col_dir / PHOTREE_DIR / COLLECTION_YAML),
        )
        for temp in temps:
            write_file(temp)

        leftovers = find_gallery_leftovers(gallery)

        assert sorted(leftovers.temp_files) == sorted(temps)
        assert leftovers.has_warnings
        assert not leftovers.has_errors
