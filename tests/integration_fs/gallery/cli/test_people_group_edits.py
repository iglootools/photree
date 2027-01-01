"""Add a group of people to a gallery, and change who is in it."""

from pathlib import Path

import pytest

from photree.album.people.groups import load_people_groups, people_groups_path
from photree.foundation.ids import PersonId
from photree.gallery.people.register import add_person, plan_person
from tests.fakes import invoke_cli
from tests.testkit import make_gallery, write_file

type Ids = dict[str, PersonId]


@pytest.fixture
def gallery(tmp_path: Path) -> Path:
    return make_gallery(tmp_path, faces_enabled=False)


@pytest.fixture
def ids(gallery: Path) -> Ids:
    """Four people of the gallery."""
    found = {}
    for name, nicknames in {"Ada": [], "Bo": ["Bobo"], "Cy": [], "Di": []}.items():
        plan = plan_person(gallery, name, nicknames)
        add_person(gallery, plan)
        found[name] = plan.person.id
    return found


def _run(gallery: Path, *args: str) -> tuple[int, str]:
    result = invoke_cli(["gallery", "people", "group", *args, "-g", str(gallery)])
    return result.exit_code, " ".join(result.output.split())


def _text(gallery: Path) -> str:
    return people_groups_path(gallery).read_text(encoding="utf-8")


def _write(gallery: Path, text: str) -> None:
    write_file(people_groups_path(gallery), text)


def _paddlers(ids: Ids) -> str:
    """Return a file whose first group has comments, and another after it."""
    return f"""# My groups.
groups:
- name: Paddlers
  at-least: 2
  people:
  - {ids["Ada"]}  # Ada, since 2019
  - {ids["Bo"]}
  - {ids["Cy"]}  # Cy
# From the old flat.
- name: Neighbours
  at-least: 1
  people:
  - {ids["Di"]}
"""


class TestAdd:
    def test_writes_the_first_group(self, gallery: Path, ids: Ids) -> None:
        code, output = _run(gallery, "add", "Paddlers", "ada", "BOBO", ids["Cy"])

        assert code == 0, output
        assert "Added the group Paddlers: Ada, Bo, Cy." in output
        assert _text(gallery) == (
            'groups:\n- name: "Paddlers"\n  people:\n'
            f"  - {ids['Ada']}  # Ada\n  - {ids['Bo']}  # Bo\n  - {ids['Cy']}  # Cy\n"
        )

    @pytest.mark.parametrize("indent", ["", "  "])
    def test_goes_after_the_others(
        self,
        gallery: Path,
        ids: Ids,
        indent: str,
    ) -> None:
        before = (
            f"# Mine\ngroups:\n{indent}- name: A\n{indent}  at-least: 1\n"
            f"{indent}  people: [{ids['Ada']}]"
        )
        _write(gallery, before)

        code, output = _run(gallery, "add", "B", "Bo", "Cy", "--at-least", "2")

        assert code == 0, output
        assert _text(gallery).startswith(f"{before}\n")
        assert [(g.name, g.at_least) for g in load_people_groups(gallery)] == [
            ("A", 1),
            ("B", 2),
        ]

    def test_fills_an_empty_list(self, gallery: Path, ids: Ids) -> None:
        _write(gallery, "# Mine\ngroups: []  # for now\n")

        code, output = _run(gallery, "add", "A", "Ada", "Bo", "Cy")

        assert code == 0, output
        assert _text(gallery).startswith("# Mine\ngroups:  # for now\n- name: ")
        assert [g.people for g in load_people_groups(gallery)] == [
            frozenset([ids["Ada"], ids["Bo"], ids["Cy"]]),
        ]

    def test_dry_run_writes_nothing(self, gallery: Path, ids: Ids) -> None:
        assert ids

        code, output = _run(gallery, "add", "A", "Ada", "Bo", "Cy", "--dry-run")

        assert code == 0
        assert "Would add the group A" in output
        assert not people_groups_path(gallery).exists()

    @pytest.mark.parametrize(
        ("args", "problem"),
        [
            (["paddlers", "Ada"], 'There is a group "Paddlers" already'),
            (["New", "Ada", "Zed"], 'called "Zed"'),
            (["New", "Ada", "Ada"], "would have 1 people"),
        ],
        ids=["known-group", "unknown-person", "too-small"],
    )
    def test_refuses(
        self,
        gallery: Path,
        ids: Ids,
        args: list[str],
        problem: str,
    ) -> None:
        _write(gallery, _paddlers(ids))

        code, output = _run(gallery, "add", *args)

        assert code == 1
        assert problem in output
        assert _text(gallery) == _paddlers(ids)

    def test_refuses_a_name_no_directory_can_have(
        self,
        gallery: Path,
        ids: Ids,
    ) -> None:
        assert ids
        assert _run(gallery, "add", "A/B", "Ada")[0] == 2

    def test_a_nickname_of_two_people_asks_for_the_id(
        self,
        gallery: Path,
        ids: Ids,
    ) -> None:
        people = people_groups_path(gallery).with_name("people.yaml")
        write_file(
            people,
            "people:\n"
            f"- {{id: {ids['Ada']}, name: Ada, nicknames: [Dee]}}\n"
            f"- {{id: {ids['Di']}, name: Di, nicknames: [Dee]}}\n",
        )

        code, output = _run(gallery, "add", "A", "Dee")

        assert code == 1
        assert f"Ada ({ids['Ada']}), Di ({ids['Di']})" in output


class TestAddPeople:
    def test_goes_after_the_others_of_the_group(
        self,
        gallery: Path,
        ids: Ids,
    ) -> None:
        _write(gallery, _paddlers(ids))

        code, output = _run(gallery, "add-people", "paddlers", "Di", "Ada")

        assert code == 0, output
        assert "Added Di to Paddlers, which has 4 people." in output
        assert _text(gallery) == _paddlers(ids).replace(
            "  # Cy\n",
            f"  # Cy\n  - {ids['Di']}  # Di\n",
        )

    def test_nobody_new_changes_nothing(self, gallery: Path, ids: Ids) -> None:
        _write(gallery, _paddlers(ids))

        code, output = _run(gallery, "add-people", "Paddlers", "Ada")

        assert code == 0
        assert "has them already" in output
        assert _text(gallery) == _paddlers(ids)

    def test_refuses_an_unknown_group(self, gallery: Path, ids: Ids) -> None:
        _write(gallery, _paddlers(ids))

        code, output = _run(gallery, "add-people", "Climbers", "Ada")

        assert code == 1
        assert 'There is no group "Climbers"' in output

    def test_refuses_people_on_one_line(self, gallery: Path, ids: Ids) -> None:
        before = f"groups:\n- {{name: A, at-least: 1, people: [{ids['Ada']}]}}\n"
        _write(gallery, before)

        code, output = _run(gallery, "add-people", "A", "Bo")

        assert code == 1
        assert "Edit it by hand" in output
        assert _text(gallery) == before


class TestRemovePeople:
    def test_removes_only_their_lines(self, gallery: Path, ids: Ids) -> None:
        _write(gallery, _paddlers(ids))

        code, output = _run(gallery, "remove-people", "Paddlers", "Bo", "Di")

        assert code == 0, output
        assert "Removed Bo from Paddlers, which has 2 people." in output
        assert _text(gallery) == _paddlers(ids).replace(f"  - {ids['Bo']}\n", "")

    def test_refuses_to_leave_fewer_than_its_albums_need(
        self,
        gallery: Path,
        ids: Ids,
    ) -> None:
        _write(gallery, _paddlers(ids))

        code, output = _run(gallery, "remove-people", "Paddlers", "Bo", "Cy")

        assert code == 1
        assert "would have 1 people" in output
        assert _text(gallery) == _paddlers(ids)

    def test_someone_not_in_it_changes_nothing(self, gallery: Path, ids: Ids) -> None:
        _write(gallery, _paddlers(ids))

        code, output = _run(gallery, "remove-people", "Paddlers", "Di", "--dry-run")

        assert code == 0
        assert "has none of them" in output
