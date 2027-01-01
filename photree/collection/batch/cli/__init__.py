"""The ``photree collections`` command group, with every command registered on it."""

# Imported for their side effect: each module registers its commands on `app`.
# The redundant `x as x` alias tells ruff and ty the import is intentional.
from photree.collection.batch.cli import (
    check_cmd as check_cmd,
    import_cmd as import_cmd,
)
from photree.collection.batch.cli.app import app

__all__ = ["app"]
