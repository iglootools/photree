"""The themes that look for what was during an era, or outside it."""

import shutil
from pathlib import Path

import pytest

from photree.collection.check import (
    CollectionIssueCode,
    build_gallery_lookup,
    check_all_collections,
)
from photree.collection.refresh import refresh_collections
from photree.collection.refresh.result import CollectionRefreshErrorKind
from photree.collection.store.metadata import load_collection_metadata
from photree.foundation.ids import AlbumId
from tests.fakes import invoke_cli
from tests.testkit import (
    make_era,
    make_event,
    make_gallery,
    make_gallery_album,
    make_theme,
)


@pytest.fixture
def gallery(tmp_path: Path) -> Path:
    return make_gallery(tmp_path, faces_enabled=False)


@pytest.fixture
def era(gallery: Path) -> Path:
    return make_era(gallery, "Living in Lisbon", periods=["2019--2021"])


@pytest.fixture
def albums(gallery: Path) -> tuple[AlbumId, AlbumId]:
    """Return the ID of an album of the era, and of one of a later visit."""
    lived, visited = (
        make_gallery_album(gallery, name)[1]
        for name in ("2020-07-14 - Alfama", "2024-07-14 - Back in Alfama")
    )
    for name, album_id in (("Alfama", lived), ("Back in Alfama", visited)):
        make_event(
            gallery,
            f"{'2020' if album_id == lived else '2024'}-07-14 - {name}",
            albums=[album_id],
        )
    return lived, visited


def _run(theme: Path, *args: str) -> tuple[int, str]:
    result = invoke_cli(["collection", "metadata", "set", "-c", str(theme), *args])
    return result.exit_code, result.output


def _matched_events(theme: Path, gallery: Path) -> list[str]:
    metadata = load_collection_metadata(theme)
    assert metadata is not None
    assert metadata.matched is not None
    assert metadata.matched.albums == []
    return [
        path.parent.parent.name
        for path in sorted(gallery.glob("collections/events/*/*/.photree/*.yaml"))
        for event in [load_collection_metadata(path.parent.parent)]
        if event is not None and event.id in metadata.matched.collections
    ]


def _issues(gallery: Path) -> list[CollectionIssueCode]:
    results = check_all_collections(gallery, build_gallery_lookup(gallery))
    return [issue.code for r in results for issue in r.issues]


@pytest.fixture
def theme(gallery: Path, albums: tuple[AlbumId, AlbumId]) -> Path:
    for year in ("2020", "2024"):
        [event] = (gallery / "collections" / "events" / year).iterdir()
        assert _run(event, "--activity", "walk", "--no-gallery-refresh")[0] == 0
    assert len(albums) == 2
    return make_theme(gallery, "Lisbon", activities=["walk"])


def test_tells_the_visits_from_the_years_lived_there(
    gallery: Path,
    era: Path,
    theme: Path,
) -> None:
    code, output = _run(theme, "--exclude-era", str(era))

    assert code == 0, output
    assert "excluded eras: (none) -> collection_" in output
    assert _matched_events(theme, gallery) == ["2024-07-14 - Back in Alfama"]
    shown = invoke_cli(["collection", "show", "-c", str(theme)]).output
    assert "excluded eras: collection_" in shown

    code, output = _run(theme, "--unexclude-era", str(era), "--era", str(era))

    assert code == 0, output
    assert _matched_events(theme, gallery) == ["2020-07-14 - Alfama"]
    shown = invoke_cli(["collection", "show", "-c", str(theme)]).output
    assert "\n  eras: collection_" in shown
    assert _issues(gallery) == []

    code, output = _run(theme, "--remove-era", str(era))
    assert code == 0, output
    assert len(_matched_events(theme, gallery)) == 2


def test_an_era_alone_is_nothing_to_look_for(gallery: Path, era: Path) -> None:
    theme = make_theme(gallery, "Lisbon")

    code, output = _run(theme, "--remove-activity", "knitting", "--era", str(era))

    assert code == 2
    assert "--era and --exclude-era need" in output


def test_only_an_era_is_one(gallery: Path) -> None:
    theme = make_theme(gallery, "Lisbon")

    code, output = _run(theme, "--exclude-era", str(theme))

    assert code == 2
    assert "'Lisbon' is not an era" in output


def test_an_era_gone_stops_the_refresh(gallery: Path, era: Path, theme: Path) -> None:
    assert _run(theme, "--exclude-era", str(era))[0] == 0
    before = load_collection_metadata(theme)
    assert before is not None
    assert before.filter is not None

    shutil.rmtree(era)
    [error] = refresh_collections(gallery).errors

    assert error.kind is CollectionRefreshErrorKind.UNKNOWN_ERA
    assert (error.path, [error.name]) == (theme, before.filter.excluded_eras)
    assert _issues(gallery) == [CollectionIssueCode.UNKNOWN_ERA]
    assert load_collection_metadata(theme) == before
