"""The ``photree check`` command group, with every command registered."""

# Imported for their side effect: each module registers its commands on `app`.
# The redundant `x as x` alias tells ruff and ty the import is intentional.
from photree.cli.check import cmd as cmd
from photree.cli.check.app import app

__all__ = ["app"]
