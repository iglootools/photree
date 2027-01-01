"""The ``photree collection show`` command."""

from pathlib import Path

import typer

from photree.clihelpers.console import err_console
from photree.clihelpers.runtime import runtime_of
from photree.collection.cli.app import app
from photree.collection.cli.options import COLLECTION_DIR_OPTION
from photree.collection.id import format_collection_external_id
from photree.collection.naming import ParsedCollectionName, parse_collection_name
from photree.collection.output import (
    format_era_ids,
    format_member_origin,
    format_period,
    format_subject,
)
from photree.collection.store.kind import find_collection_kind, find_theme_category
from photree.collection.store.metadata import load_collection_metadata
from photree.collection.store.protocol import (
    CATEGORY_DIRS,
    COLLECTION_YAML,
    CollectionKind,
    CollectionMetadata,
    ThemeCategory,
)
from photree.common.fs import relative_path
from photree.common.output.formatting import indent
from photree.foundation.layout import PHOTREE_DIR


def format_collection_details(
    dir_name: str,
    kind: CollectionKind | None,
    category: ThemeCategory | None,
    metadata: CollectionMetadata,
    parsed: ParsedCollectionName,
) -> list[str]:
    """``key: value`` detail lines (unindented) for one collection."""
    origin = format_member_origin(kind, metadata)
    return [
        f"directory: {dir_name}",
        f"id: {format_collection_external_id(metadata.id)}",
        f"kind: {kind or '(none)'}",
        *([f"members: {origin}"] if origin else []),
        *([f"category: {CATEGORY_DIRS[category]}"] if category is not None else []),
        *([f"date: {parsed.date}"] if parsed.date is not None else []),
        f"title: {parsed.title}",
        *([f"thread: {metadata.thread}"] if metadata.thread is not None else []),
        *(f"period: {format_period(period)}" for period in metadata.periods or []),
        *(
            [f"activities: {', '.join(activities)}"]
            if (activities := (metadata.filter or metadata).activities) is not None
            else []
        ),
        *(
            [f"regions: {', '.join(metadata.filter.regions)}"]
            if metadata.filter is not None and metadata.filter.regions
            else []
        ),
        *(
            [f"and activities: {', '.join(metadata.filter.and_activities)}"]
            if metadata.filter is not None and metadata.filter.and_activities
            else []
        ),
        *(
            [f"excluded activities: {', '.join(metadata.filter.excluded_activities)}"]
            if metadata.filter is not None and metadata.filter.excluded_activities
            else []
        ),
        *(
            [f"eras: {', '.join(format_era_ids(metadata.filter.eras))}"]
            if metadata.filter is not None and metadata.filter.eras
            else []
        ),
        *(
            [
                "excluded eras: "
                + ", ".join(format_era_ids(metadata.filter.excluded_eras)),
            ]
            if metadata.filter is not None and metadata.filter.excluded_eras
            else []
        ),
        *(
            [f"people at least: {metadata.filter.people_at_least}"]
            if metadata.filter is not None
            and metadata.filter.people_at_least is not None
            else []
        ),
        *(
            [
                f"groups: {', '.join(metadata.filter.groups)}",
                (
                    "people of the groups at least: "
                    f"{metadata.filter.group_people_at_least or 1}"
                ),
            ]
            if metadata.filter is not None and metadata.filter.groups
            else []
        ),
        *(
            [f"suggestion words: {', '.join(metadata.suggestions.words)}"]
            if metadata.suggestions is not None and metadata.suggestions.words
            else []
        ),
        *([f"of: {format_subject(metadata.of)}"] if metadata.of is not None else []),
        *([f"location: {parsed.location}"] if parsed.location is not None else []),
        *(["private: yes"] if parsed.private else []),
        f"albums: {len(metadata.albums)}",
        f"collections: {len(metadata.collections)}",
        *(
            [
                f"matched albums: {len(metadata.matched.albums)}",
                f"matched events: {len(metadata.matched.collections)}",
            ]
            if metadata.matched is not None
            else []
        ),
        f"images: {len(metadata.images)}",
        f"videos: {len(metadata.videos)}",
    ]


@app.command("show")
def show_cmd(
    ctx: typer.Context,
    collection_dir: COLLECTION_DIR_OPTION = Path(),
) -> None:
    """Display collection metadata and parsed name."""
    cwd = runtime_of(ctx).cwd()
    metadata = load_collection_metadata(collection_dir)
    if metadata is None:
        yaml_path = relative_path(collection_dir / PHOTREE_DIR / COLLECTION_YAML, cwd)
        err_console.print(
            f"No collection metadata found: {yaml_path}\n"
            "Run 'photree collection init --collection-dir "
            f'"{relative_path(collection_dir, cwd)}"\' to initialize.',
            markup=False,
        )
        raise typer.Exit(code=1)

    details = format_collection_details(
        collection_dir.name,
        find_collection_kind(collection_dir.resolve()),
        find_theme_category(collection_dir.resolve()),
        metadata,
        parse_collection_name(collection_dir.name),
    )
    typer.echo(f"Collection: {relative_path(collection_dir, cwd)}")
    typer.echo(indent("\n".join(details)))
