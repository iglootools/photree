"""Tests for the gallery refresh that follows an album command."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

import pytest
import typer

from photree.clihelpers.gallery_refresh import (
    AlbumState,
    GalleryRefresh,
    managed_gallery_of,
)
from photree.clihelpers.runtime import GalleryRefreshRequest, Runtime
from photree.common.sysdeps import SystemDependency
from tests.fakes import ALL_DEPS_RUNTIME, fake_runtime
from tests.testkit import (
    make_album,
    make_gallery,
    make_gallery_album,
    make_gallery_collection,
)


@dataclass(frozen=True)
class _RecordingRefresh:
    """A ``refresh_gallery`` port that records its requests; *failing* ones fail."""

    failing: Sequence[Path] = ()
    requests: list[GalleryRefreshRequest] = field(default_factory=list)

    def __call__(self, _runtime: Runtime, request: GalleryRefreshRequest) -> bool:
        self.requests.append(request)
        return request.gallery_dir not in self.failing


def _runtime(port: _RecordingRefresh) -> Runtime:
    return replace(ALL_DEPS_RUNTIME, refresh_gallery=port)


class TestManagedGalleryOf:
    def test_album_under_albums_is_managed(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        album, _ = make_gallery_album(gallery, "2024-07-14 - Hiking")

        assert managed_gallery_of(album) == gallery.resolve()

    def test_collection_under_collections_is_managed(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        collection, _ = make_gallery_collection(gallery, "2024 - Best")

        assert managed_gallery_of(collection) == gallery.resolve()

    def test_album_elsewhere_in_the_gallery_is_not(self, tmp_path: Path) -> None:
        album, _ = make_album(make_gallery(tmp_path) / "inbox", "2024-07-14 - Hiking")

        assert managed_gallery_of(album) is None

    def test_album_outside_any_gallery_is_not(self, tmp_path: Path) -> None:
        album, _ = make_album(tmp_path, "2024-07-14 - Hiking")

        assert managed_gallery_of(album) is None

    def test_relative_album_from_inside_it(
        self,
        tmp_path: Path,
        chdir: Callable[[Path], None],
    ) -> None:
        gallery = make_gallery(tmp_path)
        album, _ = make_gallery_album(gallery, "2024-07-14 - Hiking")
        chdir(album)

        assert managed_gallery_of(Path()) == gallery.resolve()


class TestRun:
    def test_refreshes_each_gallery_once(self, tmp_path: Path) -> None:
        one = make_gallery(tmp_path / "one")
        two = make_gallery(tmp_path / "two")
        a, _ = make_gallery_album(one, "2024-07-14 - A")
        b, _ = make_gallery_album(two, "2024-07-14 - B")
        c, _ = make_gallery_album(one, "2024-07-15 - C")
        outside, _ = make_album(tmp_path, "2024-07-14 - Out")
        # The first fails: the second must be refreshed all the same.
        port = _RecordingRefresh(failing=[one.resolve()])
        refresh = GalleryRefresh(
            _runtime(port),
            enabled=True,
            dry_run=False,
            leaves=AlbumState.STALE,
        )

        assert not refresh.run([a, b, outside, c])
        assert port.requests == [
            GalleryRefreshRequest(one.resolve(), albums=(a, c)),
            GalleryRefreshRequest(two.resolve(), albums=(b,)),
        ]

    def test_names_no_album_the_command_refreshed_itself(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        album, _ = make_gallery_album(gallery, "2024-07-14 - A")
        port = _RecordingRefresh()

        assert GalleryRefresh(_runtime(port), enabled=True, dry_run=False).run([album])
        assert port.requests == [GalleryRefreshRequest(gallery.resolve())]

    @pytest.mark.parametrize(
        ("enabled", "dry_run", "said"),
        [
            (False, False, "Gallery not refreshed. When done, run 'photree gallery"),
            (True, True, "[dry-run] Would refresh the gallery"),
            (False, True, ""),
        ],
    )
    def test_refreshes_nothing_when_disabled_or_dry_run(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        *,
        enabled: bool,
        dry_run: bool,
        said: str,
    ) -> None:
        album, _ = make_gallery_album(make_gallery(tmp_path), "2024-07-14 - A")
        port = _RecordingRefresh()

        assert GalleryRefresh(_runtime(port), enabled=enabled, dry_run=dry_run).run(
            [album],
        )
        assert port.requests == []
        out = capsys.readouterr().out
        assert said in out
        assert bool(said) == bool(out)

    def test_failure_exits_1_and_says_the_albums_changed(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        gallery = make_gallery(tmp_path)
        album, _ = make_gallery_album(gallery, "2024-07-14 - A")
        port = _RecordingRefresh(failing=[gallery.resolve()])

        with pytest.raises(typer.Exit) as raised:
            GalleryRefresh(_runtime(port), enabled=True, dry_run=False).finish(
                [album],
            )

        assert raised.value.exit_code == 1
        err = capsys.readouterr().err
        assert "The changes above were made" in err
        assert "photree gallery refresh --gallery-dir" in err

    def test_rebuild_by_hand_names_the_album(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A plain ``gallery refresh`` would keep the JPEGs of the old files."""
        album, _ = make_gallery_album(make_gallery(tmp_path), "2024-07-14 - A")

        GalleryRefresh(
            _runtime(_RecordingRefresh()),
            enabled=False,
            dry_run=False,
            leaves=AlbumState.REWRITTEN,
        ).run([album])

        assert (
            f"'photree album refresh --refresh-browsable --album-dir \"{album}\"'"
            in capsys.readouterr().out
        )


class TestDeps:
    def test_required_only_to_refresh_an_album_of_a_gallery(
        self,
        tmp_path: Path,
    ) -> None:
        inside, _ = make_gallery_album(make_gallery(tmp_path), "2024-07-14 - A")
        outside, _ = make_album(tmp_path, "2024-07-14 - Out")
        needed = GalleryRefresh(
            ALL_DEPS_RUNTIME,
            enabled=True,
            dry_run=False,
            leaves=AlbumState.STALE,
        )

        assert set(needed.deps([outside, inside])) == set(SystemDependency)
        assert needed.deps([outside]) == ()
        everywhere = replace(needed, outside_gallery=True)
        assert set(everywhere.deps([outside])) == set(SystemDependency)
        assert replace(needed, enabled=False).deps([inside]) == ()
        assert replace(needed, dry_run=True).deps([inside]) == ()
        assert replace(needed, leaves=AlbumState.FRESH).deps([inside]) == ()

    def test_missing_program_exits_before_any_change(self, tmp_path: Path) -> None:
        album, _ = make_gallery_album(make_gallery(tmp_path), "2024-07-14 - A")

        with pytest.raises(typer.Exit) as raised:
            GalleryRefresh.prepare(
                fake_runtime(),
                [album],
                enabled=True,
                dry_run=False,
                leaves=AlbumState.STALE,
            )

        assert raised.value.exit_code == 1
