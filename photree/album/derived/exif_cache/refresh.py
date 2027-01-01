"""Bring an album's EXIF cache up to date with its browsable files."""

import shutil
from collections.abc import Mapping
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path

from photree.album.derived.exif_cache.protocol import (
    EXIF_CACHE_VERSION,
    ExifCache,
    ExifCacheEntry,
)
from photree.album.derived.exif_cache.store import load_exif_cache, save_exif_cache
from photree.album.exif import TIMESTAMP_TAGS
from photree.album.store.media_source import MediaSource, MediaSourceName
from photree.album.store.media_sources_discovery import discover_media_sources
from photree.common.exif import (
    POSITION_TAGS,
    ExifTagReader,
    exiftool_session,
    extract_position,
    extract_timestamp,
    get_metadata,
)
from photree.common.fs import list_files
from photree.common.sysdeps import WhichFn


@dataclass(frozen=True)
class ExifCacheSourceResult:
    """
    The outcome of one media source's EXIF cache refresh, as file counts.

    *cached* entries were kept as they were, *refreshed* ones were re-read, and
    *pruned* ones dropped because their file is gone.
    """

    cached: int
    refreshed: int
    pruned: int

    @property
    def changed(self) -> bool:
        """Return whether any entry was re-read or pruned."""
        return self.refreshed > 0 or self.pruned > 0


@dataclass(frozen=True)
class ExifCacheRefreshResult:
    """The outcome of an album's EXIF cache refresh, per media source name."""

    by_media_source: tuple[tuple[MediaSourceName, ExifCacheSourceResult], ...]

    @property
    def changed(self) -> bool:
        """Return whether any media source's cache changed."""
        return any(r.changed for _, r in self.by_media_source)


def refresh_exif_cache(
    album_dir: Path,
    *,
    exiftool: ExifTagReader | None = None,
    force: bool = False,
    which: WhichFn = shutil.which,
) -> ExifCacheRefreshResult:
    """
    Refresh the EXIF cache of each media source.

    When *force* is True, re-read all files regardless of mtime.
    *exiftool* can be shared across albums in batch operations; when it is
    ``None`` a transient one is started (and closed) for this album, if
    *which* finds the binary. When it does not, reading a file raises
    :class:`~photree.common.sysdeps.MissingSystemDependencyError`.
    """
    sources = discover_media_sources(album_dir)
    if not sources:
        return ExifCacheRefreshResult(by_media_source=())

    with (
        nullcontext(exiftool)
        if exiftool is not None
        else exiftool_session(which=which) as et
    ):
        return ExifCacheRefreshResult(
            by_media_source=tuple(
                (
                    ms.name,
                    _refresh_source(
                        album_dir,
                        ms,
                        exiftool=et,
                        force=force,
                        which=which,
                    ),
                )
                for ms in sources
            ),
        )


@dataclass(frozen=True)
class _SourcePlan:
    """What a per-source refresh has to do, computed before any I/O."""

    existing: ExifCache
    current_files: Mapping[str, str]  # cache key -> album-relative path
    keys_to_refresh: tuple[str, ...]
    stale_keys: frozenset[str]

    @property
    def is_noop(self) -> bool:
        return not self.keys_to_refresh and not self.stale_keys


def _load_current_cache(album_dir: Path, ms: MediaSource) -> ExifCache:
    """Load the cache, discarding it when it predates the current layout."""
    cache = load_exif_cache(album_dir, ms.name)
    return cache if cache is not None and cache.is_current else _empty_cache()


def _empty_cache() -> ExifCache:
    return ExifCache(version=EXIF_CACHE_VERSION)


def _plan_source(album_dir: Path, ms: MediaSource, *, force: bool) -> _SourcePlan:
    # A forced refresh re-reads every file, so it never needs the old cache:
    # not loading it is what lets it replace a corrupt one.
    existing = _empty_cache() if force else _load_current_cache(album_dir, ms)
    current_files = _scan_browsable_files(album_dir, ms)
    return _SourcePlan(
        existing=existing,
        current_files=current_files,
        keys_to_refresh=tuple(
            sorted(current_files)
            if force
            else _keys_needing_refresh(current_files, album_dir, existing),
        ),
        stale_keys=frozenset(existing.files) - frozenset(current_files),
    )


def _refresh_source(
    album_dir: Path,
    ms: MediaSource,
    *,
    exiftool: ExifTagReader | None,
    force: bool,
    which: WhichFn,
) -> ExifCacheSourceResult:
    plan = _plan_source(album_dir, ms, force=force)

    if plan.is_noop:
        # Ensure the cache file exists (and is current) even when empty, so the
        # check path knows this source was processed. A forced refresh writes
        # without reading the old file, which may be corrupt.
        if force or load_exif_cache(album_dir, ms.name) != plan.existing:
            save_exif_cache(album_dir, ms.name, plan.existing)
        return ExifCacheSourceResult(
            cached=len(plan.current_files),
            refreshed=0,
            pruned=0,
        )

    return _apply_plan(album_dir, ms, plan, exiftool=exiftool, which=which)


def _apply_plan(
    album_dir: Path,
    ms: MediaSource,
    plan: _SourcePlan,
    *,
    exiftool: ExifTagReader | None,
    which: WhichFn,
) -> ExifCacheSourceResult:
    """Read EXIF for new/changed files, merge with the kept entries, and save."""
    new_entries = _read_exif_for_keys(
        plan.keys_to_refresh,
        plan.current_files,
        album_dir,
        exiftool=exiftool,
        which=which,
    )
    retained = {
        k: v
        for k, v in plan.existing.files.items()
        if k in plan.current_files and k not in plan.keys_to_refresh
    }
    save_exif_cache(
        album_dir,
        ms.name,
        ExifCache(version=EXIF_CACHE_VERSION, files={**retained, **new_entries}),
    )
    return ExifCacheSourceResult(
        cached=len(retained),
        refreshed=len(new_entries),
        pruned=len(plan.stale_keys),
    )


def cache_key(subdir: str, filename: str) -> str:
    """
    Return the cache key of a file, scoped by its directory.

    Scoping by directory keeps ``main-jpg/clip.jpg`` and ``main-vid/clip.mp4``
    (same stem, different media) from colliding.
    """
    return f"{subdir}/{Path(filename).stem}"


def _scan_browsable_files(album_dir: Path, ms: MediaSource) -> dict[str, str]:
    """
    Scan browsable directories and return ``{cache_key: relative_path}``.

    Scans ``{name}-jpg/`` and ``{name}-vid/`` (the directories used for
    EXIF date checking).
    """
    return {
        cache_key(subdir, filename): f"{subdir}/{filename}"
        for subdir in (ms.jpg_dir, ms.vid_dir)
        for filename in list_files(album_dir / subdir)
    }


def _keys_needing_refresh(
    current_files: Mapping[str, str],
    album_dir: Path,
    cache: ExifCache,
) -> list[str]:
    return sorted(
        key
        for key, rel_path in current_files.items()
        if _needs_refresh(key, album_dir / rel_path, cache)
    )


def _needs_refresh(key: str, file_path: Path, cache: ExifCache) -> bool:
    entry = cache.files.get(key)
    return entry is None or (
        file_path.is_file() and entry.mtime != file_path.stat().st_mtime
    )


def _read_exif_for_keys(
    keys: tuple[str, ...],
    current_files: Mapping[str, str],
    album_dir: Path,
    *,
    exiftool: ExifTagReader | None,
    which: WhichFn,
) -> dict[str, ExifCacheEntry]:
    files = [album_dir / current_files[key] for key in keys]
    metadata = get_metadata(
        files,
        [*TIMESTAMP_TAGS, *POSITION_TAGS],
        exiftool=exiftool,
        which=which,
    )
    return {
        key: _build_entry(current_files[key], file.stat().st_mtime, file_metadata)
        for key, file, file_metadata in zip(keys, files, metadata, strict=True)
    }


def _build_entry(
    rel_path: str,
    mtime: float,
    metadata: Mapping[str, object],
) -> ExifCacheEntry:
    timestamp = extract_timestamp(metadata, TIMESTAMP_TAGS)
    position = extract_position(metadata)
    return ExifCacheEntry(
        mtime=mtime,
        file_name=rel_path,
        timestamp=timestamp.isoformat() if timestamp is not None else None,
        latitude=position.latitude if position is not None else None,
        longitude=position.longitude if position is not None else None,
    )
