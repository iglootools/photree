"""
The ports a CLI command runs with, real by default.

A command reads the machine and the process only through its runtime: which
binaries are installed, the working directory, the home directory, the
environment, the config file, the CPU count. Tests pass a fake :class:`Runtime`
as ``ctx.obj`` instead of patching (``tests.fakes.invoke_cli``): Typer hands it
to every command.
"""

import os
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import typer
from platformdirs import site_config_dir, user_config_dir

from photree.common.sysdeps import WhichFn
from photree.config import PhotreeConfig, load_config
from photree.config.loader import ConfigDirFn
from photree.foundation.ids import AlbumId
from photree.imageengine.engine import ImageEngine
from photree.imageengine.engines import local_image_engine


@dataclass(frozen=True)
class GalleryRefreshRequest:
    """
    A gallery to refresh after albums of it changed.

    *albums* are refreshed first; with *rebuild*, their browsable and JPEG
    directories are rebuilt whole.
    """

    gallery_dir: Path
    albums: tuple[Path, ...] = ()
    rebuild: bool = False


type RefreshGalleryFn = Callable[[Runtime, GalleryRefreshRequest], bool]
"""Refreshes a gallery, reporting any failure; returns whether it succeeded."""


type RefreshAlbumsFn = Callable[[Runtime, tuple[Path, ...]], bool]
"""Refreshes albums no gallery manages, reporting any failure; returns whether
every one succeeded."""


@dataclass(frozen=True)
class CollectionsUpdate:
    """
    The collections to update once albums they list are split or merged.

    Planned before the albums change, so that a collection that cannot be read
    stops the command first. *carry_out* writes them.
    """

    collections: tuple[Path, ...] = ()
    carry_out: Callable[[], None] = lambda: None


type PlanCollectionsUpdateFn = Callable[
    [Path, Mapping[AlbumId, tuple[AlbumId, ...]]],
    CollectionsUpdate,
]
"""Plans replacing album IDs, each by others, in the collections of a gallery."""


@dataclass(frozen=True)
class Runtime:
    """The ports of a command."""

    which: WhichFn = shutil.which
    """Finds an external binary (such as ``exiftool``) on ``PATH``."""
    image_engine: ImageEngine = field(default_factory=local_image_engine)
    """Converts images: what a command requires depends on the one in use."""
    cwd: Callable[[], Path] = Path.cwd
    """The working directory: paths are shown relative to it, and searches
    (gallery, albums) start from it. It must be the process's own: relative
    paths in arguments are resolved by the OS against that. Tests change it
    with the ``chdir`` fixture rather than faking this port."""
    home: Callable[[], Path] = Path.home
    """The user's home directory (config search, default Image Capture dir)."""
    environ: Mapping[str, str] = field(default_factory=lambda: os.environ)
    """The process environment (``XDG_CONFIG_HOME``)."""
    user_config_dir: ConfigDirFn = user_config_dir
    """The platform user config directory of an app."""
    site_config_dir: ConfigDirFn = site_config_dir
    """The platform site config directory of an app."""
    now: Callable[[], datetime] = lambda: datetime.now(tz=UTC)
    """The current time, which the command log records."""
    cpu_count: Callable[[], int | None] = os.cpu_count
    """How many workers a parallel step may start."""
    refresh_gallery: RefreshGalleryFn | None = None
    """Refreshes the gallery an album command changed. ``gallery/`` sits above
    this package, so ``photree.cli`` fills it in; without it, the command tells
    the user to refresh the gallery (``clihelpers/gallery_refresh.py``)."""
    refresh_albums: RefreshAlbumsFn | None = None
    """Refreshes the albums a command changed outside any gallery. ``album/batch/``
    sits above this package, so ``photree.cli`` fills it in too."""

    plan_collections_update: PlanCollectionsUpdateFn = lambda _gallery, _ids: (
        CollectionsUpdate()
    )
    """Updates the collections listing an album that is split or merged.
    ``collection/`` sits above this package, so ``photree.cli`` fills it in."""

    def load_config(self, config_path: Path | None) -> PhotreeConfig:
        """Load the config file, searched for in this runtime's environment."""
        return load_config(
            config_path,
            environ=self.environ,
            home=self.home(),
            user_dir=self.user_config_dir,
            site_dir=self.site_config_dir,
        )


def runtime_of(ctx: typer.Context) -> Runtime:
    """Return the runtime on *ctx* (a test's), else the real one."""
    found = ctx.find_object(Runtime)
    return found if found is not None else Runtime()
