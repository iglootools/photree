"""Rich renderings of the gallery's collection statistics."""

from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from photree.collection.stats.models import GalleryCollectionStats
from photree.collection.store.protocol import CollectionKind
from photree.common.output.formatting import indent, markup_escape

_TABLE_BOX = None  # borderless


def _format_count(n: int) -> str:
    return f"{n:,}"


def _kind_label(kind: CollectionKind | None) -> str:
    return kind.value if kind is not None else "(none)"


def format_collections_overview(stats: GalleryCollectionStats) -> Panel:
    """Format collection overview as a Rich Panel."""
    kinds = sorted(stats.by_kind.items(), key=lambda kv: -kv[1])
    lines = [
        f"Collections: {_format_count(stats.total)}",
        *(
            indent(f"{_kind_label(kind)}: {_format_count(count)}")
            for kind, count in kinds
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
    table.add_column("Kind")
    table.add_column("Albums", justify="right")
    table.add_column("Collections", justify="right")
    table.add_column("Images", justify="right")
    table.add_column("Videos", justify="right")

    for col in stats.collections:
        table.add_row(
            markup_escape(col.name),
            _kind_label(col.kind),
            _format_count(col.album_count),
            _format_count(col.collection_count),
            _format_count(col.image_count),
            _format_count(col.video_count),
        )

    return table
