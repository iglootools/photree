from pathlib import Path

import pytest

from photree.foundation.gallery_metadata import (
    GalleryMetadata,
    load_gallery_metadata,
    save_gallery_metadata,
)
from photree.foundation.linking import LinkMode
from photree.gallery.settings import (
    GalleryAlreadyInitializedError,
    gallery_metadata_path,
    init_gallery,
    plan_gallery_init,
    plan_gallery_settings_update,
    update_gallery_settings,
)


class TestInitGallery:
    def test_writes_the_link_mode(self, tmp_path: Path) -> None:
        init_gallery(tmp_path, link_mode=LinkMode.SYMLINK)

        assert load_gallery_metadata(gallery_metadata_path(tmp_path)) == (
            GalleryMetadata(link_mode=LinkMode.SYMLINK)
        )

    def test_dry_run_writes_nothing(self, tmp_path: Path) -> None:
        planned = plan_gallery_init(tmp_path, link_mode=LinkMode.SYMLINK)

        assert not gallery_metadata_path(tmp_path).exists()
        assert init_gallery(tmp_path, link_mode=LinkMode.SYMLINK) == planned

    def test_initialized_gallery_is_refused(self, tmp_path: Path) -> None:
        save_gallery_metadata(tmp_path, GalleryMetadata())

        with pytest.raises(GalleryAlreadyInitializedError) as raised:
            init_gallery(tmp_path, link_mode=LinkMode.SYMLINK)

        assert raised.value.gallery_yaml == gallery_metadata_path(tmp_path)


class TestUpdateGallerySettings:
    def test_changes_only_the_settings_given(self, tmp_path: Path) -> None:
        save_gallery_metadata(tmp_path, GalleryMetadata(link_mode=LinkMode.HARDLINK))

        update = update_gallery_settings(tmp_path, faces_enabled=False)

        assert update.changed
        assert update.updated == GalleryMetadata(
            link_mode=LinkMode.HARDLINK,
            faces_enabled=False,
        )
        assert load_gallery_metadata(gallery_metadata_path(tmp_path)) == update.updated

    def test_dry_run_writes_nothing(self, tmp_path: Path) -> None:
        save_gallery_metadata(tmp_path, GalleryMetadata(link_mode=LinkMode.HARDLINK))

        update = plan_gallery_settings_update(tmp_path, link_mode=LinkMode.SYMLINK)

        assert update.updated.link_mode is LinkMode.SYMLINK
        assert load_gallery_metadata(gallery_metadata_path(tmp_path)) == (
            GalleryMetadata(link_mode=LinkMode.HARDLINK)
        )
        assert update_gallery_settings(tmp_path, link_mode=LinkMode.SYMLINK) == update

    def test_same_value_is_no_change(self, tmp_path: Path) -> None:
        save_gallery_metadata(tmp_path, GalleryMetadata(link_mode=LinkMode.HARDLINK))

        update = update_gallery_settings(tmp_path, link_mode=LinkMode.HARDLINK)

        assert not update.changed
