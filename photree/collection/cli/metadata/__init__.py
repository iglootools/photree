"""The ``photree collection metadata`` command group, with its commands registered."""

# Imported for its side effect: it registers its command on `app`.
# The redundant `x as x` alias tells ruff and ty the import is intentional.
from photree.collection.cli.metadata import set_cmd as set_cmd
from photree.collection.cli.metadata.app import app

__all__ = ["app"]
