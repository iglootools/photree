"""
The groups of people of a gallery, such as those of a school or a team.

They are the user's, in the gallery's ``.photree/curated/people-groups.yaml``: a
name and the IDs of its people. Which albums are a group's is worked out from who
was in each, never written down.
"""

from collections.abc import Collection
from pathlib import Path
from typing import Annotated, Self

from pydantic import AfterValidator, Field, model_validator

from photree.album.people.register import (
    DirectoryName,
    check_distinct,
)
from photree.album.store.protocol import CURATED_DIR
from photree.foundation.ids import PersonId
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.metadata_io import (
    load_yaml_mapping,
    validate_metadata,
)
from photree.foundation.model import PhotreeModel

PEOPLE_GROUPS_YAML = "people-groups.yaml"

DEFAULT_AT_LEAST = 3
"""One or two of its people may have met for another reason than the group."""


class PeopleGroup(PhotreeModel):
    """A group of the gallery's ``.photree/curated/people-groups.yaml``."""

    name: DirectoryName
    at_least: Annotated[int, Field(ge=1)] = DEFAULT_AT_LEAST
    """How many of its people an album of the group has."""

    people: frozenset[PersonId]

    @model_validator(mode="after")
    def _check_size(self) -> Self:
        if len(self.people) < self.at_least:
            msg = (
                f"{self.name!r} has {len(self.people)} people, fewer than its "
                f"at-least, {self.at_least}"
            )
            raise ValueError(msg)
        return self

    def met(self, people: Collection[PersonId]) -> bool:
        """Whether enough of the group are among *people*, those of an album."""
        return len(self.people.intersection(people)) >= self.at_least


def _check_unique(groups: tuple[PeopleGroup, ...]) -> tuple[PeopleGroup, ...]:
    check_distinct("groups", "name", (g.name for g in groups))
    return groups


class _PeopleGroups(PhotreeModel):
    groups: Annotated[tuple[PeopleGroup, ...], AfterValidator(_check_unique)] = ()


def people_groups_path(gallery_dir: Path) -> Path:
    """Return where the groups of the gallery are written, if they are."""
    return gallery_dir / PHOTREE_DIR / CURATED_DIR / PEOPLE_GROUPS_YAML


def load_people_groups(gallery_dir: Path) -> tuple[PeopleGroup, ...]:
    """
    Return the groups of the gallery, in the order of the file.

    Empty without a file. Raises
    :class:`~photree.foundation.metadata_io.InvalidMetadataError` when it cannot
    be read, two groups have one name, or one can never be met.
    """
    path = people_groups_path(gallery_dir)
    return validate_metadata(path, _PeopleGroups, load_yaml_mapping(path) or {}).groups
