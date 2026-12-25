"""The ``photree gallery curated`` command group, with its commands registered."""

# Imported for their side effect: each module registers its commands on `app`.
# The redundant `x as x` alias tells ruff and ty the import is intentional.
from photree.gallery.cli.curated import (
    export_cmd as export_cmd,
    import_cmd as import_cmd,
)
from photree.gallery.cli.curated.app import app

__all__ = ["app"]
