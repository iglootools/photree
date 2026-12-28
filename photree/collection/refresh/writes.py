"""Save the collections whose members a refresh worked out."""

from photree.collection.refresh.result import (
    CollectionRefreshError,
    CollectionRefreshErrorKind,
)
from photree.collection.refresh.scan import ExistingCollection
from photree.collection.store.metadata import save_collection_metadata
from photree.common.batch import run_until_failure


def write_members(
    updates: tuple[ExistingCollection, ...],
) -> tuple[int, CollectionRefreshError | None]:
    """Save each of *updates*; return how many were saved, and what stopped it."""
    done, exc = run_until_failure(
        lambda collection: save_collection_metadata(
            collection.path,
            collection.metadata,
        ),
        updates,
    )
    return done, (
        CollectionRefreshError(
            CollectionRefreshErrorKind.MEMBERS_NOT_WRITTEN,
            path=updates[done].path,
            cause=exc,
        )
        if exc is not None
        else None
    )
