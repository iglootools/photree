"""An album import that fails partway leaves the album, and what is staged, as is."""

import os
from pathlib import Path

import pytest

from tests.fakes import invoke_cli
from tests.testkit import make_gallery, tree_snapshot, write_file

pytestmark = pytest.mark.skipif(
    os.geteuid() == 0,
    reason="root reads a file whatever its permissions",
)

_UNREADABLE = "to-import-std-nelu/orig/DSC_0002.JPG"


def _import(album: Path) -> tuple[int, str]:
    source = album.parents[3] / "ic"
    source.mkdir(exist_ok=True)
    result = invoke_cli(["album", "import", "-a", str(album), "-s", str(source)])
    return result.exit_code, " ".join(result.output.split())


@pytest.fixture
def album(tmp_path: Path) -> Path:
    """Two std sources to import, the second of which cannot be read."""
    # No face detection, which would need a real image and the model.
    gallery = make_gallery(tmp_path, faces_enabled=False)
    album = gallery / "albums/2024/2024-07-14 - Trip"
    write_file(album / "to-import-std-cam/orig/DSC_0001.JPG")
    write_file(album / _UNREADABLE)
    return album


def test_source_imported_before_the_failure_is_put_back(album: Path) -> None:
    before = tree_snapshot(album)
    (album / _UNREADABLE).chmod(0)

    exit_code, output = _import(album)

    (album / _UNREADABLE).chmod(0o644)
    assert exit_code == 1
    assert "stopped: Permission denied" in output
    assert "Nothing was imported" in output
    assert tree_snapshot(album) == before


def test_importing_again_once_fixed_imports_everything(album: Path) -> None:
    (album / _UNREADABLE).chmod(0)
    _import(album)
    (album / _UNREADABLE).chmod(0o644)

    exit_code, output = _import(album)

    assert exit_code == 0, output
    assert (album / "cam-img/DSC_0001.JPG").is_file()
    assert (album / "nelu-img/DSC_0002.JPG").is_file()
