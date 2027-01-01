"""The groups of people of a gallery: list them and check them."""

import csv
from io import StringIO
from pathlib import Path

import pytest

from photree.album.people.groups import people_groups_path
from photree.album.people.register import people_path
from photree.foundation.ids import PersonId
from photree.gallery.people.register import add_person, plan_person
from tests.fakes import invoke_cli
from tests.testkit import make_gallery, make_gallery_album, write_file


@pytest.fixture
def gallery(tmp_path: Path) -> Path:
    return make_gallery(tmp_path, faces_enabled=False)


@pytest.fixture
def people(gallery: Path) -> list[PersonId]:
    """Three people of the gallery."""
    plans = []
    for name in ("Ada Lind", "Bo", "Cy"):
        plans.append(plan := plan_person(gallery, name))
        add_person(gallery, plan)
    return [plan.person.id for plan in plans]


def _run(gallery: Path, *args: str) -> tuple[int, str]:
    result = invoke_cli(["gallery", *args, "-g", str(gallery)])
    return result.exit_code, result.output


def _write_groups(gallery: Path, *groups: str) -> None:
    write_file(
        people_groups_path(gallery),
        "\n".join(["groups:", *(f"- {{{g}}}" for g in groups), ""]),
    )


def _was_in(gallery: Path, name: str, people: list[PersonId]) -> None:
    album, _ = make_gallery_album(gallery, name)
    entries = "".join(f"- person: {p}\n" for p in people)
    write_file(people_path(album), f"people:\n{entries}")


class TestListPeopleGroups:
    @pytest.fixture(autouse=True)
    def _groups(self, gallery: Path, people: list[PersonId]) -> None:
        everyone = f"people: [{', '.join(people)}]"
        _write_groups(
            gallery,
            f"name: Paddlers, {everyone}",
            f"name: Neighbours, at-least: 2, {everyone}",
        )
        _was_in(gallery, "2024-07-14 - Lake", people)
        _was_in(gallery, "2024-07-15 - Peak", people[:2])
        _was_in(gallery, "2024-07-16 - Town", people[:1])

    def test_counts_the_albums_enough_of_them_were_in(self, gallery: Path) -> None:
        code, output = _run(gallery, "people", "group", "list")

        assert code == 0
        assert (
            "Paddlers  (3 people, at least 3 in 1 album(s))\n"
            "Neighbours  (3 people, at least 2 in 2 album(s))"
        ) in output

    def test_csv(self, gallery: Path) -> None:
        result = invoke_cli(
            ["gallery", "people", "group", "list", "-g", str(gallery), "-o", "csv"],
        )

        assert list(csv.DictReader(StringIO(result.stdout))) == [
            {"name": "Paddlers", "people": "3", "at-least": "3", "albums": "1"},
            {"name": "Neighbours", "people": "3", "at-least": "2", "albums": "2"},
        ]


def test_none_says_where_to_add_them(gallery: Path) -> None:
    code, output = _run(gallery, "people", "group", "list")

    assert code == 0
    assert "No groups." in output
    assert "gallery people group add" in output


class TestCheck:
    def test_accepts_the_people_of_the_gallery(
        self,
        gallery: Path,
        people: list[PersonId],
    ) -> None:
        _write_groups(gallery, f"name: Paddlers, people: [{', '.join(people)}]")

        assert "People:" not in _run(gallery, "check")[1]

    @pytest.mark.parametrize(
        ("groups", "problem"),
        [
            (["name: A, people: [IDS, person_gone]"], "names person_gone, whom"),
            (["name: A, people: [IDS], at-least: 4"], "fewer than its at-least"),
            (["name: A/B, people: [IDS]"], "cannot be the name of a directory"),
            (["name: A, people: [IDS]", "name: a, people: [IDS]"], "several groups"),
        ],
        ids=["unknown-person", "never-met", "bad-name", "same-name"],
    )
    def test_reports(
        self,
        gallery: Path,
        people: list[PersonId],
        groups: list[str],
        problem: str,
    ) -> None:
        ids = ", ".join(people)
        _write_groups(gallery, *(g.replace("IDS", ids) for g in groups))

        code, output = _run(gallery, "check")

        assert code == 1
        assert problem in " ".join(output.split())
