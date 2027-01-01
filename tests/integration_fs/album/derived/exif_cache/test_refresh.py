from datetime import datetime
from pathlib import Path

import pytest
import yaml

from photree.album.check.exif_date import check_exif_date_match, try_read_from_cache
from photree.album.derived.exif_cache.protocol import (
    EXIF_CACHE_VERSION,
    ExifCache,
    ExifCacheEntry,
)
from photree.album.derived.exif_cache.refresh import (
    ExifCacheSourceResult,
    refresh_exif_cache,
)
from photree.album.derived.exif_cache.store import (
    cache_path,
    load_exif_cache,
    save_exif_cache,
)
from photree.album.derived.exif_cache.summary import load_capture_summary
from photree.album.store.media_source import DEFAULT_MEDIA_SOURCE, MAIN_MEDIA_SOURCE
from photree.common.exif import POSITION_TAGS
from photree.common.sysdeps import MissingSystemDependencyError
from photree.foundation.metadata_io import InvalidMetadataError
from tests.fakes import fake_which
from tests.testkit import write_file


class _FakeExifTool:
    """Stands in for ExifToolHelper: one fixed timestamp and position per file."""

    def __init__(
        self,
        timestamp: str,
        position: tuple[float, float] | None = None,
    ) -> None:
        self.timestamp = timestamp
        self.position = position

    def get_tags(self, files: list[str], tags: list[str]) -> list[dict[str, object]]:  # noqa: ARG002 - ExifTagReader's signature
        position = (
            dict(zip(POSITION_TAGS, self.position, strict=True))
            if self.position is not None
            else {}
        )
        return [{"EXIF:DateTimeOriginal": self.timestamp, **position} for _ in files]


def _cached_positions(album: Path) -> set[tuple[float | None, float | None]]:
    cache = load_exif_cache(album, DEFAULT_MEDIA_SOURCE)
    assert cache is not None
    return {(e.latitude, e.longitude) for e in cache.files.values()}


def _album_with_same_stem_photo_and_video(album: Path) -> None:
    ms = MAIN_MEDIA_SOURCE
    write_file(album / ms.orig_img_dir / "clip.HEIC")
    write_file(album / ms.orig_vid_dir / "clip.MOV")
    write_file(album / ms.jpg_dir / "clip.jpg")
    write_file(album / ms.vid_dir / "clip.MOV")


class TestExifCachePaths:
    def test_same_stem_photo_and_video_do_not_collide(self, tmp_path: Path) -> None:
        _album_with_same_stem_photo_and_video(tmp_path)

        refresh_exif_cache(
            tmp_path,
            exiftool=_FakeExifTool("2024:07:14 10:00:00"),
        )

        cache = load_exif_cache(tmp_path, DEFAULT_MEDIA_SOURCE)
        assert cache is not None
        assert cache.is_current
        assert {e.file_name for e in cache.files.values()} == {
            "main-jpg/clip.jpg",
            "main-vid/clip.MOV",
        }

    def test_mismatching_video_reported_under_its_own_dir(self, tmp_path: Path) -> None:
        _album_with_same_stem_photo_and_video(tmp_path)
        refresh_exif_cache(
            tmp_path,
            exiftool=_FakeExifTool("2023:01:01 10:00:00"),
        )

        check = check_exif_date_match(tmp_path, "2024-07-14")

        assert check is not None
        assert {m.file_name for m in check.mismatches} == {
            "main-jpg/clip.jpg",
            "main-vid/clip.MOV",
        }

    def test_old_cache_layout_is_rebuilt(self, tmp_path: Path) -> None:
        _album_with_same_stem_photo_and_video(tmp_path)
        old = cache_path(tmp_path, DEFAULT_MEDIA_SOURCE)
        old.parent.mkdir(parents=True)
        old.write_text(
            yaml.safe_dump(
                {
                    "files": {
                        "clip": {
                            "mtime": 0.0,
                            "file-name": "clip.MOV",
                            "timestamp": None,
                        },
                    },
                },
            ),
            encoding="utf-8",
        )

        refresh_exif_cache(
            tmp_path,
            exiftool=_FakeExifTool("2024:07:14 10:00:00"),
        )

        cache = load_exif_cache(tmp_path, DEFAULT_MEDIA_SOURCE)
        assert cache is not None
        assert cache.version == EXIF_CACHE_VERSION
        assert "clip" not in cache.files
        assert set(cache.files) == {"main-jpg/clip", "main-vid/clip"}

    def test_cached_offset_timestamps_are_naive_wall_clock(
        self,
        tmp_path: Path,
    ) -> None:
        # A cache mixing an offset timestamp (CreationDate) with a naive one
        # must compare like a fresh exiftool read: wall-clock, offset dropped.
        _album_with_same_stem_photo_and_video(tmp_path)
        save_exif_cache(
            tmp_path,
            DEFAULT_MEDIA_SOURCE,
            ExifCache(
                version=EXIF_CACHE_VERSION,
                files={
                    "main-jpg/clip": ExifCacheEntry(
                        mtime=0.0,
                        file_name="main-jpg/clip.jpg",
                        timestamp="2024-07-14T10:00:00",
                    ),
                    "main-vid/clip": ExifCacheEntry(
                        mtime=0.0,
                        file_name="main-vid/clip.MOV",
                        timestamp="2024-07-14T23:30:00-06:00",
                    ),
                },
            ),
        )

        cached = try_read_from_cache(tmp_path)
        check = check_exif_date_match(tmp_path, "2024-07-14")

        assert cached is not None
        assert all(ts.tzinfo is None for _, ts in cached)
        assert datetime(2024, 7, 14, 23, 30) in {ts for _, ts in cached}
        assert check is not None
        assert check.mismatches == ()


class TestExifCachePositions:
    def test_refresh_caches_each_file_position(self, tmp_path: Path) -> None:
        _album_with_same_stem_photo_and_video(tmp_path)

        refresh_exif_cache(
            tmp_path,
            exiftool=_FakeExifTool("2024:07:14 10:00:00", (51.3, -116.2)),
        )

        assert _cached_positions(tmp_path) == {(51.3, -116.2)}

    def test_cache_written_before_positions_is_rebuilt(self, tmp_path: Path) -> None:
        _album_with_same_stem_photo_and_video(tmp_path)
        exiftool = _FakeExifTool("2024:07:14 10:00:00", (51.3, -116.2))
        refresh_exif_cache(tmp_path, exiftool=_FakeExifTool("2024:07:14 10:00:00"))
        cache = load_exif_cache(tmp_path, DEFAULT_MEDIA_SOURCE)
        assert cache is not None
        save_exif_cache(
            tmp_path,
            DEFAULT_MEDIA_SOURCE,
            ExifCache(version=2, files=cache.files),
        )
        assert load_capture_summary(tmp_path) is None

        refresh_exif_cache(tmp_path, exiftool=exiftool)

        assert _cached_positions(tmp_path) == {(51.3, -116.2)}
        assert load_capture_summary(tmp_path) is not None


class TestCorruptExifCache:
    def test_corrupt_exif_cache_raises_as_derived(self, tmp_path: Path) -> None:
        write_file(cache_path(tmp_path, DEFAULT_MEDIA_SOURCE), "")
        with pytest.raises(InvalidMetadataError) as exc_info:
            load_exif_cache(tmp_path, DEFAULT_MEDIA_SOURCE)
        assert exc_info.value.derived

    def test_forced_refresh_replaces_corrupt_exif_cache(self, tmp_path: Path) -> None:
        _album_with_same_stem_photo_and_video(tmp_path)
        write_file(cache_path(tmp_path, DEFAULT_MEDIA_SOURCE), "files: [unterminated")

        refresh_exif_cache(
            tmp_path,
            exiftool=_FakeExifTool("2024:07:14 10:00:00"),
            force=True,
        )

        cache = load_exif_cache(tmp_path, DEFAULT_MEDIA_SOURCE)
        assert cache is not None
        assert set(cache.files) == {"main-jpg/clip", "main-vid/clip"}

    def test_forced_refresh_replaces_corrupt_empty_source_cache(
        self,
        tmp_path: Path,
    ) -> None:
        write_file(tmp_path / "ios-main/orig-img/IMG_0001.HEIC")
        write_file(cache_path(tmp_path, DEFAULT_MEDIA_SOURCE), "")

        refresh_exif_cache(tmp_path, exiftool=_FakeExifTool("unused"), force=True)

        cache = load_exif_cache(tmp_path, DEFAULT_MEDIA_SOURCE)
        assert cache is not None
        assert cache.files == {}


class TestExifToolDiscovery:
    def test_missing_exiftool_is_looked_up_with_the_callers_which(
        self,
        tmp_path: Path,
    ) -> None:
        # The installed exiftool must not be found: only the injected which
        # decides, so the refresh stops on a missing tool.
        _album_with_same_stem_photo_and_video(tmp_path)

        with pytest.raises(MissingSystemDependencyError):
            refresh_exif_cache(tmp_path, which=fake_which())

        assert load_exif_cache(tmp_path, DEFAULT_MEDIA_SOURCE) is None


class TestExifCachePruning:
    def test_deleted_file_is_pruned(self, tmp_path: Path) -> None:
        _album_with_same_stem_photo_and_video(tmp_path)
        exiftool = _FakeExifTool("2024:07:14 10:00:00")
        refresh_exif_cache(tmp_path, exiftool=exiftool)
        (tmp_path / MAIN_MEDIA_SOURCE.vid_dir / "clip.MOV").unlink()

        result = refresh_exif_cache(tmp_path, exiftool=exiftool)

        assert result.by_media_source == (
            ("main", ExifCacheSourceResult(cached=1, refreshed=0, pruned=1)),
        )
        cache = load_exif_cache(tmp_path, DEFAULT_MEDIA_SOURCE)
        assert cache is not None
        assert set(cache.files) == {"main-jpg/clip"}
