import os
from pathlib import Path

import pytest

from photree.album.id import generate_album_id
from photree.album.stats import (
    UnparseableAlbumNameError,
    albums_stats_from_album_stats,
    compute_album_stats,
    compute_media_source_stats,
    extract_year,
)
from photree.album.stats.aggregate import merge_format_stats, merge_size_stats
from photree.album.stats.models import AlbumStats, FormatStats, SizeStats
from photree.album.stats.scan import (
    categorize_size_stats,
    count_unique_pictures,
    count_unique_videos,
    list_file_infos,
    storage_owners,
)
from photree.album.store.media_source import (
    MAIN_MEDIA_SOURCE,
    MediaSourceType,
    std_media_source,
)
from photree.album.store.metadata import save_album_metadata
from photree.album.store.protocol import AlbumMetadata
from photree.foundation.layout import PHOTREE_DIR
from tests.testkit import write_file


def _make_album(album: Path) -> None:
    """Create the .photree marker and album.yaml for album detection."""
    (album / PHOTREE_DIR).mkdir(parents=True, exist_ok=True)
    save_album_metadata(album, AlbumMetadata(id=generate_album_id()))


def _setup_ios_album(album: Path) -> None:
    _make_album(album)

    ms = MAIN_MEDIA_SOURCE
    write_file(album / ms.orig_img_dir / "IMG_0001.HEIC", "a" * 100)
    write_file(album / ms.orig_img_dir / "IMG_0001.AAE", "b" * 20)
    write_file(album / ms.orig_img_dir / "IMG_0002.PNG", "c" * 80)

    write_file(album / ms.edit_img_dir / "IMG_E0001.HEIC", "d" * 110)
    write_file(album / ms.edit_img_dir / "IMG_O0001.AAE", "e" * 25)

    # main-img: hardlinks to archive originals/edits
    (album / ms.img_dir).mkdir(parents=True, exist_ok=True)
    os.link(
        album / ms.edit_img_dir / "IMG_E0001.HEIC",
        album / ms.img_dir / "IMG_E0001.HEIC",
    )
    os.link(
        album / ms.orig_img_dir / "IMG_0002.PNG",
        album / ms.img_dir / "IMG_0002.PNG",
    )

    write_file(album / ms.orig_vid_dir / "IMG_0003.MOV", "f" * 500)
    (album / ms.edit_vid_dir).mkdir(parents=True, exist_ok=True)
    (album / ms.vid_dir).mkdir(parents=True, exist_ok=True)
    os.link(
        album / ms.orig_vid_dir / "IMG_0003.MOV",
        album / ms.vid_dir / "IMG_0003.MOV",
    )

    write_file(album / ms.jpg_dir / "IMG_E0001.jpg", "g" * 60)
    write_file(album / ms.jpg_dir / "IMG_0002.PNG", "c" * 80)


class TestCategorizeSizeStats:
    def test_categorizes_by_type(self, tmp_path: Path) -> None:
        write_file(tmp_path / "a.heic", "x" * 50)
        write_file(tmp_path / "b.mov", "y" * 100)
        write_file(tmp_path / "c.aae", "z" * 10)
        infos = list_file_infos(tmp_path)
        stats = categorize_size_stats(infos, storage_owners(infos))
        assert stats.images.file_count == 1
        assert stats.images.apparent_bytes == 50
        assert stats.videos.file_count == 1
        assert stats.videos.apparent_bytes == 100
        assert stats.sidecars.file_count == 1
        assert stats.sidecars.apparent_bytes == 10

    def test_hardlink_counts_on_disk_for_its_first_directory(
        self,
        tmp_path: Path,
    ) -> None:
        write_file(tmp_path / "a" / "x.heic", "x" * 50)
        (tmp_path / "b").mkdir()
        os.link(tmp_path / "a" / "x.heic", tmp_path / "b" / "x.heic")

        a = list_file_infos(tmp_path / "a")
        b = list_file_infos(tmp_path / "b")
        owners = storage_owners([*a, *b])

        assert categorize_size_stats(a, owners).images.on_disk_bytes == 50
        assert categorize_size_stats(b, owners).images.on_disk_bytes == 0
        assert categorize_size_stats(b, owners).images.apparent_bytes == 50


class TestUniqueMediaCounting:
    def test_unique_pictures_ios_with_archive(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        ms = MAIN_MEDIA_SOURCE
        write_file(album / ms.orig_img_dir / "IMG_0001.HEIC")
        write_file(album / ms.orig_img_dir / "IMG_0002.HEIC")
        write_file(album / ms.orig_img_dir / "IMG_0002.AAE")  # sidecar, not a picture
        assert count_unique_pictures(album, ms, has_archive=True) == 2

    def test_unique_pictures_std_without_archive(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        ms = std_media_source("nelu")
        write_file(album / ms.img_dir / "photo1.heic")
        write_file(album / ms.img_dir / "photo2.jpg")
        write_file(album / ms.img_dir / "photo2.aae")  # not IMG_EXTENSIONS
        assert count_unique_pictures(album, ms, has_archive=False) == 2

    def test_unique_pictures_std_with_archive(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        ms = std_media_source("nelu")
        write_file(album / ms.orig_img_dir / "photo1.heic")
        write_file(album / ms.orig_img_dir / "photo2.jpg")
        write_file(album / ms.orig_img_dir / "photo2.aae")  # not IMG_EXTENSIONS
        assert count_unique_pictures(album, ms, has_archive=True) == 2

    def test_unique_videos_ios_with_archive(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        ms = MAIN_MEDIA_SOURCE
        write_file(album / ms.orig_vid_dir / "IMG_0001.MOV")
        write_file(album / ms.orig_vid_dir / "IMG_0002.MOV")
        assert count_unique_videos(album, ms, has_archive=True) == 2

    def test_unique_videos_std_without_archive(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        ms = std_media_source("nelu")
        write_file(album / ms.vid_dir / "clip1.mov")
        assert count_unique_videos(album, ms, has_archive=False) == 1

    def test_unique_videos_std_with_archive(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        ms = std_media_source("nelu")
        write_file(album / ms.orig_vid_dir / "clip1.mov")
        write_file(album / ms.orig_vid_dir / "clip2.mov")
        assert count_unique_videos(album, ms, has_archive=True) == 2


class TestExtractYear:
    def test_full_date(self) -> None:
        assert extract_year("2024-07-14 - Title") == "2024"

    def test_month_precision(self) -> None:
        assert extract_year("2024-07 - Title") == "2024"

    def test_year_precision(self) -> None:
        assert extract_year("2024 - Title") == "2024"

    def test_date_range(self) -> None:
        assert extract_year("2024-07-14--2025-01-01 - Title") == "2024"

    def test_unparseable(self) -> None:
        assert extract_year("not a valid name") is None


class TestMergeSizeStats:
    def test_sums_fields(self) -> None:
        a = SizeStats(file_count=2, apparent_bytes=100, on_disk_bytes=80)
        b = SizeStats(file_count=3, apparent_bytes=200, on_disk_bytes=150)
        result = merge_size_stats([a, b])
        assert result == SizeStats(file_count=5, apparent_bytes=300, on_disk_bytes=230)

    def test_empty(self) -> None:
        result = merge_size_stats([])
        assert result == SizeStats(0, 0, 0)


class TestMergeFormatStats:
    def test_groups_by_extension(self) -> None:
        g1 = (FormatStats(".heic", 2, 100, 0, 0, 0),)
        g2 = (
            FormatStats(".heic", 3, 150, 0, 0, 0),
            FormatStats(".mov", 1, 200, 0, 0, 0),
        )
        result = merge_format_stats([g1, g2])
        fmt_dict = {fs.extension: fs for fs in result}
        assert fmt_dict[".heic"].file_count == 5
        assert fmt_dict[".heic"].apparent_bytes == 250
        assert fmt_dict[".mov"].file_count == 1

    def test_sorted_by_bytes_desc(self) -> None:
        g = (
            FormatStats(".aae", 10, 50, 0, 0, 0),
            FormatStats(".heic", 2, 500, 0, 0, 0),
        )
        result = merge_format_stats([g])
        assert result[0].extension == ".heic"
        assert result[1].extension == ".aae"


class TestComputeMediaSourceStats:
    def test_ios_source(self, tmp_path: Path) -> None:
        album = tmp_path / "2024-07-14 - Test"
        _setup_ios_album(album)
        ms = MAIN_MEDIA_SOURCE
        (result,) = compute_media_source_stats(album, [ms])

        assert result.name == "main"
        assert result.media_source_type == MediaSourceType.IOS
        assert result.unique_pictures == 2  # IMG_0001, IMG_0002
        assert result.unique_videos == 1  # IMG_0003

        # Archive: orig-img (3 files) + edit-img (2 files) + orig-vid (1) + edit-vid (0)
        assert result.archive.file_count == 6
        # Derived: jpg dir (2 files)
        assert result.derived.file_count == 2
        # Original/browsable: img (2) + vid (1)
        assert result.original.file_count == 3

        # On-disk should be less than apparent due to hardlinks
        assert result.total.on_disk_bytes < result.total.apparent_bytes

        # RoleBreakdown: images in archive should include HEIC+PNG from orig/edit
        assert result.images.archive.file_count > 0
        assert result.images.derived.file_count == 2  # IMG_E0001.jpg + IMG_0002.PNG

    def test_std_source_without_archive(self, tmp_path: Path) -> None:
        album = tmp_path / "2024-07-14 - Test"
        _make_album(album)
        ms = std_media_source("nelu")
        write_file(album / ms.img_dir / "photo1.heic", "x" * 100)
        write_file(album / ms.img_dir / "photo2.jpg", "y" * 80)
        write_file(album / ms.vid_dir / "clip1.mov", "z" * 500)
        write_file(album / ms.jpg_dir / "photo1.jpg", "w" * 60)
        write_file(album / ms.jpg_dir / "photo2.jpg", "y" * 80)

        (result,) = compute_media_source_stats(album, [ms])

        assert result.media_source_type == MediaSourceType.STD
        assert result.unique_pictures == 2
        assert result.unique_videos == 1
        assert result.archive == SizeStats(0, 0, 0)  # no archive dir on disk
        assert result.original.file_count == 3  # 2 images + 1 video
        assert result.derived.file_count == 2  # 2 JPEGs

    def test_std_source_with_archive(self, tmp_path: Path) -> None:
        album = tmp_path / "2024-07-14 - Test"
        _make_album(album)
        ms = std_media_source("nelu")

        # Archive directories (std-nelu/)
        write_file(album / ms.orig_img_dir / "photo1.heic", "a" * 100)
        write_file(album / ms.orig_img_dir / "photo2.jpg", "b" * 80)
        (album / ms.edit_img_dir).mkdir(parents=True, exist_ok=True)
        write_file(album / ms.orig_vid_dir / "clip1.mov", "c" * 500)
        (album / ms.edit_vid_dir).mkdir(parents=True, exist_ok=True)

        # Browsable directories (hardlinks to archive)
        (album / ms.img_dir).mkdir(parents=True, exist_ok=True)
        os.link(
            album / ms.orig_img_dir / "photo1.heic",
            album / ms.img_dir / "photo1.heic",
        )
        os.link(
            album / ms.orig_img_dir / "photo2.jpg",
            album / ms.img_dir / "photo2.jpg",
        )
        (album / ms.vid_dir).mkdir(parents=True, exist_ok=True)
        os.link(
            album / ms.orig_vid_dir / "clip1.mov",
            album / ms.vid_dir / "clip1.mov",
        )
        write_file(album / ms.jpg_dir / "photo1.jpg", "d" * 60)
        write_file(album / ms.jpg_dir / "photo2.jpg", "e" * 50)

        (result,) = compute_media_source_stats(album, [ms])

        assert result.media_source_type == MediaSourceType.STD
        assert result.unique_pictures == 2  # from orig-img
        assert result.unique_videos == 1  # from orig-vid
        assert result.archive.file_count == 3  # 2 original images + 1 original video
        assert result.original.file_count == 3  # 2 images + 1 video
        assert result.derived.file_count == 2  # 2 JPEGs
        # On-disk should be less than apparent due to hardlinks
        assert result.total.on_disk_bytes < result.total.apparent_bytes

    def test_missing_optional_dirs(self, tmp_path: Path) -> None:
        """IOS source with no edit dirs should not fail."""
        album = tmp_path / "2024-07-14 - Test"
        _make_album(album)
        ms = MAIN_MEDIA_SOURCE
        write_file(album / ms.orig_img_dir / "IMG_0001.HEIC", "x" * 50)
        (album / ms.img_dir).mkdir(parents=True, exist_ok=True)
        (album / ms.vid_dir).mkdir(parents=True, exist_ok=True)
        (album / ms.jpg_dir).mkdir(parents=True, exist_ok=True)

        (result,) = compute_media_source_stats(album, [ms])
        assert result.unique_pictures == 1
        assert result.archive.file_count == 1

    def test_hardlink_between_sources_counts_for_the_first(
        self,
        tmp_path: Path,
    ) -> None:
        album = tmp_path / "2024-07-14 - Test"
        first, second = std_media_source("nelu"), std_media_source("sami")
        write_file(album / first.img_dir / "photo.heic", "x" * 50)
        (album / second.img_dir).mkdir(parents=True)
        os.link(
            album / first.img_dir / "photo.heic",
            album / second.img_dir / "photo.heic",
        )

        stats = compute_media_source_stats(album, [first, second])

        assert [s.total.on_disk_bytes for s in stats] == [50, 0]
        assert [s.total.apparent_bytes for s in stats] == [50, 50]


class TestComputeAlbumStats:
    def test_single_ios_source(self, tmp_path: Path) -> None:
        album = tmp_path / "2024-07-14 - Hiking"
        _setup_ios_album(album)
        result = compute_album_stats(album)

        assert result.album_name == "2024-07-14 - Hiking"
        assert result.album_year == "2024"
        assert len(result.by_media_source) == 1
        assert result.aggregate.media_source_count == 1
        assert result.aggregate.unique_pictures == 2
        assert result.aggregate.unique_videos == 1

    def test_mixed_ios_and_std(self, tmp_path: Path) -> None:
        album = tmp_path / "2024-07-14 - Party"
        _setup_ios_album(album)
        # Add a std media source (archive + browsable dirs)
        ms = std_media_source("nelu")
        write_file(album / ms.orig_img_dir / "photo1.heic", "x" * 100)
        write_file(album / ms.img_dir / "photo1.heic", "x" * 100)
        write_file(album / ms.jpg_dir / "photo1.jpg", "y" * 60)

        result = compute_album_stats(album)
        assert len(result.by_media_source) == 2
        assert result.aggregate.media_source_count == 2

        by_type = {
            t.media_source_type: t for t in result.aggregate.by_media_source_type
        }
        assert by_type[MediaSourceType.IOS].source_count == 1
        assert by_type[MediaSourceType.STD].source_count == 1
        # Each type carries its own sizes, not the album-wide totals.
        assert (
            by_type[MediaSourceType.IOS].total.apparent_bytes
            + by_type[MediaSourceType.STD].total.apparent_bytes
            == result.aggregate.total.apparent_bytes
        )
        assert (
            by_type[MediaSourceType.STD].total.apparent_bytes
            < result.aggregate.total.apparent_bytes
        )

        # 2 iOS pictures + 1 std picture
        assert result.aggregate.unique_pictures == 3

    def test_unparseable_name_raises(self, tmp_path: Path) -> None:
        album = tmp_path / "bad name"
        _make_album(album)
        ms = MAIN_MEDIA_SOURCE
        write_file(album / ms.orig_img_dir / "IMG_0001.HEIC", "x")
        (album / ms.img_dir).mkdir(parents=True, exist_ok=True)
        (album / ms.vid_dir).mkdir(parents=True, exist_ok=True)
        (album / ms.jpg_dir).mkdir(parents=True, exist_ok=True)

        with pytest.raises(UnparseableAlbumNameError) as excinfo:
            compute_album_stats(album)

        assert excinfo.value.album_dir == album

    def test_on_disk_less_than_apparent_for_hardlinks(self, tmp_path: Path) -> None:
        album = tmp_path / "2024-07-14 - Optimized"
        _setup_ios_album(album)
        result = compute_album_stats(album)
        assert (
            result.aggregate.total.on_disk_bytes < result.aggregate.total.apparent_bytes
        )


class TestGalleryStats:
    def _make_simple_album(
        self,
        tmp_path: Path,
        name: str,
        img_size: int = 100,
    ) -> AlbumStats:
        album = tmp_path / name
        _make_album(album)
        ms = MAIN_MEDIA_SOURCE
        write_file(album / ms.orig_img_dir / "IMG_0001.HEIC", "x" * img_size)
        write_file(album / ms.orig_img_dir / "IMG_0001.AAE", "a" * 10)
        (album / ms.edit_img_dir).mkdir(parents=True, exist_ok=True)
        (album / ms.img_dir).mkdir(parents=True, exist_ok=True)
        os.link(
            album / ms.orig_img_dir / "IMG_0001.HEIC",
            album / ms.img_dir / "IMG_0001.HEIC",
        )
        (album / ms.vid_dir).mkdir(parents=True, exist_ok=True)
        (album / ms.orig_vid_dir).mkdir(parents=True, exist_ok=True)
        (album / ms.jpg_dir).mkdir(parents=True, exist_ok=True)
        write_file(album / ms.jpg_dir / "IMG_0001.jpg", "j" * 50)
        return compute_album_stats(album)

    def test_aggregation(self, tmp_path: Path) -> None:
        a1 = self._make_simple_album(tmp_path, "2024-07-14 - Album One")
        a2 = self._make_simple_album(tmp_path, "2024-08-01 - Album Two", img_size=200)
        result = albums_stats_from_album_stats([a1, a2])

        assert result.album_count == 2
        assert result.aggregate.unique_pictures == 2  # 1 per album
        assert result.aggregate.media_source_count == 2

    def test_year_breakdown(self, tmp_path: Path) -> None:
        a1 = self._make_simple_album(tmp_path, "2024-07-14 - Summer")
        a2 = self._make_simple_album(tmp_path, "2024-08-01 - Late Summer")
        a3 = self._make_simple_album(tmp_path, "2025-01-10 - Winter")
        result = albums_stats_from_album_stats([a1, a2, a3])

        assert len(result.by_year) == 2
        year_dict = {ys.year: ys for ys in result.by_year}
        assert year_dict["2024"].album_count == 2
        assert year_dict["2025"].album_count == 1

    def test_unique_media_source_names(self, tmp_path: Path) -> None:
        # Album 1: main (ios)
        a1 = self._make_simple_album(tmp_path, "2024-07-14 - A")

        # Album 2: main (ios) + nelu (std)
        album2 = tmp_path / "2024-07-15 - B"
        _make_album(album2)
        ms_main = MAIN_MEDIA_SOURCE
        write_file(album2 / ms_main.orig_img_dir / "IMG_0001.HEIC", "x" * 50)
        (album2 / ms_main.edit_img_dir).mkdir(parents=True, exist_ok=True)
        (album2 / ms_main.img_dir).mkdir(parents=True, exist_ok=True)
        os.link(
            album2 / ms_main.orig_img_dir / "IMG_0001.HEIC",
            album2 / ms_main.img_dir / "IMG_0001.HEIC",
        )
        (album2 / ms_main.vid_dir).mkdir(parents=True, exist_ok=True)
        (album2 / ms_main.orig_vid_dir).mkdir(parents=True, exist_ok=True)
        (album2 / ms_main.jpg_dir).mkdir(parents=True, exist_ok=True)
        ms_nelu = std_media_source("nelu")
        write_file(album2 / ms_nelu.orig_img_dir / "photo1.heic", "n" * 30)
        write_file(album2 / ms_nelu.img_dir / "photo1.heic", "n" * 30)
        (album2 / ms_nelu.jpg_dir).mkdir(parents=True, exist_ok=True)
        a2 = compute_album_stats(album2)

        result = albums_stats_from_album_stats([a1, a2])
        assert set(result.unique_media_source_names) == {"main", "nelu"}

    def test_empty_gallery(self) -> None:
        result = albums_stats_from_album_stats([])
        assert result.album_count == 0
        assert result.aggregate.total.file_count == 0
        assert result.by_year == ()
