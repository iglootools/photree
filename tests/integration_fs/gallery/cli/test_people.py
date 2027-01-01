"""The people of a gallery: add them, list them, and check who was where."""

import csv
from io import StringIO
from pathlib import Path

import pytest

from photree.album.people.register import people_path
from tests.fakes import invoke_cli
from tests.testkit import make_gallery, make_gallery_album, tree_snapshot, write_file


@pytest.fixture
def gallery(tmp_path: Path) -> Path:
    return make_gallery(tmp_path, faces_enabled=False)


def _run(gallery: Path, command: str, *args: str) -> tuple[int, str]:
    result = invoke_cli(["gallery", command, *args, "-g", str(gallery)])
    return result.exit_code, result.output


def _add(gallery: Path, name: str, *args: str) -> str:
    code, output = _run(gallery, "people", "add", name, *args)
    assert code == 0, output
    return output.split()[0]


def _was_in(album: Path, *people: str) -> None:
    write_file(
        people_path(album),
        "\n".join(["people:", *(f"- person: {p}\n  basis: x" for p in people), ""]),
    )


class TestAddPerson:
    def test_gives_an_id_and_keeps_the_lines_of_the_file(self, gallery: Path) -> None:
        path = people_path(gallery)
        ada = _add(gallery, "Ada Lind", "--nickname", "Addie")
        write_file(path, f"# Mine\n{path.read_text(encoding='utf-8')}  # a friend\n")

        zoe = _add(gallery, "Zoé Roy")

        assert path.read_text(encoding="utf-8") == (
            f'# Mine\npeople:\n- id: "{ada}"\n  name: "Ada Lind"\n'
            '  nicknames: ["Addie"]\n  # a friend\n'
            f'- id: "{zoe}"\n  name: "Zoé Roy"\n'
        )

    @pytest.mark.parametrize("args", [["ada lind"], ["Bo", "--nickname", "ADDIE"]])
    def test_refuses_a_name_someone_has(self, gallery: Path, args: list[str]) -> None:
        ada = _add(gallery, "Ada Lind", "--nickname", "Addie")

        code, output = _run(gallery, "people", "add", *args)

        assert code == 1
        assert ada in output

    def test_dry_run_changes_nothing(self, gallery: Path) -> None:
        before = tree_snapshot(gallery)

        code, output = _run(gallery, "people", "add", "Ada Lind", "--dry-run")

        assert code == 0
        assert "Would add Ada Lind" in output
        assert tree_snapshot(gallery) == before

    def test_leaves_a_layout_it_cannot_extend(self, gallery: Path) -> None:
        text = "people: []\nnote: the people are not last\n"
        write_file(people_path(gallery), text)

        code, output = _run(gallery, "people", "add", "Ada Lind")

        assert code == 1
        assert "Edit it by hand" in output
        assert people_path(gallery).read_text(encoding="utf-8") == text

    @pytest.mark.parametrize("name", [" ", "Ada/Bo", ".Ada", "Ada: a friend"])
    def test_a_name_no_directory_can_have_is_a_usage_error(
        self,
        gallery: Path,
        name: str,
    ) -> None:
        assert _run(gallery, "people", "add", name)[0] == 2


class TestListPeople:
    def test_counts_the_albums_of_each(self, gallery: Path) -> None:
        zoe = _add(gallery, "Zoé Roy")
        ada = _add(gallery, "Ada Lind", "--nickname", "Addie", "--nickname", "Al")
        for name in ("2024-07-14 - Lake", "2024-07-15 - Peak"):
            _was_in(make_gallery_album(gallery, name)[0], ada, ada)

        code, output = _run(gallery, "people", "list")

        assert code == 0
        assert (
            f"{ada}  Ada Lind, or Addie, Al  (2 album(s))\n{zoe}  Zoé Roy  (0 album(s))"
        ) in output

    def test_csv(self, gallery: Path) -> None:
        ada = _add(gallery, "Ada Lind", "--nickname", "Addie", "--nickname", "Al")

        result = invoke_cli(
            ["gallery", "people", "list", "-g", str(gallery), "-o", "csv"],
        )

        assert list(csv.DictReader(StringIO(result.stdout))) == [
            {"id": ada, "name": "Ada Lind", "nicknames": "Addie; Al", "albums": "0"},
        ]

    def test_none(self, gallery: Path) -> None:
        assert "No people." in _run(gallery, "people", "list")[1]


class TestCheck:
    def test_accepts_the_people_of_the_gallery(self, gallery: Path) -> None:
        album, _ = make_gallery_album(gallery, "2024-07-14 - Lake")
        _was_in(album, _add(gallery, "Ada Lind"))

        _, output = _run(gallery, "check")

        assert "People:" not in output

    def test_reports_someone_the_gallery_does_not_have(self, gallery: Path) -> None:
        album, _ = make_gallery_album(gallery, "2024-07-14 - Lake")
        _was_in(album, "person_gone")

        code, output = _run(gallery, "check")

        assert code == 1
        assert "names person_gone, whom the gallery does not have" in output

    @pytest.mark.parametrize(
        ("content", "problem"),
        [
            ("- name: Ada Lind", "id"),
            ("- {id: ada, name: Ada Lind}", "Invalid external ID 'ada'"),
            ("- {id: ID, name: Ada Lind}\n- {id: ID, name: Bo}", "have the ID"),
            ("- {id: ID, name: Ada Lind}\n- {id: OTHER, name: ada lind}", "the name"),
            ("- {id: ID, name: Ada/Bo}", "cannot be the name of a directory"),
        ],
        ids=["no-id", "bad-id", "same-id", "same-name", "bad-name"],
    )
    def test_reports_the_file_of_the_gallery_once(
        self,
        gallery: Path,
        content: str,
        problem: str,
    ) -> None:
        ada, bo = _add(gallery, "Ada Lind"), _add(gallery, "Bo")
        entries = content.replace("ID", ada).replace("OTHER", bo)
        write_file(people_path(gallery), f"people:\n{entries}\n")
        _was_in(make_gallery_album(gallery, "2024-07-14 - Lake")[0], ada)

        code, output = _run(gallery, "check")

        assert code == 1
        assert problem in output
        assert "whom the gallery does not have" not in output

    def test_reports_an_album_whose_file_cannot_be_read(self, gallery: Path) -> None:
        album, _ = make_gallery_album(gallery, "2024-07-14 - Lake")
        write_file(people_path(album), "people: [Ada]\n")

        code, output = _run(gallery, "check")

        assert code == 1
        assert "2024-07-14 - Lake/.photree/curated/people.yaml" in output


def test_refresh_says_which_file_of_people_it_cannot_read(gallery: Path) -> None:
    write_file(people_path(gallery), "people: [Ada]\n")

    code, output = _run(gallery, "refresh")

    assert code == 1
    assert "people.yaml: the people cannot be read" in " ".join(output.split())


def test_album_show_names_them(gallery: Path) -> None:
    album, _ = make_gallery_album(gallery, "2024-07-14 - Lake")
    _was_in(album, _add(gallery, "Ada Lind"), "person_gone")

    result = invoke_cli(["album", "show", "-a", str(album)])

    assert "people: Ada Lind, person_gone\n" in result.output
