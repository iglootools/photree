"""The ``photree album metadata`` command group, with its commands registered."""

# Imported for their side effect: each module registers its command on `app`.
# The redundant `x as x` alias tells ruff and ty the import is intentional.
from photree.album.cli.metadata import (
    edit_cmd as edit_cmd,
    set_cmd as set_cmd,
)
from photree.album.cli.metadata.app import app

__all__ = ["app"]
