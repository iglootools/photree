from pathlib import Path

import pytest

from photree.album.store.partial_import import (
    PartialImportError,
    clear_partial_import,
    find_partial_import,
    mark_partial_import,
    require_complete_import,
)
from tests.testkit import make_album


class TestPartialImport:
    def test_marks_add_up_until_cleared(self, tmp_path: Path) -> None:
        album, _ = make_album(tmp_path, "2024-07-14 - Trip")

        mark_partial_import(album, ("std-nelu",))
        mark_partial_import(album, ("ios-main",))
        assert find_partial_import(album) == ("ios-main", "std-nelu")

        clear_partial_import(album)
        clear_partial_import(album)
        assert find_partial_import(album) == ()

    def test_only_a_marked_album_is_refused(self, tmp_path: Path) -> None:
        album, _ = make_album(tmp_path, "2024-07-14 - Trip")
        require_complete_import(album)

        mark_partial_import(album, ("ios-main",))
        with pytest.raises(PartialImportError) as raised:
            require_complete_import(album)

        assert raised.value.album_dir == album
        assert raised.value.archive_dirs == ("ios-main",)
