"""The themes that look for a group of people."""

from pathlib import Path

import pytest

from photree.album.people.groups import people_groups_path
from photree.album.people.register import people_path
from photree.collection.check import (
    CollectionIssueCode,
    build_gallery_lookup,
    check_all_collections,
)
from photree.collection.refresh import refresh_collections
from photree.collection.refresh.result import CollectionRefreshErrorKind
from photree.collection.store.metadata import load_collection_metadata
from photree.foundation.ids import AlbumId
from photree.gallery.people.register import add_person, plan_person
from tests.fakes import invoke_cli
from tests.testkit import (
    make_gallery,
    make_gallery_album,
    make_theme,
    write_file,
)


@pytest.fixture
def gallery(tmp_path: Path) -> Path:
    """Return a gallery whose group "Paddlers" has Ada in it."""
    gallery = make_gallery(tmp_path, faces_enabled=False)
    plan = plan_person(gallery, "Ada Lind")
    add_person(gallery, plan)
    write_file(
        people_groups_path(gallery),
        f"groups:\n- name: Paddlers\n  at-least: 1\n  people: [{plan.person.id}]\n",
    )
    return gallery


@pytest.fixture
def dinner(gallery: Path) -> AlbumId:
    """Return the ID of the one dinner Ada was at."""
    people = people_groups_path(gallery).read_text().partition("people: [")[2]
    album, album_id = make_gallery_album(
        gallery,
        "2024-07-14 - Dinner",
        activities=["meal"],
    )
    write_file(people_path(album), f"people:\n- person: {people.partition(']')[0]}\n")
    make_gallery_album(gallery, "2024-07-15 - Lunch alone", activities=["meal"])
    return album_id


@pytest.fixture
def theme(gallery: Path) -> Path:
    return make_theme(gallery, "Paddling friends", activities=["meal"])


def _set(theme: Path, *args: str) -> tuple[int, str]:
    result = invoke_cli(["collection", "metadata", "set", "-c", str(theme), *args])
    return result.exit_code, result.output


def _issues(gallery: Path) -> list[CollectionIssueCode]:
    results = check_all_collections(gallery, build_gallery_lookup(gallery))
    return [issue.code for r in results for issue in r.issues]


def test_lists_what_someone_of_the_group_was_at(
    gallery: Path,
    dinner: AlbumId,
    theme: Path,
) -> None:
    code, output = _set(theme, "--group", "Paddlers")

    assert code == 0, output
    assert "groups: (none) -> Paddlers" in output
    metadata = load_collection_metadata(theme)
    assert metadata is not None
    assert metadata.matched is not None
    assert len(metadata.matched.albums + metadata.matched.collections) == 1
    shown = invoke_cli(["collection", "show", "-c", str(theme)]).output
    assert "groups: Paddlers" in shown
    assert "people of the groups at least: 1" in shown
    assert _issues(gallery) == []

    code, output = _set(theme, "--group-people-at-least", "2")

    assert code == 0, output
    assert "people of the groups at least: 1 -> 2" in output
    metadata = load_collection_metadata(theme)
    assert metadata is not None
    assert metadata.matched is not None
    assert dinner not in metadata.matched.albums

    # The number goes with the last group.
    code, output = _set(theme, "--remove-group", "Paddlers")
    assert code == 0, output
    assert "people of the groups at least: 2 -> 1" in output


def test_a_number_of_people_of_no_group_is_refused(theme: Path) -> None:
    code, output = _set(theme, "--group-people-at-least", "2")

    assert code == 2
    assert "--group" in output


def test_a_group_the_gallery_lacks_is_refused(theme: Path) -> None:
    code, output = _set(theme, "--group", "Padlers")

    assert code == 2
    assert "It has: Paddlers." in output


def test_a_group_gone_or_unreadable_stops_the_refresh(
    gallery: Path,
    theme: Path,
) -> None:
    assert _set(theme, "--group", "Paddlers")[0] == 0
    before = load_collection_metadata(theme)

    write_file(people_groups_path(gallery), "groups: []\n")
    [error] = refresh_collections(gallery).errors
    assert error.kind is CollectionRefreshErrorKind.UNKNOWN_GROUP
    assert (error.path, error.name) == (theme, "Paddlers")
    assert _issues(gallery) == [CollectionIssueCode.UNKNOWN_GROUP]

    write_file(people_groups_path(gallery), "groups: {")
    [error] = refresh_collections(gallery).errors
    assert error.kind is CollectionRefreshErrorKind.UNREADABLE_GROUPS
    assert _issues(gallery) == [CollectionIssueCode.INVALID_METADATA]
    assert load_collection_metadata(theme) == before
