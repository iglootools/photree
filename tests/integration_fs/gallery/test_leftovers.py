from pathlib import Path

from photree.collection.store.protocol import COLLECTION_YAML
from photree.common.fs import temp_path
from photree.foundation.gallery_metadata import GALLERY_YAML
from photree.foundation.layout import PHOTREE_DIR
from photree.gallery.faces.manifest import gallery_faces_dir, manifest_path
from photree.gallery.leftovers import find_gallery_temp_files
from tests.testkit import make_gallery, make_gallery_collection, write_file


class TestFindGalleryTempFiles:
    def test_clean_gallery_has_none(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_collection(gallery, "2024-07 - Summer")

        assert find_gallery_temp_files(gallery) == ()

    def test_finds_those_beside_gallery_and_collection_metadata(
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

        assert sorted(find_gallery_temp_files(gallery)) == sorted(temps)
