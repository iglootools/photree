"""
The gallery refresh each command that changes albums ends with, end to end.

The refresh is the real one. JPEG files need no ``sips``, so the albums hold
JPEGs only, and their galleries have faces off.
"""

import csv
import shutil
from collections.abc import Sequence
from pathlib import Path

import cv2
import numpy as np
import pytest
import typer
from typer.core import TyperGroup

from photree.album import cli as album_cli
from photree.albums import cli as albums_cli
from photree.cli import main
from photree.cli.collections_update import plan_collections_update
from photree.cli.gallery_refresh import refresh_changed_albums, refresh_changed_gallery
from photree.clihelpers.runtime import Runtime
from photree.collection import cli as collection_cli
from photree.collections import cli as collections_cli
from photree.common.sysdeps import SystemDependency
from photree.foundation.linking import LinkMode
from photree.gallery import cli as gallery_cli
from tests.fakes import fake_runtime, invoke_cli
from tests.testkit import make_gallery, mark_album, write_file

_CHANGES_NO_ALBUM = {"export", "import-check"}
"""Commands with a ``--dry-run`` that write outside the albums, if at all."""

_GALLERY_OWN = {"init", "refresh", "cluster-faces"}
"""
``gallery`` commands that change no album's content.

A refresh after ``cluster-faces --threshold`` would cluster again at the
threshold of ``gallery.yaml``.
"""


@pytest.fixture
def gallery(tmp_path: Path) -> Path:
    return make_gallery(tmp_path, faces_enabled=False)


def _album(gallery: Path, name: str, *stems: str) -> Path:
    """Create a std album of the gallery holding one JPEG per stem, not refreshed."""
    album = gallery / "albums" / name[:4] / name
    for stem in stems:
        write_file(album / "std-cam" / "orig-img" / f"{stem}.jpg", f"data-{stem}")
    mark_album(album)
    return album


def _shown(gallery: Path) -> set[str]:
    """Return the albums ``browsable/`` shows by year."""
    return {p.name for p in gallery.glob("browsable/public/albums/by-year/*/*")}


def _run(*args: str | Path) -> str:
    result = invoke_cli([str(a) for a in args])
    assert result.exit_code == 0, result.output
    return result.output


class TestEveryCommandHasTheOption:
    @pytest.mark.parametrize(
        "app",
        [
            album_cli.app,
            albums_cli.app,
            gallery_cli.app,
            collection_cli.app,
            collections_cli.app,
        ],
    )
    def test_each_command_that_changes_albums(self, app: typer.Typer) -> None:
        group = typer.main.get_command(app)
        assert isinstance(group, TyperGroup)

        options = {
            name: {o for p in command.params for o in (*p.opts, *p.secondary_opts)}
            for name, command in group.commands.items()
        }

        missing = {
            name
            for name, opts in options.items()
            if "--dry-run" in opts and "--no-gallery-refresh" not in opts
        }
        own = _GALLERY_OWN if app is gallery_cli.app else set()
        assert missing <= _CHANGES_NO_ALBUM | own


class TestMain:
    def test_gives_commands_the_real_gallery_ports(self) -> None:
        given: list[Runtime] = []

        main(run=lambda *, obj: given.append(obj))

        assert [r.refresh_gallery for r in given] == [refresh_changed_gallery]
        assert [r.refresh_albums for r in given] == [refresh_changed_albums]
        assert [r.plan_collections_update for r in given] == [plan_collections_update]


class TestCommands:
    def test_album_import(self, gallery: Path) -> None:
        album = gallery / "albums/2024/2024-07-14 - Trip - Lake"
        write_file(album / "to-import-std-cam/orig/a.jpg")

        _run("album", "import", "-a", album, "-f")

        assert _shown(gallery) == {album.name}
        assert (gallery / "collections/2024/2024-07-14 - Trip").is_dir()

    def test_albums_import_refreshes_once(self, gallery: Path, tmp_path: Path) -> None:
        names = {"2024-07-14 - Lake", "2024-07-15 - Peak"}
        for name in names:
            write_file(gallery / "albums/2024" / name / "to-import-std-cam/orig/a.jpg")

        output = _run("albums", "import", "-d", gallery, "-s", tmp_path, "-f")

        assert _shown(gallery) == names
        assert output.count("Refreshing the gallery") == 1

    def test_rm_media_and_mv_media(self, gallery: Path) -> None:
        lake = _album(gallery, "2024-07-14 - Lake", "a", "b", "c")
        peak = _album(gallery, "2024-07-15 - Peak", "z")
        _run("albums", "refresh", "-d", gallery / "albums")

        _run("album", "rm-media", "-a", lake, "cam-jpg/a.jpg")
        _run("album", "mv-media", "-s", lake, "-d", peak, "cam-jpg/b.jpg")

        assert {p.name for p in (lake / "cam-jpg").iterdir()} == {"c.jpg"}
        assert {p.name for p in (peak / "cam-jpg").iterdir()} == {"b.jpg", "z.jpg"}
        assert _shown(gallery) == {lake.name, peak.name}

    @pytest.mark.parametrize("group", [["album"], ["albums"]])
    def test_new_id_keeps_the_implicit_collection_whole(
        self,
        gallery: Path,
        group: Sequence[str],
    ) -> None:
        album = _album(gallery, "2024-07-14 - Trip - Lake", "a")
        _run("album", "refresh", "-a", album)

        output = _run(*group, "fix", "-a", album, "--new-id")

        assert "updated: 2024-07-14 - Trip" in output

    def test_fix_that_finds_nothing_leaves_the_gallery_alone(
        self,
        gallery: Path,
    ) -> None:
        album = _album(gallery, "2024-07-14 - Lake", "a")

        for group in ("album", "albums"):
            output = _run(group, "fix", "-a", album, "--id", "--rm-orphan")
            assert "Refreshing the gallery" not in output
        assert not (gallery / "browsable").exists()

    @pytest.mark.parametrize("group", ["albums", "gallery"])
    def test_rename_from_csv(self, gallery: Path, tmp_path: Path, group: str) -> None:
        album = _album(gallery, "2024-07-14 - Lake", "a")
        _run("album", "refresh", "-a", album)
        listing = tmp_path / "albums.csv"
        _run("albums", "list", "-d", gallery / "albums", "-o", "csv", "-f", listing)
        with listing.open(encoding="utf-8", newline="") as f:
            rows = [{**row, "title": "Peak"} for row in csv.DictReader(f)]
        with listing.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

        scope = ("-g", gallery) if group == "gallery" else ("-d", gallery / "albums")
        _run(group, "rename-from-csv", listing, *scope)

        assert not album.exists()
        assert _shown(gallery) == {"2024-07-14 - Peak"}

    def test_gallery_fix_refreshes_only_the_albums_that_changed(
        self,
        gallery: Path,
    ) -> None:
        lake = _album(gallery, "2024-07-14 - Lake", "a", "b")
        peak = _album(gallery, "2024-07-15 - Peak", "z")
        _run("albums", "refresh", "-d", gallery / "albums", "--no-gallery-refresh")
        (lake / "cam-jpg/a.jpg").unlink()

        output = _run("gallery", "fix", "-g", gallery, "--rm-upstream")

        assert not (lake / "std-cam/orig-img/a.jpg").exists()
        assert "1 album(s) refreshed" in output
        assert _shown(gallery) == {lake.name, peak.name}

    def test_gallery_fix_ios(self, gallery: Path) -> None:
        album = gallery / "albums/2024/2024-07-14 - Lake"
        write_file(album / "ios-main/orig-img/IMG_0001.JPG")
        write_file(album / "ios-main/orig-img/IMG_0002.AAE")
        mark_album(album)

        _run("gallery", "fix-ios", "-g", gallery, "--rm-orphan-sidecar")

        assert (album / "main-jpg").is_dir()
        assert _shown(gallery) == {album.name}

    def test_gallery_import_builds_collections_and_browsable(
        self,
        gallery: Path,
        tmp_path: Path,
    ) -> None:
        source = tmp_path / "incoming" / "2024-07-14 - Trip - Lake"
        write_file(source / "std-cam/orig-img/a.jpg")

        _run("gallery", "import", "-a", source, "-g", gallery)

        assert _shown(gallery) == {source.name}
        assert (gallery / "collections/2024/2024-07-14 - Trip").is_dir()

    @pytest.mark.skipif(
        shutil.which("exiftool") is None,
        reason="exiftool not installed",
    )
    @pytest.mark.parametrize("link_mode", [LinkMode.HARDLINK, LinkMode.COPY])
    def test_fix_exif_reaches_every_view(
        self,
        tmp_path: Path,
        link_mode: LinkMode,
    ) -> None:
        """A refresh compares names, so it would keep the JPEG of the old date."""
        gallery = make_gallery(tmp_path, link_mode=link_mode, faces_enabled=False)
        album = _album(gallery, "2024-07-14 - Lake", "a")
        original = album / "std-cam/orig-img/a.jpg"
        cv2.imwrite(str(original), np.zeros((8, 8, 3), dtype=np.uint8))
        _run("album", "refresh", "-a", album)

        _run("album", "fix-exif", "--set-date-time", "2024-07-14T10:00:00", original)

        views = [album / "cam-img/a.jpg", album / "cam-jpg/a.jpg"]
        assert [v.read_bytes() == original.read_bytes() for v in views] == [True, True]

    def test_no_gallery_refresh(self, gallery: Path) -> None:
        album = _album(gallery, "2024-07-14 - Lake", "a")

        output = _run("album", "refresh", "-a", album, "--no-gallery-refresh")

        assert "Gallery not refreshed." in output
        assert not (gallery / "browsable").exists()


class TestCollectionCommands:
    def _dir(self, gallery: Path, name: str) -> Path:
        directory = gallery / "collections" / "2024" / name
        directory.mkdir(parents=True)
        return directory

    def _shown_albums(self, gallery: Path, name: str) -> set[str]:
        return {
            p.name
            for p in gallery.glob(
                f"browsable/public/collections/by-year/*/{name}/albums/*",
            )
        }

    def test_init_fills_a_smart_collection(self, gallery: Path) -> None:
        lake = _album(gallery, "2024-07-14 - Lake", "a")
        _run("album", "refresh", "-a", lake)
        best = self._dir(gallery, "2024 - Best")

        _run("collection", "init", "-c", best, "--members", "smart")

        assert self._shown_albums(gallery, best.name) == {lake.name}

    def test_init_leaves_an_implicit_collection_for_later(self, gallery: Path) -> None:
        """A refresh would delete it: no album series matches it yet."""
        trip = self._dir(gallery, "2024-07-14 - Trip")

        output = _run(
            *("collection", "init", "-c", trip),
            *("--members", "smart", "--lifecycle", "implicit"),
        )

        assert "Gallery not refreshed." in output
        assert (trip / ".photree/collection.yaml").is_file()

    @pytest.mark.parametrize("group", ["collection", "collections"])
    def test_import(self, gallery: Path, group: str) -> None:
        lake = _album(gallery, "2024-07-14 - Lake", "a")
        _run("album", "refresh", "-a", lake)
        best = self._dir(gallery, "2024 - Best")
        _run("collection", "init", "-c", best, "--no-gallery-refresh")
        write_file(best / "to-import.csv", f"entry,date\n{lake.name},\n")

        _run(group, "import", "-c", best, "-g", gallery)

        assert self._shown_albums(gallery, best.name) == {lake.name}

    def test_batch_import_refreshes_beside_a_failure(self, gallery: Path) -> None:
        lake = _album(gallery, "2024-07-14 - Lake", "a")
        _run("album", "refresh", "-a", lake)
        good, bad = self._dir(gallery, "2024 - Good"), self._dir(gallery, "2024 - Bad")
        for directory, entry in ((good, lake.name), (bad, "2024-01-01 - Nowhere")):
            _run("collection", "init", "-c", directory, "--no-gallery-refresh")
            write_file(directory / "to-import.csv", f"entry,date\n{entry},\n")

        result = invoke_cli(["collections", "import", "-g", str(gallery)])

        assert result.exit_code == 1
        assert "1 collection(s) imported, 0 skipped, 1 failed." in result.output
        assert self._shown_albums(gallery, good.name) == {lake.name}


class TestFailures:
    def test_unrelated_problem_is_told_apart_from_the_command(
        self,
        gallery: Path,
    ) -> None:
        album = _album(gallery, "2024-07-14 - Lake", "a", "b")
        _album(gallery, "2023-01-01 - One", "x")
        _album(gallery, "2023-01-01 - Two", "y")

        result = invoke_cli(["album", "rm-media", "-a", str(album), "orig-img/a.jpg"])
        assert result.exit_code == 1  # not a directory of the album: refused
        assert "gallery refresh" not in result.output

        result = invoke_cli(
            ["album", "rm-media", "-a", str(album), "std-cam/orig-img/a.jpg"],
        )

        assert result.exit_code == 1
        assert "Done. Removed" in result.output
        assert "date collision on 2023-01-01" in result.output
        assert "only the gallery refresh failed" in result.output
        assert not (album / "std-cam/orig-img/a.jpg").exists()

    def test_corrupt_metadata_of_another_album_is_reported_not_raised(
        self,
        gallery: Path,
    ) -> None:
        album = _album(gallery, "2024-07-14 - Lake", "a")
        other = _album(gallery, "2024-07-15 - Peak", "b")
        write_file(other / ".photree/album.yaml", "id: [")

        result = invoke_cli(["album", "refresh", "-a", str(album)])

        assert result.exit_code == 1
        assert "album refresh complete" in result.output
        assert "only the gallery refresh failed" in result.output

    def test_missing_program_stops_before_any_change(self, gallery: Path) -> None:
        album = _album(gallery, "2024-07-14 - Lake", "a", "b")
        args = ["album", "rm-media", "-a", str(album), "std-cam/orig-img/a.jpg"]
        runtime = fake_runtime(SystemDependency.EXIFTOOL)

        result = invoke_cli(args, runtime=runtime)

        assert result.exit_code == 1
        assert (album / "std-cam/orig-img/a.jpg").exists()
        skipped = invoke_cli([*args, "--no-gallery-refresh"], runtime=runtime)
        assert skipped.exit_code == 0, skipped.output
        assert not (album / "std-cam/orig-img/a.jpg").exists()

    def test_retry_command_repeats_the_option(self, gallery: Path) -> None:
        album = _album(gallery, "2024-07-14 - Lake", "a")
        write_file(album / ".photree/album.yaml", "id: [")

        result = invoke_cli(
            ["albums", "fix", "-a", str(album), "--id", "--no-gallery-refresh"],
        )

        assert result.exit_code == 1
        assert "--id --no-gallery-refresh" in " ".join(result.output.split())
