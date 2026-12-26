"""The ``photree collection period`` command group, with its commands registered."""

# Imported for their side effect: each module registers its command on `app`.
# The redundant `x as x` alias tells ruff and ty the import is intentional.
from photree.collection.cli.period import (
    add_cmd as add_cmd,
    remove_cmd as remove_cmd,
    set_cmd as set_cmd,
)
from photree.collection.cli.period.app import app

__all__ = ["app"]
