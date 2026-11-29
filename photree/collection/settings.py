"""
Decide a collection's settings from the ones ``collection metadata set`` is given.

Converting a collection to another lifecycle changes which members and
strategy are valid with it, so the settings not given are inferred from the
new lifecycle rather than kept, and the conversion needs only
``--lifecycle``.
"""

from dataclasses import dataclass

from photree.collection.store.protocol import (
    CollectionLifecycle,
    CollectionMembers,
    CollectionMetadata,
    CollectionStrategy,
    default_members,
    default_strategy,
)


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
