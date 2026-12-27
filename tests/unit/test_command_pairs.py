"""
A command on one album, collection or GPS track has a form on several.

docs/guidelines/cli.md, Offer the standard operations under the same names at every
scope.
"""

from collections.abc import Iterator

import pytest
import typer
from typer.core import TyperGroup

from photree.cli.app import app

_NAMES_FILES = "takes the files to change by name"
_ONE_ERA = "changes the periods of one era"
_ONE_TO_READ = "prints one in full: `list` and `stats` sum up several"

ONE_ONLY: dict[tuple[str, str], str] = {
    ("album", "fix-exif"): _NAMES_FILES,
    ("album", "metadata edit"): "asks about one, question by question",
    ("album", "metadata set"): "sets the values of one",
    ("album", "mv-media"): _NAMES_FILES,
    ("album", "rm-media"): _NAMES_FILES,
    ("album", "show"): _ONE_TO_READ,
    ("album", "split"): "makes several albums of one: `albums merge` is the reverse",
    ("collection", "decline-suggestions"): "answers the suggestions of one",
    ("collection", "init"): "takes the periods, the activities or the filter of one",
    ("collection", "metadata set"): "sets the values of one",
    ("collection", "period add"): _ONE_ERA,
    ("collection", "period remove"): _ONE_ERA,
    ("collection", "period set"): _ONE_ERA,
    ("collection", "show"): _ONE_TO_READ,
    ("gps-track", "show"): _ONE_TO_READ,
}
"""The commands on one alone, and why several have no use for them."""

SEVERAL_ONLY: dict[tuple[str, str], str] = {
    ("albums", "list"): "lists several",
    ("albums", "merge"): "makes one album of several: `album split` is the reverse",
    ("albums", "rename-from-csv"): "reads the new names of several from one file",
    ("gps-tracks", "import"): "finds the track of each recording, which may be new",
}
"""The commands on several alone, and why one has no use for them."""

PAIRS = (
    ("album", "albums"),
    ("collection", "collections"),
    ("gps-track", "gps-tracks"),
)


def _commands(group: str) -> set[tuple[str, str]]:
    root = typer.main.get_command(app)
    assert isinstance(root, TyperGroup)
    return {(group, name) for name in _walk(root.commands[group])}


def _walk(command: object, path: str = "") -> Iterator[str]:
    if not isinstance(command, TyperGroup):
        yield path
        return
    for name, each in command.commands.items():
        yield from _walk(each, f"{path} {name}".strip())


def _alone(group: str, other: str) -> set[tuple[str, str]]:
    """Return the commands of *group* that *other* lacks."""
    others = {name for _, name in _commands(other)}
    return {(group, name) for group, name in _commands(group) if name not in others}


@pytest.mark.parametrize(("one", "several"), PAIRS)
def test_one_and_several_have_the_same_commands(one: str, several: str) -> None:
    assert sorted(_alone(one, several) - ONE_ONLY.keys()) == []
    assert sorted(_alone(several, one) - SEVERAL_ONLY.keys()) == []


def test_every_exclusion_is_still_a_command_alone() -> None:
    ones = {command for one, several in PAIRS for command in _alone(one, several)}
    severals = {command for one, several in PAIRS for command in _alone(several, one)}
    assert sorted(ONE_ONLY.keys() - ones) == []
    assert sorted(SEVERAL_ONLY.keys() - severals) == []
