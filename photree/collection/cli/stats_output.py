"""Rich renderings of the gallery's collection statistics."""

from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from photree.collection.stats.models import GalleryCollectionStats
from photree.collection.store.protocol import (
    CollectionLifecycle,
    CollectionMembers,
    CollectionStrategy,
)
from photree.common.kebab import kebab
from photree.common.output.formatting import indent, markup_escape

_TABLE_BOX = None  # borderless


def _format_count(n: int) -> str:
    return f"{n:,}"


def _combination_label(
    members: CollectionMembers,
    lifecycle: CollectionLifecycle,
    strategy: CollectionStrategy,
) -> str:
    return f"{members.value} / {lifecycle.value} / {kebab(strategy)}"


def format_collections_overview(stats: GalleryCollectionStats) -> Panel:
    """Format collection overview as a Rich Panel."""
    combinations = sorted(stats.by_combination.items(), key=lambda kv: -kv[1])
    lines = [
        f"Collections: {_format_count(stats.total)}",
        *(
            indent(f"{_combination_label(*combo)}: {_format_count(count)}")
            for combo, count in combinations
        ),
        "",
        f"Album refs: {_format_count(stats.total_album_refs)}",
        f"Collection refs: {_format_count(stats.total_collection_refs)}",
        f"Image refs: {_format_count(stats.total_image_refs)}",
        f"Video refs: {_format_count(stats.total_video_refs)}",
    ]

    return Panel(
        Text("\n".join(lines)),
        title="Collections",
        expand=False,
    )


def format_collections_table(stats: GalleryCollectionStats) -> Table:
    """Return a table of every collection with its kind and member counts."""
    table = Table(title="Collections", box=_TABLE_BOX)
    table.add_column("Name")
    table.add_column("Members")
    table.add_column("Strategy")
    table.add_column("Albums", justify="right")
    table.add_column("Collections", justify="right")
    table.add_column("Images", justify="right")
    table.add_column("Videos", justify="right")

    for col in stats.collections:
        table.add_row(
            markup_escape(col.name),
            col.members.value,
            kebab(col.strategy),
            _format_count(col.album_count),
            _format_count(col.collection_count),
            _format_count(col.image_count),
            _format_count(col.video_count),
        )

    return table
