# Domain Concepts

The ideas photree is built on: what problem it models, the things it manages
and how they relate, and the rules that decide what a valid gallery looks like.
Read this to reason about a library, or about a change to the code, at the level
of *albums, media items and collections* rather than files and YAML.

How the rules are carried out (the on-disk formats, the algorithms, what happens
when a run is interrupted) is in [internals.md](./internals.md). Step-by-step
workflows are in [usage.md](./usage.md), and every command and option in the
[CLI reference](./cli-reference.md). How the code is organized is in
[architecture.md](./architecture.md).

<!-- toc -->
**On this page**

- [The Problem Space](#the-problem-space)
- [The Model at a Glance](#the-model-at-a-glance)
- [An Album's Life](#an-albums-life)
- [Gallery](#gallery)
  - [Interrupted Operations](#interrupted-operations)
- [Album](#album)
  - [Album Naming](#album-naming)
  - [Normalized Names](#normalized-names)
  - [Portable Names](#portable-names)
  - [Date Collisions](#date-collisions)
  - [Splitting and Merging](#splitting-and-merging)
  - [Private Albums](#private-albums)
- [Identity](#identity)
- [Media Source](#media-source)
  - [Archive, Browsable, and Derived](#archive-browsable-and-derived)
- [Media Item](#media-item)
  - [Variants](#variants)
  - [iOS Variants (Image Capture)](#ios-variants-image-capture)
- [Importing](#importing)
- [Collection](#collection)
  - [Collection Naming](#collection-naming)
  - [Members](#members)
  - [Lifecycle](#lifecycle)
  - [Strategy](#strategy)
  - [Valid Combinations](#valid-combinations)
  - [Members Fall Within the Collection's Date](#members-fall-within-the-collections-date)
  - [Private Tag Virality](#private-tag-virality)
  - [No Membership Cycles](#no-membership-cycles)
- [GPS Track](#gps-track)
- [Derived Views](#derived-views)
  - [Browsable Tree](#browsable-tree)
  - [Faces](#faces)
- [Checks](#checks)
  - [EXIF Date Matching](#exif-date-matching)
- [Exporting](#exporting)
  - [Link Mode](#link-mode)
- [Glossary](#glossary)
  - [Abbreviations in the code](#abbreviations-in-the-code)
<!-- tocstop -->

## The Problem Space

photree keeps a personal photo library as plain directories, without a
database. Four consequences shape the whole domain:

- **The files are the library.** There is no catalog to rebuild a library
  from, so everything photree knows lives in directory names and small YAML
  files under `.photree/`. A library stays readable with `ls`, and survives
  photree.
- **Nothing captured is ever lost or regenerated.** The originals, the edits
  made on the phone and the sidecars that describe them are kept as Image
  Capture exported them, in an [archive](#archive-browsable-and-derived).
  Everything a person browses or shares is derived from it, and can be rebuilt.
- **Names carry meaning; IDs carry identity.** An album's name says when it
  happened and what it was, so a person can sort and read it. Things refer to
  each other by [ID](#identity) instead, so a rename breaks nothing.
- **When in doubt, photree refuses.** A gallery is the only copy of someone's
  photos. Ambiguous names, colliding files and interrupted operations stop the
  command with an explanation, rather than letting photree guess.

## The Model at a Glance

```mermaid
graph LR
    gallery["Gallery"]
    album["Album<br/><i>one event, day or period</i>"]
    ms["Media source<br/><i>one person or device</i>"]
    item["Media item<br/><i>image or video</i>"]
    col["Collection<br/><i>a grouping</i>"]
    gps["GPS track<br/><i>one outing</i>"]

    gallery -- "albums/" --> album
    gallery -- "collections/" --> col
    gallery -- "gps-tracks/" --> gps
    album -- "1..n" --> ms
    ms -- "0..n" --> item
    col -. "by ID" .-> album
    col -. "by ID" .-> item
    col -. "by ID" .-> col
```

- A **gallery** is the root of a library. It holds albums and collections.
- An **album** is the unit of organization: the photos and videos of one event,
  day or period, named after its date and title.
- An album is fed by one or more **media sources**, each the archive of one
  person's or one device's photos.
- A media source holds **media items**, images and videos, each of which may
  exist as several files, its **variants**.
- A **collection** groups albums, media items and other collections without
  moving or copying them: it lists their IDs.
- A **GPS track** holds the recordings of one outing. See
  [GPS Track](#gps-track).

## An Album's Life

1. **Fill it.** `album import` copies media into a new or existing album
   directory: an iPhone's photos from a macOS Image Capture folder, picked by a
   list of filenames, or any other camera's files. See [Importing](#importing).
2. **Derive the views.** The same import (or `album refresh`) builds the
   browsable directories, their JPEG copies and the caches photree reads
   later.
3. **Curate.** Deleting a photo from the browsable directory is how a person
   says "not this one"; `album fix --rm-upstream` carries the deletion back to
   the archive.
4. **Place it in the gallery.** `gallery import` moves the finished album under
   `albums/YYYY/`, where collections, the browsable tree and face clustering
   see it.
5. **Keep the gallery consistent.** `gallery refresh` maintains the
   collections that album names imply, rebuilds the browsable tree, and
   clusters faces. A command that changes an album already in the gallery ends
   with the same refresh, so photos can keep being added there.
6. **Check it.** The check commands verify names, structure, the archive
   against its views, and capture dates. See [Checks](#checks).
7. **Share or back it up.** Export mirrors albums into a share directory. See
   [Exporting](#exporting).

## Gallery

A gallery is a directory marked by `.photree/gallery.yaml`, with three managed
subtrees:

- `albums/YYYY/<album-name>/`: albums, under the year of their date.
- `collections/YYYY/<collection-name>/`: dated collections, under their start
  year; dateless collections directly under `collections/`.
- `gps-tracks/YYYY/<gps-track-name>/`: GPS tracks, under the year they started.

Content placed elsewhere in the gallery is not managed by photree. Gallery-wide
settings (the link mode, face detection) live in `gallery.yaml`.

Albums can also live outside a gallery: the `album` and `albums` commands work
on any album directory. Importing into the gallery is what makes an album part
of its collections, browsable tree and face clusters.

Most operations come in three scopes:

| Scope | Operates on |
|-------|-------------|
| `album <op>` | one album directory |
| `albums <op>` | a set of album directories, scanned or listed; no gallery needed |
| `gallery <op>` | every album, collection and GPS track in a gallery |

### Interrupted Operations

One command changes a gallery, or an album outside one, at a time. A command
that fails puts back what it was changing. One that is **killed** partway holds
the gallery or the album: every other command that changes it refuses until the
user **resumes** the killed command or **rolls it back**, with
`photree command-log`. Commands that only read go on working.

An operation that moves whole albums or collections (a reimport, a collection
refresh, a batch rename) parks them in the gallery's **staging area**,
`<gallery>/.photree/staging/`, where discovery does not look. One left there,
hidden from the gallery, is **stranded**: it happens when the user gives up on
an interrupted command (`photree command-log discard --unsafe`). No command
changes the gallery until each is **moved back** to where its name says it
belongs, or **deleted**, when it is a stale copy of something the gallery
already holds.

How each operation stays safe is in
[internals.md — Staying Consistent When a Run Fails](./internals.md#staying-consistent-when-a-run-fails).

## Album

An album is a directory holding `.photree/album.yaml` and at least one media
source. It has two kinds of identity:

- Its **name**, which says when it happened, what it was, and optionally its
  series, location and tags. People read and sort it.
- Its **ID**, assigned by `album import` or `album init` and kept across
  renames and reimports. Everything else refers to the album by its ID. See
  [Identity](#identity).

### Album Naming

```text
DATE - [PART - ] [Series - ] Title [@ Location] [tags]
```

**DATE** (required): one precision, or a range between any two:

| Precision | Example |
|-----------|---------|
| Year | `2024` |
| Month | `2024-07` |
| Day | `2024-07-14` |
| Year range | `2024--2025` |
| Month range | `2024-07--2024-08` |
| Day range | `2024-07-14--2024-07-16` |
| Mixed-precision range | `2024-07--2024-08-03`, `2024--2024-07` |

The date must exist (`2024-02-30` is rejected), and a range must not end before
it starts. Older forms (`2024-07-14-16`, a comma-separated list of days) are
rejected with a message naming the current form.

**PART** (optional): exactly two digits, `01`, `02`, …, splitting one day into
several albums. Only a single-day date takes a part. A number of any other
length right after the date (`1`, `001`) is rejected rather than read as a
series.

**Series** (optional): groups related albums, such as the days of a trip.
Contiguous albums sharing a series form an
[implicit collection](#lifecycle).

**Title** (required): free text, not empty.

**Location** (optional): free text after ` @ `, which may contain commas
(`Banff NP, AB, CA`).

**Tags** (optional): one bracketed group at the end. Only `private` is allowed
today.

Constraints:

- **` - ` separates the fields**, so it never appears inside the series or the
  title; a hyphenated word without the spaces is fine. A dash spaced on one side
  only (`01- Hiking`, `Canada Trip -Hiking`) is rejected: it would otherwise be
  read as title text, silently losing the part or the series. An arrow
  (`Banff → Jasper`) is not a separator and is fine.
- **`@` is reserved** for the one ` @ ` between the title and the location, and
  appears nowhere else.
- **One tag group**, at the very end; a series must not end with a bracketed
  group, which would read as tags once the series names a collection.
- **Canonical form**: the name must be exactly what photree writes back from
  its parts, with single ` - ` separators, in the order above.
- **Normalized text**: see [Normalized Names](#normalized-names).
- **At most 255 bytes** in UTF-8, the filesystem's limit for one name.
- **Portable**: none of `:` `<` `>` `\` `|` `?` `*`, no control character, and
  no dot at the end: see [Portable Names](#portable-names).

```text
2024-07-14 - Hiking the Rockies
2024-07-14 - 01 - Hiking the Rockies
2024-07-14 - 01 - Canada Trip - Hiking the Rockies
2024-07-14 - Hiking the Rockies @ Banff NP, AB, CA
2024-07-14 - 01 - Canada Trip - Hiking the Rockies @ Banff NP, AB, CA
2024-07--2024-08 - Summer Road Trip
2024 - Family Photos
2024-07-14 - Hiking the Rockies [private]
```

#### Why the name, not EXIF, holds the date

Capture dates are wrong more often than people expect: cameras with an unset
clock, scans, photos received from others, time zones. The name is what a
person chose and can read, so it is the source of truth, and EXIF only
*verifies* it (see [EXIF Date Matching](#exif-date-matching)).

### Normalized Names

The same words can be typed several ways: `->` or `→`, `'` or `’`, `National
Park` or `NP`. Two spellings sort apart, are not found by one search, and split
a series into two collections. So a name has one normalized form, and photree
knows how to write it.

**The text rules** hold for every album and collection name:

| Rule | Example |
|---|---|
| An arrow is one character, with a space on each side | `Banff -> Jasper` → `Banff → Jasper` |
| Quotes and apostrophes are one character, `'` | `L’été` → `L'été`, `Pot du "nouveau"` → `Pot du 'nouveau'` |
| `…` is three dots | `Wait…` → `Wait...` |
| A long dash inside a word is a hyphen | `Paris–Lyon` → `Paris-Lyon` |
| One space at a time, a plain one, none before a comma nor inside parentheses, one after a comma | `Banff ,AB` → `Banff, AB` |
| No invisible character | |
| Accents are composed (Unicode NFC) | |

- A long dash **beside a space** is reported, and left to you: written ` - `, it
  would separate two fields.
- A name that differs **only by the form of its accents** is not an error. HFS+
  and exFAT disks store the decomposed form whatever they are given, and photree
  reads both as one name. It writes the composed form when it names something.
- The space French puts before `!` is kept: names are in any language.

**The replacements** are a gallery's own, kept in its settings:

- `name-replacements` replaces whole words of a series, title or location, such
  as `National Park` by `NP`.
- `location-replacements` replaces a whole place of a location, between commas,
  such as `Alberta` by `AB`. The word `Alberta` in a title stays.

A name that is not normalized fails the checks and stops `gallery refresh`,
like any other naming issue. `gallery fix --normalize-names` renames every album
and collection at once, and `gallery import --normalize-names` imports an album
under its normalized name.

**Name suggestions** (`gallery list-name-suggestions`) go further, by comparing
the names of a gallery with each other: a title or a place spelled two ways, a
place whose location ends differently from one album to the next, a series or a
location the title repeats. They are guesses, so no check fails on them.

### Portable Names

A gallery is copied to other disks and to cloud storage, and some of them refuse
names that macOS and Linux accept. So the name of an album, a collection, a GPS
track, a [media source](#media-source), or a folder that groups any of them in
the gallery, cannot hold:

| Not allowed | Why |
|---|---|
| `:` | Windows refuses it, and rclone cannot open a folder of MEGA with one in its name |
| `<` `>` `\` `\|` `?` `*` and control characters | Windows refuses them, on its own drives and through WSL2 |
| A dot or a space at the end | Windows drops it |
| `CON`, `NUL`, `COM1` and the like, which only a name without a date can be | Windows reads them as devices |

photree reports these and leaves the new name to you, as only you know what the
`:` stood for: often a comma does, but ` - ` would separate two fields. Windows
refuses `"` too: `--normalize-names` replaces it by `'` in the name of an album
or a collection, and it is reported in the others.

### Date Collisions

Non-private single-day albums on the same date must be told apart by their
part numbers. `2024-07-14 - Hiking` and `2024-07-14 - Dinner` collide, as do
two albums that share a part; `2024-07-14 - 01 - Hiking` and
`2024-07-14 - 02 - Dinner` do not.

Collisions block `gallery refresh` and `gallery import`, across the whole
gallery and the import batch, and `album import` / `albums import` against the
albums beside the one being imported.

**Why:** photree orders albums by name, and a series groups albums that are
contiguous in that order. Part numbers give a day's albums their order;
without them, two albums of one day sort by whatever text follows the date, and
a series could be split into separate runs, and collections, by an unrelated
album that sorts between them.

### Splitting and Merging

An album can be split into several, for instance to fit the number of photos a
sharing site accepts, and several can be merged into one.

**A split** counts the media of one media source, `main` unless another is
named, or of all of them together. When they are over the maximum, it cuts the
album by capture time, into as few albums of about the same size as possible.
The media sources that are not counted follow the same cuts.

| Album | Cut | The new albums' dates |
|---|---|---|
| One day | Between any two photos | The same day, numbered with [parts](#album-naming): from `01`, or from the album's own part |
| Longer | Between two days only | The days each one holds: `2024-07-14--2024-07-20` may give `2024-07-14--2024-07-16` and `2024-07-17--2024-07-19` |

A day that is over the maximum by itself stays whole. It is then an album of one
day, which can be split again, into parts.

**A merge** takes albums listed one by one. The first one listed stays: the
others' media join it, then they are deleted. It keeps its series, title and
location, and its date is extended to cover them all. It keeps a part number
only while its day has other albums to be told apart from.

In both, the first album keeps its ID, and media keep theirs. A manual
collection that listed the album split lists all of the new ones, and one that
listed a merged album lists the one it went into.

**Why:** a day's albums are told apart by parts, so a day can be cut anywhere.
Longer albums have no parts, so only their dates tell them apart, and two
albums sharing a day could not be put in order.

### Private Albums

An album tagged `[private]` holds content that must not mix with public
content. It is rendered under `browsable/private/`, may only join private
collections (see [Private Tag Virality](#private-tag-virality)), and is exempt
from date collisions: its numbering is its own.

When a day's albums are numbered:

- A private part corresponds to the public part of the same number
  (`01 [private]` is the private side of public `01`).
- Gaps are expected: only parts with private content get a private album.
- A private album may be unnumbered even when the public ones are numbered, as
  a catch-all for the day.

## Identity

Albums, collections, images, videos and GPS tracks have IDs, so references
survive renames. Each ID has two forms:

- **Internal**: a UUID v7, stored in the YAML files
  (`0192d4e1-7c3f-7b4a-8c5e-f6a7b8c9d0e1`). Time-ordered by creation.
- **External**: `<type>_<base58 of the UUID's 16 bytes>`, shown by the CLI and
  accepted as input. Base58 uses the Bitcoin alphabet, which leaves out `0`,
  `O`, `I` and `l`, so an ID read aloud or retyped is not misread. The encoded
  part is 21 or 22 characters.

| Object | Prefix | Internal ID | External ID |
|---|---|---|---|
| Album | `album` | `0192d4e1-7c3f-7b4a-8c5e-f6a7b8c9d0e1` | `album_CGfDJFYCKgz6rNJ9eFo1i` |
| Collection | `collection` | `0192d4e2-1a2b-7c3d-8e4f-5a6b7c8d9e0f` | `collection_CGfDMEPKu7aNPmmP2G8JJ` |
| Image | `image` | `0192d4e3-2b3c-7d4e-9f50-6b7c8d9e0f1a` | `image_CGfDSPG1kqJnKy1yi8JA5` |
| Video | `video` | `0192d4e3-2b3c-7d4e-9f50-6b7c8d9e0f1b` | `video_CGfDSPG1kqJnKy1yi8JA6` |
| GPS track | `gps-track` | `0192d4e4-3c4d-7e5f-a061-7c8d9e0f1a2b` | `gps-track_CGfDXY8hcYzXeZjaxPrrn` |
| GPS recording | `gps-recording` | `0192d4e4-3c4d-7e5f-a061-7c8d9e0f1a2c` | `gps-recording_CGfDXY8hcYzXeZjaxPrro` |

The rules IDs follow:

- **An ID is unique within a gallery.** A copied album or collection directory
  carries its original's ID, so the two are the same object to photree until
  one gets a new ID (`album fix --new-id`). The checks report duplicates, and
  the browsable tree refuses to render either.
- **A reference may dangle.** A collection can list an ID that no longer
  resolves (an album deleted, a media item renumbered). It is reported, never
  repaired, since only the user knows what it should point to.
- **A media ID follows its key**, the item's image number or filename stem. A
  new key gets a new ID, a key that disappears loses its ID, and `album
  mv-media` carries the IDs of the items it moves. Deleting a file and importing
  it again gives it a new ID; so does a re-export from Image Capture that
  renumbers files, which breaks every collection reference to those items.
- **Two items holding one ID** (a copied file) are separated by the next
  refresh: the first keeps the ID, the others get new ones.

## Media Source

A media source is a named archive within an album: the contribution of one
person or one device. An album usually has one, `main`; a shared trip might add
`bruno` (another iPhone) and `nelu` (a friend's camera).

| | iOS source | std source |
|---|---|---|
| Archive directory | `ios-<name>/` | `std-<name>/` |
| Origin | macOS Image Capture, from an iPhone | any other camera, shared files |
| Media item key | **image number** (`0410` in `IMG_0410.HEIC`) | **filename stem** (`DSC_1234` in `DSC_1234.JPG`) |
| Filename conventions | `IMG_`, `IMG_E`, `IMG_O` | none |
| Sidecars, Live Photos | yes | no |
| iOS-specific checks and fixes | yes | no |

A directory is a media source only when it holds `orig-img/` or `orig-vid/`.
A name backs one source only: `ios-bruno/` and `std-bruno/` would share
`bruno-img/` and the `bruno` media IDs, so an album holding both is an error,
and import refuses to create one. The name follows the rules of
[Portable Names](#portable-names), as directories and files are named after it.

### Archive, Browsable, and Derived

Each media source has three tiers:

- **Archive** (`ios-<name>/`, `std-<name>/`): the source of truth. Every
  original, edit and sidecar, in `orig-img/`, `edit-img/`, `orig-vid/` and
  `edit-vid/`. Nothing here is ever generated.
- **Browsable** (`<name>-img/`, `<name>-vid/`): the *best variant* of each
  item, the edit when there is one, otherwise the original. Built from the
  archive, by default as hardlinks that cost no space.
- **Derived** (`<name>-jpg/`): each browsable image as a JPEG, for sharing and
  compatibility.

The browsable and derived tiers, and the caches under `.photree/cache/`, are
rebuilt from the archive by `album refresh`, which is why the `archive` export
layout is a complete backup.

A browsable or derived directory can **need a rebuild**: a refresh was
interrupted while rebuilding it, or failed to convert some JPEGs. It is missing
files the archive has, so it is never trusted as the user's curation: the
album check fails, `--rm-upstream` refuses the album, and `album refresh`
rebuilds it.

#### Curating by deletion

Deleting a file from `<name>-img/`, `<name>-vid/` or `<name>-jpg/` is how a
person curates; `album fix --rm-upstream` carries the deletion back to the
archive, every variant of the item included. Only clear deletions count: a
missing directory, or one to rebuild, never reads as "delete everything", and a
run that would empty an archive is refused unless `--force` is given. A Live
Photo is deleted only once both its image and its video are gone from
`<name>-img/`. The exact rules are in
[internals.md — Browsable directories](./internals.md#browsable-directories).

## Media Item

A media item is one photo or video, identified within its media source by its
**key**: one key, one ID, however many files represent it.

- **Image**: HEIC, HEIF, DNG, JPEG or PNG. A Live Photo is an image whose
  companion video travels with it.
- **Video**: a standalone video. MOV for iOS; AVI, MOV, MP4 or WMV for std.

### Variants

| Variant | Where | Description |
|---|---|---|
| Original | `orig-img/`, `orig-vid/` | the file as captured |
| Edited | `edit-img/`, `edit-vid/` | the result of edits made on the device |
| Sidecar | beside its file (iOS) | `.AAE` file describing the edits |
| Browsable | `<name>-img/`, `<name>-vid/` | the best of original and edited |
| JPEG | `<name>-jpg/` | the browsable image as a JPEG |

- **One key holds one original and at most one edit.** Each variant has one
  home directory; a file in the wrong one is reported by the check, and
  `fix-ios` moves it.
- **An edit needs an original** of the same key and kind (image or video).
  Without one, the edit is left out of the browsable directory and
  `album fix --rm-orphan` deletes it, with every other file of that key. For a
  std source, where the edit may be the only copy of the photo, import refuses
  it and the check reports it.
- **Format pairs of one capture** keep one file: a DNG with its processed image
  keeps the DNG, and an edit saved as both HEIC and JPEG keeps the HEIC. In the
  browsable directory, a DNG wins over a HEIC, which wins over the others,
  between which the first by name wins.

### iOS Variants (Image Capture)

Image Capture names an iPhone's files by convention, which photree preserves:

| File | Is | Archive directory |
|---|---|---|
| `IMG_0410.HEIC` (or `.JPG`, `.DNG`, `.MOV`) | the original | `orig-img/`, or `orig-vid/` for a video |
| `IMG_0410.AAE` | the original's sidecar (usually present, not guaranteed) | beside the original |
| `IMG_E0410.HEIC` (or `.JPG`, `.MOV`) | the edit | `edit-img/`, or `edit-vid/` for a video |
| `IMG_O0410.AAE` | the edit's sidecar | beside the edit |

- **The format follows the camera setting**: HEIC for "High Efficiency", JPEG
  for "Most Compatible" (some front-camera photos are JPEG either way), DNG for
  ProRAW, whose edits are JPEG.
- **A Live Photo** is an image and a video with the same number in Image
  Capture (`IMG_0410.HEIC` + `IMG_0410.MOV`). Picking either imports both; they
  are stored together in `orig-img/` (edits in `edit-img/`), and the video
  appears in `<name>-img/`, not `<name>-vid/`.
- **A video alone in `orig-img/`**, with no image of its number, is a
  standalone video in the wrong place: the check reports it.

## Importing

Media reaches photree in two steps.

**1. Into an album** (`album import`, `albums import`). The album holds one
**staging entry** per media source to fill, named
`to-import-{ios,std}-<media-source>`:

- **iOS: a selection.** A list of filenames, not the files: a
  `to-import-ios-<name>/` directory (typically exported from Apple Photos, read
  only for its names), a `to-import-ios-<name>.csv`, or both. Because only names
  matter, a selection can come from anywhere: Photos, a script, a phone, an
  LLM. Each name is matched against the Image Capture folder by **image number
  and kind**, and the matching item is imported with all its variants and
  sidecars.
- **std: the files themselves**, in `orig/` and optionally `edit/`, copied into
  `std-<name>/` and split into images and videos. Every edit needs an original
  of the same stem and kind.

The rules import enforces:

- **A key is imported once.** A key already in the archive is a collision,
  refused before anything is copied, since importing it again would overwrite
  or duplicate it. When the staged files are byte-identical to the archive's,
  they were staged again, and the message says to remove them.
- **One number, one capture.** Several originals or edits for one image number
  in Image Capture (an AirDropped photo next to an iPhone's, a counter that
  wrapped) refuse the import: picking one would silently lose the other. Only
  the format pairs of one capture are taken as one.
- **Nothing is left behind silently.** Anything in a std staging entry that
  would not be copied (a stray file, a subdirectory) refuses the import, so the
  user moves it rather than loses it.

A staging entry is consumed once its media is in the archive. The details are
in [internals.md — Album Import](./internals.md#album-import).

**2. Into the gallery** (`gallery import`). The finished album is placed under
`albums/YYYY/<album-name>/`. Its ID tells photree whether it is already in the
gallery, even under a new name. A **reimport** (`--reimport`) replaces its
media while keeping its ID and its media IDs, and is refused, unless forced,
when the gallery copy holds files it would lose. See
[internals.md — Gallery Import](./internals.md#gallery-import).

## Collection

A collection groups albums, media items and other collections: a "Canada Trip"
spanning several album days, or a curated "Best of 2024". Members are
referenced by ID, never copied.

### Collection Naming

```text
[DATE - ] Title [@ Location] [tags]
```

The date is optional: some collections have none. When present, it follows the
album date grammar, ranges included. Title, location and tags follow the album
rules, and are checked the same way: `collection init` refuses an invalid name,
the checks report one, and `gallery refresh` stops on one.

A collection is classified along three independent axes: **members**,
**lifecycle** and **strategy**.

### Members

How membership is decided:

- **`manual`**: members are listed explicitly, with `collection import`. Any
  member type: albums, collections, images, videos.
- **`smart`**: members are computed by `gallery refresh`. Only albums and
  sub-collections, never images or videos, and `collection import` is refused.
  A smart collection without a date gets no members.

### Lifecycle

Who owns the collection's existence:

- **`explicit`**: created and deleted by the user.
- **`implicit`**: derived from album [series](#album-naming); created, renamed
  and deleted by `gallery refresh`. Albums sorted by name form **runs**: each
  contiguous run of one series is one collection, named after the run's date
  range, so a series interrupted by other albums makes one collection per run.
  Private albums in a run are left out (a run of only private albums makes no
  collection), since an implicit collection's name carries no tag and so is
  always public. Two runs that would get the same name stop the refresh.

`collection metadata set --lifecycle <lifecycle>` converts a collection,
inferring what the new lifecycle needs: going implicit makes it smart, by
album series; going explicit freezes its current members as a manual
collection. On the next `gallery refresh`, album names follow:

- **Implicit → explicit**: the explicit collection now owns the grouping, so
  the series is redundant. The refresh strips it from the names of the
  collection's own albums whose series is its title
  (`2024-07-14 - 01 - Canada Trip - Hiking` becomes
  `2024-07-14 - 01 - Hiking`). It does so on every refresh, not only after a
  conversion; albums outside the collection keep their series.
- **Explicit → implicit**: the collection's title is added back as the series
  of its albums (`2024-07-14 - 01 - Hiking` becomes
  `2024-07-14 - 01 - Canada Trip - Hiking`).

Once an implicit collection's albums carry its series, the names are the source
of truth: removing the series from one album takes it out of the collection on
the next refresh. Removing it from every album at once reads as a fresh
conversion and is undone; to dissolve an implicit collection, delete its
directory as well.

An implicit collection keeps its ID when its date range changes (albums added
or removed) or when its series is renamed, but not when both change before one
refresh: it is then replaced by a new collection with a new ID.

### Strategy

The rule that selects members:

- **`import`**: listed by the user with `collection import`. The default for a
  manual collection.
- **`date-range`**: every album and collection whose date range lies
  **entirely within** the collection's; overlap is not enough. The default for
  a smart explicit collection.
- **`album-series`**: the albums of one contiguous series run. The strategy of
  every implicit collection.
- **`chapter`**: like `date-range`, but chapters must not overlap one another
  anywhere in the gallery. Ranges include both ends, so consecutive chapters
  end and start on adjacent days. Chapters divide a life into periods
  (`2019--2022 - Living in Montreal`).

### Valid Combinations

| members | lifecycle | strategy | Description |
|---------|-----------|----------|-------------|
| manual | explicit | import | listed by the user |
| smart | explicit | date-range | filled by date containment |
| smart | explicit | chapter | filled by date containment; no overlap with other chapters |
| smart | implicit | album-series | filled from one album series run |

Any other combination is refused by `collection init` and
`collection metadata set`, and reported by `collection check`.

### Members Fall Within the Collection's Date

A dated collection, manual ones included, must contain the date of every dated
album and collection it lists. A 2023 album in `2024 - Best of 2024` is
reported by the check.

**Why:** a collection's date is a claim about its contents, and the browsable
tree files the collection by it.

### Private Tag Virality

The `[private]` tag is viral: private content only lives inside private
collections.

- **A non-private collection** never holds a private member: a private album, a
  private sub-collection, or media from a private album. `collection import`
  refuses one, the check reports one, and a non-private smart collection leaves
  them out.
- **A private smart collection** holds only private members.
- **A private manual collection** may list public members: the tag protects the
  collection, not its contents.

### No Membership Cycles

A collection never contains itself, directly or through sub-collections, since
the browsable tree nests each sub-collection inside its parent and a cycle
would make it infinite.

- **`collection import`** refuses a member that would close a cycle.
- **A smart collection** leaves out any collection that already contains it,
  as well as another date-derived collection with exactly its range, which
  would list it back.
- **The check** reports a manual list that closes one.

## GPS Track

A GPS track is a directory for one outing, such as a hike, holding every
recording of it: the file of a GPS receiver, and perhaps the same hike exported
from an app, in another format. A gallery keeps them beside its albums, since an
outing may have several albums, or none: every outing can be kept.

- **Its name says what the recordings do**:
  `20240714T133000Z - hiking - 6h40 - 13.4km - 980m` started on July 14 at 13:30
  UTC, lasted 6 h 40 min from start to end, and went up 980 m in all. What the
  recordings do not say is left out. A refresh writes the name again when they,
  or the activities, change, so it needs no upkeep. The user's own words go in
  the `title` of its metadata.
- **Its recordings are the files of its directory**, under the names they had.
  They record the same outing: an import puts a recording that starts at the
  same second as another beside it, and any other in a track of its own.
- **The track and each recording have an ID.** A curated file can then say
  which outing an album shows, or which recording a figure comes from. In an
  album's `.photree/curated/activities.yaml`, the `gps-track` of an entry of the
  `recorded` list holds such an ID, and `gallery check` reports one that leads
  nowhere.
- **Each recording says what was done, when, and how far.** photree reads it
  once and keeps the answer beside the recording's ID, so nothing has to be
  copied into an album. It reads FIT, GPX, TCX, KML and KMZ. When a watch had
  the wrong activity, the `activities` of the track correct it.
- **Where a file is put says which albums it is of**, never its time. The
  recordings in the `to-import-gps-tracks/` of an album are linked to it, and to
  the albums of the same series on the same day: a bike ride to the trailhead
  and the hike that follows may be two recordings and three albums. An album
  without a series gets its own only. A link the user removes stays removed.
- **No export includes them**: they show where a person lives and goes.

## Derived Views

### Browsable Tree

`gallery refresh` generates `browsable/` at the gallery root: a navigable view
of the whole gallery, made of relative symlinks. It splits content into
`public/` and `private/`, files albums by year and collections by year, as
all-time (dateless) or by chapter, and nests each collection's members inside
it. It is derived entirely, and rebuilt on every refresh. See
[internals.md — The `browsable/` Tree](./internals.md#the-browsable-tree).

### Faces

photree finds faces in each album (**face detection**) and groups them across
the gallery (**face clustering**). A **cluster** is a set of faces believed to
be one person; it is anonymous, since photree names no one, and keeps its UUID
across re-clustering as long as its faces still match. The
`face-cluster-threshold` in `gallery.yaml` sets how alike two faces must be to
be one person: lower splits more, higher merges more.

A gallery can turn both off (`faces-enabled`) for its refreshes and imports;
`detect-faces` and `cluster-faces` still run when asked. See
[internals.md — Face Detection](./internals.md#face-detection).

## Checks

photree checks at two levels:

- **The light check**: names only, the naming rules and date collisions. Fast
  enough to gate anything that reorganizes the gallery (`gallery refresh`,
  `gallery import`) or fills an album (`album import`, `albums import`).
- **The full check**: the light check, plus the structure, the metadata, the
  archive against its views, the capture dates, the caches, and what an
  interrupted run left. Run by `album check`, `albums check` and
  `gallery check`.

A check reports **failures**, which make it exit 1, and **warnings**, which do
not unless `--fatal-warnings` says so. A warning is something photree can live
with, such as a missing sidecar or a temporary file an interrupted write left;
a failure is something that makes the album wrong or that a later command would
trip on. See [internals.md — Checks](./internals.md#checks).

### EXIF Date Matching

The full check compares each file's capture time with the album date:

- **Single day**: each file on the album date or the next day (time zones,
  midnight), and at least one on the date itself, unless the part is above
  `01`, since a later part may hold only the next morning.
- **Ranges and lower precisions**: each file within the range, both ends
  included.

A mismatch is a warning, which the check commands treat as fatal unless
`--no-fatal-exif-date-match` is given: a photo filed under the wrong date is
the error the album name exists to prevent. See
[internals.md — EXIF Date Matching](./internals.md#exif-date-matching).

## Exporting

**Exporting** mirrors albums into a **share directory**, such as a cloud sync
folder or an external drive, marked by a `.photree-share` file so a mistyped
path never receives an export. Mirroring means a second export brings the share
up to date, deleting there what the album no longer has. Two albums that would
land in the same directory of the share are therefore refused: each would
delete the other's files.

An export is shaped by two layouts:

- **Album layout**, what of each album goes: `browsable-jpg` (JPEGs and videos,
  the default), `browsable`, `all` (the archive, the JPEGs, the album's
  metadata, and browsable directories rebuilt in the share), or `archive` (the
  archive and the metadata only, a compact backup).
- **Share layout**, how albums are arranged: `flat`, `albums` (by year, like a
  gallery; requires the `all` album layout), or `by-month`.

An **export profile** names a share directory, its layouts and its link mode
in the config file. See [usage.md — Export Albums](./usage.md#export-albums).

### Link Mode

Wherever photree builds a browsable directory, in an album or in an `all`
export, it uses a **link mode**:

- **`hardlink`** (default): no extra space; keeps working when the album moves.
- **`symlink`**: no extra space; works across volumes.
- **`copy`**: independent files, for destinations that hold neither.

A hardlink cannot cross volumes, and photree never falls back to another mode:
the command fails, suggesting `symlink`. Changing a gallery's `link-mode` makes
the next refresh rebuild every browsable directory with the new mode. Albums
take the gallery's setting (or the import commands' `--link-mode`); an export
takes its own, from `--link-mode` or its profile, since the share is not part
of the gallery. See [internals.md — Link modes](./internals.md#link-modes).

## Glossary

| Term | Definition |
|------|------------|
| Album | Directory of the media of one event, day or period; named `DATE - Title` |
| Archive | `ios-<name>/` or `std-<name>/`: originals, edits and sidecars; the source of truth |
| Archive collision | A key that an import would add to an archive already holding it |
| Browsable | `<name>-img/`, `<name>-vid/`: the best variant of each item, rebuilt from the archive |
| Browsable tree | `browsable/` at the gallery root: symlinked view of albums and collections |
| Cache | `.photree/cache/`: EXIF timestamps and face data, rebuilt by refresh |
| Chapter | Smart collection strategy: date-range collections that must not overlap |
| Cluster | Anonymous set of faces believed to be one person, with a UUID |
| Collection | Group of albums, media items and collections, referenced by ID |
| Date collision | Non-private single-day albums on one date that their parts do not tell apart |
| Derived | `<name>-jpg/`: the browsable images as JPEG |
| Directory to rebuild | Browsable or derived directory a refresh did not finish rebuilding, marked in the album's `.photree/needs-rebuild/` |
| Explicit collection | Collection created and deleted by the user |
| Export profile | Named share directory, layouts and link mode in the config file |
| External ID | `<type>_<base58>` form of an ID, shown and accepted by the CLI |
| Full check | The light check plus structure, metadata, integrity, dates and leftovers |
| Gallery | Root directory holding `albums/`, `collections/` and `gps-tracks/`, marked by `gallery.yaml` |
| GPS track | Directory of the recordings of one outing; named after its start and what was done |
| Image Capture folder | Where macOS Image Capture exported an iPhone's files; the source of iOS imports |
| Image number | Digits of an iOS filename (`0410` in `IMG_E0410.HEIC`); the key of iOS items |
| Implicit collection | Collection derived from a contiguous album series run |
| Internal ID | UUID v7 form of an ID, stored in the YAML files |
| Key | Identifier of a media item within its source: image number or filename stem |
| Light check | Naming rules and date collisions only |
| Link mode | How a browsable file refers to its archive file: hardlink, symlink or copy |
| Live Photo | iOS image plus a companion video sharing its image number |
| Manual collection | Collection whose members the user lists |
| Media item | One image or video, identified by its key |
| Media source | Named archive of one person's or device's media within an album |
| Merge | Moving the media of several albums into the first one listed (`albums merge`) |
| Part | Two-digit number splitting one day into several albums |
| Private | `[private]` tag; keeps content in private albums and collections |
| Recording | One file of a GPS track, made by a device or an app |
| Reimport | `gallery import --reimport`: replacing an album's media, keeping its IDs |
| Selection | List of filenames picking iOS items from the Image Capture folder |
| Series | Album name field grouping contiguous albums into an implicit collection |
| Share directory | Export destination, marked by a `.photree-share` file |
| Share layout / album layout | How an export arranges albums / what of each album it copies |
| Sidecar | `.AAE` file describing iOS edits |
| Smart collection | Collection whose members `gallery refresh` computes |
| Split | Cutting an album into several by capture time (`album split`) |
| Staging area | `<gallery>/.photree/staging/`: where photree builds and parks albums and collections it moves |
| Staging entry | `to-import-{ios,std}-<name>`: the user's input to `album import`. `to-import-gps-tracks`: recordings for the gallery's GPS tracks |
| Strategy | The rule that selects a collection's members |
| Stranded | An album or collection left hidden in the staging area by a command that was discarded |
| Unfinished command | A command that was killed, or whose changes could not be undone: it is resumed or rolled back before another changes files |
| Variant | One file of a media item: original, edited, sidecar, browsable, JPEG |

### Abbreviations in the code

These are the only abbreviations the code uses for domain terms; spell anything
else out.

| Abbreviation | Stands for |
|---|---|
| `ms` | media source |
| `std` | a standard (non-iOS) media source, as in `std-<name>/` |
| `img` / `vid` | image / video, as in the `<name>-img/` and `<name>-vid/` browsable directories |
| `col` | collection |
| `aid` / `cid` / `mid` | album / collection / media ID |
| `lm` | link mode |
| `meta` | metadata |
