"""Check albums once a gallery import has placed them."""

import shutil
from collections.abc import Callable
from pathlib import Path

from photree.album import check as album_check
from photree.album.batch.cmd_handler.check import AlbumCheckEnd, OnCheckEnd
from photree.common.exif import ExifTagReader, exiftool_session
from photree.common.sysdeps import WhichFn
from photree.foundation.linking import LinkMode
from photree.foundation.name_rules import NO_REPLACEMENTS, NameRules


def run_batch_post_import_check(
    targets: list[Path],
    *,
    link_mode: LinkMode,
    name_rules: NameRules = NO_REPLACEMENTS,
    display_fn: Callable[[Path], str] = lambda p: p.name,
    on_start: Callable[[str], None] | None = None,
    on_end: OnCheckEnd = None,
    which: WhichFn = shutil.which,
) -> list[Path]:
    """
    Run post-import checks on imported albums.

    *link_mode* and *name_rules* are resolved by the caller (the CLI layer owns gallery
    lookups), which has already gated on the system dependencies the check
    needs. Returns the list of albums that failed checking.
    """
    with exiftool_session(which=which) as exiftool:
        passed = [
            _check_one(
                target_dir,
                display_fn(target_dir),
                link_mode=link_mode,
                name_rules=name_rules,
                exiftool=exiftool,
                on_start=on_start,
                on_end=on_end,
            )
            for target_dir in targets
        ]
    return [t for t, ok in zip(targets, passed, strict=True) if not ok]


def _check_one(
    target_dir: Path,
    target_name: str,
    *,
    link_mode: LinkMode,
    name_rules: NameRules,
    exiftool: ExifTagReader | None,
    on_start: Callable[[str], None] | None,
    on_end: OnCheckEnd,
) -> bool:
    """Check one imported album, notifying start and end. Returns success."""
    if on_start:
        on_start(target_name)
    check_result = album_check.run_album_check(
        target_dir,
        exiftool=exiftool,
        link_mode=link_mode,
        name_rules=name_rules,
    )
    if on_end:
        on_end(target_name, AlbumCheckEnd(errors=check_result.failures))
    return check_result.success
