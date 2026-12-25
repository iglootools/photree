"""
Decide a collection's settings from the ones ``collection metadata set`` is given.

Converting a collection to another lifecycle changes which members and
strategy are valid with it, so the settings not given are inferred from the
new lifecycle rather than kept, and the conversion needs only
``--lifecycle``.
"""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import (
    CollectionLifecycle,
    CollectionMembers,
    CollectionMetadata,
    CollectionStrategy,
    default_members,
    default_strategy,
    is_valid_collection_config,
)
from photree.common.kebab import kebab


@dataclass(frozen=True)
class CollectionSettingsPlan:
    """
    The settings a collection gets, and which of them were inferred.

    ``inferred`` names the fields (``members``, ``strategy``) whose value was
    not given but follows from the new lifecycle.
    """

    members: CollectionMembers
    lifecycle: CollectionLifecycle
    strategy: CollectionStrategy
    inferred: frozenset[str] = frozenset()


def plan_collection_settings(
    current: CollectionMetadata,
    *,
    members: CollectionMembers | None,
    lifecycle: CollectionLifecycle | None,
    strategy: CollectionStrategy | None,
) -> CollectionSettingsPlan:
    """
    Return the settings *current* gets from those given (``None``: not given).

    A setting given always wins. When *lifecycle* changes the lifecycle, the
    members not given become the new lifecycle's (smart for implicit, manual
    for explicit), and the strategy not given the default for the resulting
    members and lifecycle (album-series, date-range or import). Otherwise a
    setting not given keeps its current value. The plan is not validated:
    the caller checks the combination.
    """
    new_lifecycle = lifecycle if lifecycle is not None else current.lifecycle
    converting = new_lifecycle != current.lifecycle
    new_members = (
        members
        if members is not None
        else default_members(new_lifecycle)
        if converting
        else current.members
    )
    new_strategy = (
        strategy
        if strategy is not None
        else default_strategy(new_members, new_lifecycle)
        if converting
        else current.strategy
    )
    return CollectionSettingsPlan(
        members=new_members,
        lifecycle=new_lifecycle,
        strategy=new_strategy,
        inferred=frozenset(
            field
            for field, given in (("members", members), ("strategy", strategy))
            if converting and given is None
        ),
    )


class CollectionSettingsErrorKind(StrEnum):
    """Why ``collection metadata set`` leaves a collection's settings alone."""

    NO_METADATA = "no-metadata"
    """The directory has no ``collection.yaml``."""
    INVALID_CONFIG = "invalid-config"
    """The settings asked for do not go together: see :attr:`plan`."""
    DROPS_MEDIA = "drops-media"
    """Switching to smart members drops images or videos, without ``force``."""


class CollectionSettingsError(ValueError):
    """
    A settings change refused before anything is written.

    *plan* is set for :attr:`CollectionSettingsErrorKind.INVALID_CONFIG`,
    *dropped_images* and *dropped_videos* for
    :attr:`CollectionSettingsErrorKind.DROPS_MEDIA`.
    """

    def __init__(
        self,
        kind: CollectionSettingsErrorKind,
        collection_dir: Path,
        *,
        plan: CollectionSettingsPlan | None = None,
        dropped_images: int = 0,
        dropped_videos: int = 0,
    ) -> None:
        """Build the error from its *kind*, the collection, and its fields."""
        self.kind = kind
        self.collection_dir = collection_dir
        self.plan = plan
        self.dropped_images = dropped_images
        self.dropped_videos = dropped_videos
        super().__init__(f"{collection_dir}: {kebab(kind)}")


@dataclass(frozen=True)
class CollectionSettingsUpdate:
    """
    A collection's settings before and after an update, and the plan behind them.

    *dropped_images* and *dropped_videos* count the members a switch to smart
    members drops at the next ``gallery refresh`` (only with ``force``).
    """

    current: CollectionMetadata
    updated: CollectionMetadata
    plan: CollectionSettingsPlan
    dropped_images: int = 0
    dropped_videos: int = 0

    @property
    def changed(self) -> bool:
        """Return whether the update changes any setting."""
        return self.updated != self.current


def _media_dropped_by(
    current: CollectionMetadata,
    updated: CollectionMetadata,
) -> tuple[int, int]:
    """
    Return how many images and videos the switch to smart will lose.

    A smart collection holds only albums and collections, and the next
    ``gallery refresh`` empties its image and video lists.
    """
    switching = (
        current.members != CollectionMembers.SMART
        and updated.members == CollectionMembers.SMART
    )
    return (len(updated.images), len(updated.videos)) if switching else (0, 0)


def plan_collection_settings_update(
    collection_dir: Path,
    *,
    members: CollectionMembers | None,
    lifecycle: CollectionLifecycle | None,
    strategy: CollectionStrategy | None,
    force: bool = False,
) -> CollectionSettingsUpdate:
    """
    Return the update the settings given (``None``: not given) make, writing nothing.

    The settings not given follow :func:`plan_collection_settings`, and the
    member lists are kept as they are: an implicit collection converted to
    explicit keeps its members as the list the user now owns.

    Raises :class:`CollectionSettingsError` when the collection has no
    metadata, when the settings do not go together, or when switching to
    smart members would drop images or videos and *force* is not given.
    """
    current = load_collection_metadata(collection_dir)
    if current is None:
        raise CollectionSettingsError(
            CollectionSettingsErrorKind.NO_METADATA,
            collection_dir,
        )
    plan = plan_collection_settings(
        current,
        members=members,
        lifecycle=lifecycle,
        strategy=strategy,
    )
    if not is_valid_collection_config(plan.members, plan.lifecycle, plan.strategy):
        raise CollectionSettingsError(
            CollectionSettingsErrorKind.INVALID_CONFIG,
            collection_dir,
            plan=plan,
        )
    updated = current.model_copy(
        update={
            "members": plan.members,
            "lifecycle": plan.lifecycle,
            "strategy": plan.strategy,
        },
    )
    images, videos = _media_dropped_by(current, updated)
    update = CollectionSettingsUpdate(current, updated, plan, images, videos)
    if update.changed and (images or videos) and not force:
        raise CollectionSettingsError(
            CollectionSettingsErrorKind.DROPS_MEDIA,
            collection_dir,
            dropped_images=images,
            dropped_videos=videos,
        )
    return update


def update_collection_settings(
    collection_dir: Path,
    *,
    members: CollectionMembers | None,
    lifecycle: CollectionLifecycle | None,
    strategy: CollectionStrategy | None,
    force: bool = False,
) -> CollectionSettingsUpdate:
    """
    Give *collection_dir* the settings given (``None``: not given), and return them.

    Plans the update (:func:`plan_collection_settings_update`, which raises
    every refusal), then writes ``collection.yaml`` when a setting changes.
    """
    update = plan_collection_settings_update(
        collection_dir,
        members=members,
        lifecycle=lifecycle,
        strategy=strategy,
        force=force,
    )
    if update.changed:
        save_collection_metadata(collection_dir, update.updated)
    return update
