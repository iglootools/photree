"""An image the image engine does not support, from refresh to check and fix."""

from pathlib import Path

import pytest

from photree.album.derived.faces.protocol import (
    UnsupportedFaceImage,
    UnsupportedFaceImages,
)
from photree.album.derived.faces.refresh import (
    FaceSourceRefreshResult,
    refresh_face_data,
)
from photree.album.derived.faces.store import (
    load_face_state,
    load_unsupported_images,
    save_unsupported_images,
)
from photree.album.derived.jpeg import ConvertFile
from photree.album.derived.unsupported import find_unsupported_images
from photree.album.fix import RmUpstreamRebuildNeededError, run_fix
from photree.album.id import generate_album_id
from photree.album.refresh import plan_album_refresh, refresh_album_derived_data
from photree.album.store.media_source import DEFAULT_MEDIA_SOURCE, MediaKey
from photree.album.store.metadata import save_album_metadata
from photree.album.store.needs_rebuild import find_dirs_to_rebuild
from photree.album.store.protocol import AlbumMetadata
from photree.foundation.linking import LinkMode
from photree.imageengine.engine import ImageEngineError
from photree.imageengine.engines import local_image_engine
from tests.fakes import (
    FakeExifTool,
    FakeFaceDetector,
    copy_convert_single,
    fake_make_thumbnail,
    invoke_cli,
    refusing_convert,
)
from tests.testkit import file_names, write_file

_THIS_ENGINE = local_image_engine().identity
_OTHER_ENGINE = "an older engine"
_ORIG = "ios-main/orig-img"


@pytest.fixture
def album(tmp_path: Path) -> Path:
    """Two images, one of which the tests' converters refuse."""
    album = tmp_path / "2024-07-14 - Hiking"
    save_album_metadata(album, AlbumMetadata(id=generate_album_id()))
    write_file(album / _ORIG / "IMG_0001.HEIC", "first")
    write_file(album / _ORIG / "IMG_0002.DNG", "second")
    return album


def _refresh(album: Path, convert_file: ConvertFile, *, force: bool = False) -> bool:
    return refresh_album_derived_data(
        album,
        link_mode=LinkMode.HARDLINK,
        exiftool=FakeExifTool({}),
        convert_file=convert_file,
        force_jpeg=force,
    ).success


def _refuse(engine: str = _THIS_ENGINE) -> ConvertFile:
    return refusing_convert("IMG_0002.DNG", engine=engine)


def _jpeg_is_due(album: Path) -> bool:
    return bool(plan_album_refresh(album, link_mode=LinkMode.HARDLINK).jpeg)


class TestRefresh:
    def test_succeeds_and_records_the_image(self, album: Path) -> None:
        assert _refresh(album, _refuse())

        assert file_names(album / "main-jpg") == {"IMG_0001.jpg"}
        (image,) = find_unsupported_images(album)
        assert (image.directory, image.file_name) == ("main-jpg", "IMG_0002.DNG")
        assert image.engine == _THIS_ENGINE
        assert find_dirs_to_rebuild(album) == ()

    def test_keeps_the_jpeg_another_machine_made(self, album: Path) -> None:
        _refresh(album, copy_convert_single)

        assert _refresh(album, _refuse(), force=True)

        kept = album / "main-jpg" / "IMG_0002.jpg"
        assert kept.read_text(encoding="utf-8") == "second"

    def test_is_not_tried_again_by_the_same_engine(self, album: Path) -> None:
        _refresh(album, _refuse())

        assert not _jpeg_is_due(album)

    def test_is_tried_again_by_another_engine(self, album: Path) -> None:
        _refresh(album, _refuse(_OTHER_ENGINE))
        assert _jpeg_is_due(album)

        _refresh(album, copy_convert_single)

        assert file_names(album / "main-jpg") == {"IMG_0001.jpg", "IMG_0002.jpg"}
        assert find_unsupported_images(album) == ()

    def test_jpeg_missing_for_another_reason_is_made_again(self, album: Path) -> None:
        _refresh(album, _refuse())
        (album / "main-jpg" / "IMG_0001.jpg").unlink()

        assert _jpeg_is_due(album)

    def test_failure_beside_it_has_the_directory_rebuilt(self, album: Path) -> None:
        def convert(src: Path, dst_dir: Path, /) -> Path | None:
            if src.name == "IMG_0001.HEIC":
                raise ImageEngineError(path=src, detail="damaged")
            return _refuse()(src, dst_dir)

        assert not _refresh(album, convert)

        assert find_dirs_to_rebuild(album) == ("main-jpg",)


def test_unreadable_record_has_the_directory_rebuilt(album: Path) -> None:
    _refresh(album, _refuse())
    write_file(album / ".photree/needs-rebuild/main-jpg", "engine: [")

    assert find_dirs_to_rebuild(album) == ("main-jpg",)
    assert _jpeg_is_due(album)


def test_rm_upstream_does_not_take_it_for_a_deletion(album: Path) -> None:
    _refresh(album, _refuse())

    with pytest.raises(RmUpstreamRebuildNeededError) as error:
        run_fix(album, rm_upstream_flag=True, force=True)

    assert error.value.unsupported == ("main-jpg",)
    assert file_names(album / _ORIG) == {"IMG_0001.HEIC", "IMG_0002.DNG"}


class TestCli:
    def test_check_warns(self, album: Path) -> None:
        _refresh(album, _refuse())
        check = ["album", "check", "-a", str(album), "--no-check-exif-date-match"]

        warned, failed = (
            invoke_cli(check),
            invoke_cli([*check, "--fatal-warnings"]),
        )

        assert warned.exit_code == 0, warned.output
        assert "main-jpg: IMG_0002.DNG" in warned.output
        assert failed.exit_code == 1
        assert "unsupported: IMG_0002.DNG" in failed.output

    def test_albums_check_names_the_warning(self, album: Path) -> None:
        _refresh(album, _refuse())

        result = invoke_cli(
            ["albums", "check", "-d", str(album.parent), "--no-check-exif-date-match"],
        )

        assert result.exit_code == 0, result.output
        assert "unsupported images" in " ".join(result.output.split())

    def test_fix_says_what_to_do(self, album: Path) -> None:
        _refresh(album, _refuse())

        result = invoke_cli(["album", "fix", "-a", str(album), "--rm-upstream"])

        assert result.exit_code == 1
        assert "does not support" in " ".join(result.output.split())


class TestFaces:
    @staticmethod
    def _detect(album: Path, *unsupported: str) -> FaceSourceRefreshResult:
        ((_, result),) = refresh_face_data(
            album,
            analyzer_factory=FakeFaceDetector,
            make_thumbnail=fake_make_thumbnail(unsupported=frozenset(unsupported)),
        ).by_media_source
        return result

    def test_image_is_recorded_and_not_a_failure(self, album: Path) -> None:
        result = self._detect(album, "0002")

        assert result.failures == ()
        assert result.unsupported == ("IMG_0002.DNG",)
        state = load_face_state(album, DEFAULT_MEDIA_SOURCE)
        assert state is not None
        assert set(state.processed_keys) == {"0001"}
        (image,) = find_unsupported_images(album)
        assert (image.directory, image.file_name) == ("main", "IMG_0002.DNG")

    def test_is_not_tried_again_by_the_same_engine(self, album: Path) -> None:
        self._detect(album, "0002")

        result = self._detect(album)  # one that would succeed

        assert result.processed == 0
        assert result.unsupported == ("IMG_0002.DNG",)

    def test_is_tried_again_once_it_changed(self, album: Path) -> None:
        self._detect(album, "0002")
        write_file(album / _ORIG / "IMG_0002.DNG", "edited")
        (album / _ORIG / "IMG_0002.DNG").touch()

        assert self._detect(album).processed == 1
        assert load_unsupported_images(album, DEFAULT_MEDIA_SOURCE) is None

    def test_is_tried_again_by_another_engine(self, album: Path) -> None:
        self._detect(album, "0002")
        save_unsupported_images(
            album,
            DEFAULT_MEDIA_SOURCE,
            UnsupportedFaceImages(
                engine=_OTHER_ENGINE,
                images={
                    MediaKey("0002"): UnsupportedFaceImage(
                        mtime=(album / _ORIG / "IMG_0002.DNG").stat().st_mtime,
                        file_name="IMG_0002.DNG",
                    ),
                },
            ),
        )

        assert self._detect(album).processed == 1

    def test_record_goes_with_the_image(self, album: Path) -> None:
        self._detect(album, "0002")
        (album / _ORIG / "IMG_0002.DNG").unlink()

        self._detect(album)

        assert find_unsupported_images(album) == ()
