# photree

![Stable Version](https://img.shields.io/pypi/v/photree?label=stable)
![Pre-release Version](https://img.shields.io/github/v/release/iglootools/photree?label=pre-release&include_prereleases&sort=semver)
![Python Versions](https://img.shields.io/pypi/pyversions/photree)
![Download Stats](https://img.shields.io/pypi/dm/photree)
![GitHub Stars](https://img.shields.io/github/stars/iglootools/photree)
![License](https://img.shields.io/github/license/iglootools/photree)
![CI Status](https://github.com/iglootools/photree/actions/workflows/preflight.yml/badge.svg?branch=main)

A CLI tool to import, organize, verify, and export iOS photo albums as plain
directories — preserving originals, edits, and sidecars without any proprietary
database.

[![asciicast](https://asciinema.org/a/k5OGXUFoUjF2SKSf.svg)](https://asciinema.org/a/k5OGXUFoUjF2SKSf)

<!-- toc -->
**On this page**

- [Main Use Cases](#main-use-cases)
- [Non-Goals](#non-goals)
- [Known Limitations](#known-limitations)
- [Philosophy](#philosophy)
- [Related Projects](#related-projects)
- [Installation](#installation)
- [Usage](#usage)
- [Features](#features)
- [Reference](#reference)
- [Contribute](#contribute)
<!-- tocstop -->

## Main Use Cases

- **Import iOS photos** into organized album directories, preserving originals,
  edits, and AAE sidecars from macOS Image Capture
- **Browse and curate** using the `main-img/`, `main-jpg/`, and `main-vid/`
  directories — the best version of each photo/video, ready to view
- **Organize a whole gallery** by
  [events, eras, themes and selections](https://github.com/iglootools/photree/blob/main/docs/features.md#collections),
  by who was there and by the
  [faces](https://github.com/iglootools/photree/blob/main/docs/features.md#face-detection-and-clustering)
  in the photos, and browse it as one tree of links
- **Keep GPS tracks** of your outings
  [beside the albums](https://github.com/iglootools/photree/blob/main/docs/features.md#gps-tracks)
  they belong to
- **Share albums** by exporting JPEG-compatible versions to cloud sync folders
  (MEGAsync, Syncthing, etc.) or external drives
- **Back up to external volumes** with full album structure (originals + edits +
  sidecars) using symlinks or hardlinks to save disk space
- **Verify album integrity**: structure, names and dates, and copied browsable
  files compared byte by byte with the archive, with actionable fix suggestions

## Non-Goals

- **Not a photo viewer or editor.** photree organizes files on disk — use your
  favorite viewer (Finder, feh, etc.) to browse `main-img/` or `main-jpg/`.
- **Not a photo management database.** There is no catalog, index, or metadata
  database. Albums are plain directories, readable by any tool.
- **Not a cloud service.** photree exports to directories — pair it with your
  own sync tool (MEGAsync, Syncthing, rsync, etc.).
- **Not cross-platform for import.** The import pipeline requires macOS (`sips`
  for HEIC-to-JPEG conversion). Exported albums are portable.

## Known Limitations

- **macOS required for import.** The `sips` tool (included with macOS) is used
  for HEIC/DNG-to-JPEG conversion. Import is not supported on Linux. Exported
  albums work everywhere.
- **Device-aware import for iPhones only.** iPhone media is imported from macOS
  Image Capture, following its conventions (IMG_\* naming, AAE sidecars, IMG_E\*
  edits). Files from any other camera are imported as they are, as a std media
  source, without device-specific handling.
- **No EXIF-based organization.** Album names and dates are derived from
  directory names (YYYY-MM-DD convention), not from EXIF metadata.

## Philosophy

- **Plain directories, no lock-in.** Albums are standard filesystem directories.
  No database, no proprietary format. You can always `ls`, `cp`, `rsync`, or
  browse with any tool.
- **Preserve everything, organize intelligently.** Originals, edits, and
  sidecars are archived under `ios-<name>/` (or `std-<name>/`). The `main-*`
  directories provide a clean, browsable view without losing source material.
- **Explicit over magic.** Every operation has a dry-run mode. Destructive fixes
  require explicit flags. The tool tells you what it would do before doing it.
- **Composable with existing tools.** photree handles album structure — pair it
  with rsync for backups, MEGAsync for cloud sync, or any viewer for browsing.

## Related Projects

- [Apple Photos](https://www.apple.com/macos/photos/) — Apple's built-in photo
  manager. Great for editing, but uses a proprietary database. photree is for
  people who want plain directories.
- [Immich](https://immich.app/) / [PhotoPrism](https://www.photoprism.app/) —
  Self-hosted photo management with a web UI. A good complement if you want a
  browsable gallery on top of your photree albums.
- [immich-go](https://github.com/simulot/immich-go) — CLI tool to bulk-upload
  photos to Immich. Can be used to upload photree albums.
- [rsync](https://rsync.samba.org/) / [Syncthing](https://syncthing.net/) /
  [MEGAsync](https://mega.io/) — File sync tools. photree exports to directories
  that these tools can sync.
- [ExifTool](https://exiftool.org/) — Metadata extraction and editing. Useful
  alongside photree for EXIF-based workflows.

## Installation

See
[docs/installation.md](https://github.com/iglootools/photree/blob/main/docs/installation.md).

## Usage

See
[docs/usage.md](https://github.com/iglootools/photree/blob/main/docs/usage.md).

## Features

See
[docs/features.md](https://github.com/iglootools/photree/blob/main/docs/features.md)
for the full feature list.

## Reference

- [docs/cli-reference.md](https://github.com/iglootools/photree/blob/main/docs/cli-reference.md)
  — every command and option
- [docs/config-reference.md](https://github.com/iglootools/photree/blob/main/docs/config-reference.md)
  — every config field, with
  [example configs](https://github.com/iglootools/photree/tree/main/docs/config-examples)
- [docs/domain.md](https://github.com/iglootools/photree/blob/main/docs/domain.md)
  — galleries, albums, media sources, collections and their naming conventions

## Contribute

See
[CONTRIBUTING.md](https://github.com/iglootools/photree/blob/main/CONTRIBUTING.md)
for development setup, guidelines, and the documentation of the code.
