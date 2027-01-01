"""The ``photree gallery people group`` command group, with its commands registered."""

# Imported for their side effect: each module registers its command on `app`.
# The redundant `x as x` alias tells ruff and ty the import is intentional.
from photree.gallery.cli.people.group import (
    add_cmd as add_cmd,
    add_people_cmd as add_people_cmd,
    list_cmd as list_cmd,
    remove_people_cmd as remove_people_cmd,
)
from photree.gallery.cli.people.group.app import app

__all__ = ["app"]
