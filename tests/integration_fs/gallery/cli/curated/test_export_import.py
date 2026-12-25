from collections.abc import Sequence
from pathlib import Path

import pytest
from typer.testing import Result

from photree.common.journal import journaling
from photree.gallery import curated
from photree.gallery.curated import write_curated_changes
from tests.fakes import invoke_cli
from tests.testkit import make_gallery, make_gallery_album, make_journal, tree_snapshot

_LOCATION = Path(".photree/curated/location.yaml")
_NAME = "2024-06-15 - Trip"


def _curate(album_dir: Path, text: str, *, name: str = "location.yaml") -> Path:
    path = (album_dir / _LOCATION).with_name(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _run(command: str, copy: Path, gallery: Path, *flags: str) -> Result:
    args: Sequence[str] = [
        "gallery",
        "curated",
        command,
        str(copy),
        "-g",
        str(gallery),
        *flags,
    ]
    return invoke_cli(args)


@pytest.fixture
def gallery(tmp_path: Path) -> Path:
    return make_gallery(tmp_path)


@pytest.fixture
def album(gallery: Path) -> Path:
    return make_gallery_album(gallery, _NAME)[0]


@pytest.fixture
def copy(tmp_path: Path) -> Path:
    return tmp_path / "copy"


class TestExport:
    def test_copy_holds_curated_files_and_id_only(
        self,
        gallery: Path,
        album: Path,
        copy: Path,
    ) -> None:
        _curate(album, "# mine\nareas: []\n")
        _curate(album, "note", name="note.txt")
        make_gallery_album(gallery, "2024-06-16 - Not curated")

        result = _run("export", copy, gallery)

        assert result.exit_code == 0, result.output
        assert "Exported 2 curated file(s) of 1 album(s)" in result.output
        files = {p.relative_to(copy) for p in copy.rglob("*") if p.is_file()}
        exported = Path("albums/2024") / _NAME / ".photree"
        assert files == {
            exported / "album.yaml",
            exported / "curated/location.yaml",
            exported / "curated/note.txt",
        }
        assert (copy / "albums/2024" / _NAME / _LOCATION).read_text() == (
            "# mine\nareas: []\n"
        )

    def test_dry_run_writes_nothing(
        self,
        gallery: Path,
        album: Path,
        copy: Path,
    ) -> None:
        _curate(album, "a")

        result = _run("export", copy, gallery, "-n")

        assert result.exit_code == 0, result.output
        assert "[dry-run] Would export 1 curated file(s)" in result.output
        assert not copy.exists()

    def test_directory_that_holds_something_is_refused(
        self,
        gallery: Path,
        album: Path,
        copy: Path,
    ) -> None:
        _curate(album, "a")
        copy.mkdir()
        (copy / "mine.txt").write_text("keep")

        result = _run("export", copy, gallery)

        assert result.exit_code == 1
        assert [p.name for p in copy.iterdir()] == ["mine.txt"]

    def test_directory_in_the_gallery_is_refused(
        self,
        gallery: Path,
        album: Path,
    ) -> None:
        _curate(album, "a")

        result = _run("export", gallery / "albums" / "copy", gallery)

        assert result.exit_code == 1
        assert not (gallery / "albums" / "copy").exists()

    def test_gallery_with_no_curated_file_exports_nothing(
        self,
        gallery: Path,
        album: Path,
        copy: Path,
    ) -> None:
        result = _run("export", copy, gallery)

        assert result.exit_code == 0, result.output
        assert not copy.exists()
        assert album.is_dir()


class TestImport:
    def test_files_come_back_to_an_album_renamed_since(
        self,
        gallery: Path,
        album: Path,
        copy: Path,
    ) -> None:
        _curate(album, "a").write_bytes(b"\xff not text")
        _run("export", copy, gallery)
        (album / _LOCATION).unlink()
        renamed = album.rename(album.with_name("2024-06-15 - Renamed"))

        result = _run("import", copy, gallery)

        assert result.exit_code == 0, result.output
        assert "1 curated file(s) added, 0 replaced, 0 unchanged." in result.output
        assert (renamed / _LOCATION).read_bytes() == b"\xff not text"

    def test_file_only_the_gallery_has_is_kept(
        self,
        gallery: Path,
        album: Path,
        copy: Path,
    ) -> None:
        _curate(album, "a")
        _run("export", copy, gallery)
        note = _curate(album, "note", name="note.txt")

        result = _run("import", copy, gallery, "--overwrite")

        assert result.exit_code == 0, result.output
        assert "0 curated file(s) added, 0 replaced, 1 unchanged." in result.output
        assert note.read_text() == "note"

    def test_different_file_is_refused_with_nothing_written(
        self,
        gallery: Path,
        album: Path,
        copy: Path,
    ) -> None:
        other, _ = make_gallery_album(gallery, "2024-06-14 - Other")
        _curate(other, "other")
        _curate(album, "old")
        _run("export", copy, gallery)
        (other / _LOCATION).unlink()
        _curate(album, "edited in the gallery")

        for flags in ([], ["-n"]):
            result = _run("import", copy, gallery, *flags)

            assert result.exit_code == 1
            assert "--overwrite" in result.output
        assert not (other / _LOCATION).exists()
        assert (album / _LOCATION).read_text() == "edited in the gallery"

    def test_overwrite_replaces_a_different_file(
        self,
        gallery: Path,
        album: Path,
        copy: Path,
    ) -> None:
        _curate(album, "old")
        _run("export", copy, gallery)
        _curate(copy / "albums/2024" / _NAME, "new")

        dry = _run("import", copy, gallery, "--overwrite", "-n")
        assert dry.exit_code == 0, dry.output
        assert "1 would be replaced" in dry.output
        assert (album / _LOCATION).read_text() == "old"

        result = _run("import", copy, gallery, "--overwrite")
        assert result.exit_code == 0, result.output
        assert (album / _LOCATION).read_text() == "new"

    def test_every_directory_that_matches_no_album_is_reported(
        self,
        tmp_path: Path,
        gallery: Path,
        album: Path,
        copy: Path,
    ) -> None:
        _curate(album, "a")
        _run("export", copy, gallery)
        (album / _LOCATION).unlink()
        elsewhere = make_gallery(tmp_path / "elsewhere")
        unknown, _ = make_gallery_album(elsewhere, "2024-01-01 - Unknown")
        _curate(unknown, "a")
        unknown.rename(copy / "unknown")
        _curate(copy / "no-id", "a")

        result = _run("import", copy, gallery)

        assert result.exit_code == 1
        assert "unknown" in result.output
        assert "no-id" in result.output
        assert not (album / _LOCATION).exists()

    def test_two_directories_of_one_album_are_refused(
        self,
        gallery: Path,
        album: Path,
        copy: Path,
    ) -> None:
        _curate(album, "a")
        _run("export", copy, gallery)
        exported = copy / "albums/2024" / _NAME
        exported.copy(exported.with_name("twin"))

        result = _run("import", copy, gallery)

        assert result.exit_code == 1
        assert "twin" in result.output

    def test_failed_import_puts_every_file_back(
        self,
        tmp_path: Path,
        album: Path,
    ) -> None:
        _curate(album, "old")
        blocked = album / "blocked"
        blocked.write_text("a file, where a directory is needed")
        before = tree_snapshot(album)
        changes = [
            curated.CuratedChange(kind, path, b"new")
            for kind, path in (
                (curated.CuratedChangeKind.REPLACE, album / _LOCATION),
                (curated.CuratedChangeKind.ADD, blocked / "location.yaml"),
            )
        ]
        journal = make_journal(tmp_path / "journal")

        with journaling(journal), pytest.raises(OSError, match="blocked"):
            write_curated_changes(changes)
        assert (album / _LOCATION).read_text() == "new"
        journal.undo_to(0)

        assert tree_snapshot(album) == before
