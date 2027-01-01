"""The ``photree gps-tracks`` command group, with every command registered on it."""

# Imported for their side effect: each module registers its commands on `app`.
# The redundant `x as x` alias tells ruff and ty the import is intentional.
from photree.gps_track.batch.cli import (
    check_cmd as check_cmd,
    import_cmd as import_cmd,
    init_cmd as init_cmd,
    refresh_cmd as refresh_cmd,
)
from photree.gps_track.batch.cli.app import app

__all__ = ["app"]
