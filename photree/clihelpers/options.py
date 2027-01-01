"""Typer option types shared by several commands."""

from enum import StrEnum, auto
from pathlib import Path
from typing import Annotated

import typer

from photree.clihelpers.choices import kebab_choice
from photree.clihelpers.paths import expand_user_path
from photree.foundation.gallery_metadata import LINK_MODE_DESCRIPTION
from photree.foundation.linking import LinkMode
from photree.foundation.share_layout import AlbumShareLayout, ShareDirectoryLayout


class OutputFormat(StrEnum):
    """
    Output format of the list commands.

    An enum rather than a free ``str`` so Typer rejects ``--output json``
    instead of silently falling back to the human format.
    """

    HUMAN = auto()
    CSV = auto()


OUTPUT_FORMAT_OPTION = Annotated[
    OutputFormat,
    typer.Option("--output", "-o", help="Output format.", case_sensitive=False),
]

OUTPUT_FILE_OPTION = Annotated[
    Path | None,
    typer.Option(
        "--file",
        "-f",
        help="Write output to a file instead of stdout.",
        dir_okay=False,
        callback=expand_user_path(dir_okay=False),
    ),
]

CHECKSUM_OPTION = Annotated[
    bool,
    typer.Option(
        "--checksum/--no-checksum",
        help="Enable/disable comparing file contents byte by byte (default: enabled).",
    ),
]

FATAL_WARNINGS_OPTION = Annotated[
    bool,
    typer.Option(
        "--fatal-warnings",
        "-W",
        help="Treat all warnings as errors (implies --fatal-sidecar).",
    ),
]

FATAL_SIDECAR_OPTION = Annotated[
    bool,
    typer.Option(
        "--fatal-sidecar",
        help="Treat missing-sidecar warnings as errors.",
    ),
]

FATAL_EXIF_DATE_MATCH_OPTION = Annotated[
    bool,
    typer.Option(
        "--fatal-exif-date-match/--no-fatal-exif-date-match",
        help="Treat EXIF date mismatch warnings as errors (default: enabled).",
    ),
]

CHECK_NAMING_OPTION = Annotated[
    bool,
    typer.Option(
        "--check-naming/--no-check-naming",
        help="Enable/disable album naming convention checks (default: enabled).",
    ),
]

CHECK_DATE_PART_COLLISION_OPTION = Annotated[
    bool,
    typer.Option(
        "--check-date-part-collision/--no-check-date-part-collision",
        help="Enable/disable cross-album date collision detection (default: enabled).",
    ),
]

CHECK_EXIF_DATE_MATCH_OPTION = Annotated[
    bool,
    typer.Option(
        "--check-exif-date-match/--no-check-exif-date-match",
        help=(
            "Enable/disable EXIF timestamp vs album date validation (default: enabled)."
        ),
    ),
]

GALLERY_DIR_OPTION = Annotated[
    Path | None,
    typer.Option(
        "--gallery-dir",
        "-g",
        help=(
            "Gallery root directory (or resolved from cwd via .photree/gallery.yaml)."
        ),
        file_okay=False,
        callback=expand_user_path(exists=True, file_okay=False),
    ),
]

GALLERY_LINK_MODE_OPTION = Annotated[
    LinkMode | None,
    typer.Option(
        "--link-mode",
        help=LINK_MODE_DESCRIPTION,
    ),
]

LINK_MODE_OPTION = Annotated[
    LinkMode | None,
    typer.Option(
        "--link-mode",
        help=(
            "How to create the browsable files: hardlink, symlink, or copy "
            "(default: the gallery's link-mode, or hardlink outside a gallery)."
        ),
    ),
]

RM_UPSTREAM_OPTION = Annotated[
    bool,
    typer.Option(
        "--rm-upstream",
        help=(
            "Propagate deletions from browsing dirs "
            "(main-img, main-jpg, main-vid) to upstream dirs."
        ),
    ),
]

RM_ORPHAN_OPTION = Annotated[
    bool,
    typer.Option(
        "--rm-orphan",
        help="Delete edited and main files that have no corresponding orig file.",
    ),
]

FORCE_OPTION = Annotated[
    bool,
    typer.Option(
        "--force",
        help=(
            "With --rm-upstream: also trust an empty {name}-jpg/ as a "
            "deletion signal, and allow deleting every item of an archive."
        ),
    ),
]

PREFER_HIGHER_QUALITY_OPTION = Annotated[
    bool,
    typer.Option(
        "--prefer-higher-quality-when-dups",
        help="Delete lower-quality duplicates.",
    ),
]

RM_ORPHAN_SIDECAR_OPTION = Annotated[
    bool,
    typer.Option(
        "--rm-orphan-sidecar",
        help="Delete AAE sidecar files that have no matching media file.",
    ),
]

RM_MISCATEGORIZED_OPTION = Annotated[
    bool,
    typer.Option(
        "--rm-miscategorized",
        help="Delete files in the wrong directory.",
    ),
]

RM_MISCATEGORIZED_SAFE_OPTION = Annotated[
    bool,
    typer.Option(
        "--rm-miscategorized-safe",
        help=(
            "Delete miscategorized files only if they already "
            "exist in the correct directory."
        ),
    ),
]

MV_MISCATEGORIZED_OPTION = Annotated[
    bool,
    typer.Option(
        "--mv-miscategorized",
        help="Move files in the wrong directory to the correct one.",
    ),
]

DRY_RUN_OPTION = Annotated[
    bool,
    typer.Option(
        "--dry-run",
        "-n",
        help="Print what would happen without modifying files.",
    ),
]

GALLERY_REFRESH_OPTION = Annotated[
    bool,
    typer.Option(
        "--gallery-refresh/--no-gallery-refresh",
        help=(
            "Refresh the gallery holding the changed albums afterwards "
            "(default: enabled). Disable it for a series of edits, then run "
            "'photree gallery refresh'."
        ),
    ),
]

REIMPORT_OPTION = Annotated[
    bool,
    typer.Option(
        "--reimport",
        help=(
            "Replace media of already-imported albums, preserving .photree/ "
            "metadata (album ID + media-id UUIDs)."
        ),
    ),
]

NORMALIZE_NAMES_IMPORT_OPTION = Annotated[
    bool,
    typer.Option(
        "--normalize-names",
        help=(
            "Import albums whose name is not normalized under the name that is, "
            "instead of refusing them. The source keeps its name."
        ),
    ),
]

NORMALIZE_NAMES_OPTION = Annotated[
    bool,
    typer.Option(
        "--normalize-names",
        help=(
            "Rename what breaks the naming rules photree can apply by itself: "
            "accents, arrows, quotes, dashes, spaces, and the gallery's own "
            "replacements. Not combinable with the other fixes."
        ),
    ),
]

REIMPORT_FORCE_OPTION = Annotated[
    bool,
    typer.Option(
        "--force",
        help=(
            "With --reimport: proceed even when files of the gallery album would "
            "be deleted, or replaced by different ones. They are listed first."
        ),
    ),
]

SHARE_DIR_OPTION = Annotated[
    Path | None,
    typer.Option(
        "--share-dir",
        "-s",
        help=(
            "Base directory to export into (subdirectories "
            "with album names are created)."
        ),
        file_okay=False,
        callback=expand_user_path(file_okay=False),
    ),
]

PROFILE_OPTION = Annotated[
    str | None,
    typer.Option(
        "--profile",
        "-p",
        help="Exporter profile name from config.",
    ),
]

CONFIG_OPTION = Annotated[
    Path | None,
    typer.Option(
        "--config",
        help="Path to config file.",
        callback=expand_user_path(resolve=False),
    ),
]

SHARE_LAYOUT_OPTION = Annotated[
    ShareDirectoryLayout | None,
    typer.Option(
        "--share-layout",
        **kebab_choice(ShareDirectoryLayout),
        help="Share layout: flat (default), albums (by year), or by-month (by month).",
    ),
]

ALBUM_LAYOUT_OPTION = Annotated[
    AlbumShareLayout | None,
    typer.Option(
        "--album-layout",
        **kebab_choice(AlbumShareLayout),
        help=(
            "Export layout: browsable-jpg (default), browsable, all, or "
            "archive (originals + edits + .photree metadata only)."
        ),
    ),
]

EXPORT_LINK_MODE_OPTION = Annotated[
    LinkMode | None,
    typer.Option(
        "--link-mode",
        help=(
            "How to create main files in all layout: "
            "hardlink (default), symlink, or copy."
        ),
    ),
]
