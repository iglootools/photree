"""The ``photree gallery people`` command group, with its commands registered."""

# Imported for their side effect: each module registers its command on `app`.
# The redundant `x as x` alias tells ruff and ty the import is intentional.
from photree.gallery.cli.people import (
    add_cmd as add_cmd,
    list_cmd as list_cmd,
)
from photree.gallery.cli.people.app import app

__all__ = ["app"]
