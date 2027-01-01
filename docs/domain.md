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
  - [Series of One Album](#series-of-one-album)
  - [Keeping or Dropping a Series](#keeping-or-dropping-a-series)
  - [Splitting and Merging](#splitting-and-merging)
  - [Private Albums](#private-albums)
  - [What the User Says of an Album](#what-the-user-says-of-an-album)
  - [People](#people)
- [Identity](#identity)
- [Media Source](#media-source)
  - [Archive, Browsable, and Derived](#archive-browsable-and-derived)
- [Media Item](#media-item)
  - [Variants](#variants)
  - [iOS Variants (Image Capture)](#ios-variants-image-capture)
- [Importing](#importing)
- [Collection](#collection)
  - [Collection Naming](#collection-naming)
  - [Event](#event)
  - [Era](#era)
  - [Theme](#theme)
  - [Selection](#selection)
  - [Private Collections](#private-collections)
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
    col["Collection<br/><i>an event, an era,<br/>a theme or a selection</i>"]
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

- A **gallery** is the root of a library. It holds albums, collections
  and GPS tracks.
- An **album** is the unit of organization: the photos and videos of one event,
  day or period, named after its date and title.
- An album is fed by one or more **media sources**, each the archive of one
  person's or one device's photos.
- A media source holds **media items**, images and videos, each of which may
  exist as several files, its **variants**.
- A **collection** groups what belongs together without moving or copying it: it
  lists IDs. An **event** groups the albums of something that happened, such as
  a trip. An **era** is a part of a life, such as the years in a city, and
  holds what happened then. A **theme** is what keeps coming back, found by a
  filter. A **selection** holds what the user picked by hand.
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
5. **Keep the gallery consistent.** `gallery refresh` dates each event after its
   albums, fills the eras, rebuilds the browsable tree, and clusters faces. A
   command that changes an album already in the gallery ends with the same
   refresh, so photos can keep being added there.
6. **Check it.** The check commands verify names, structure, the archive
   against its views, and capture dates. See [Checks](#checks).
7. **Share or back it up.** Export mirrors albums into a share directory. See
   [Exporting](#exporting).

## Gallery

A gallery is a directory marked by `.photree/gallery.yaml`, with three managed
subtrees:

- `albums/YYYY/<album-name>/`: albums, under the year of their date.
- `collections/events/YYYY/<event-name>/`: events, under the year they started;
  `collections/eras/<era-name>/`: eras;
  `collections/themes/<category>/<theme-name>/`: themes, under their
  [category](#theme), some in folders; and
  `collections/selections/<selection-name>/`: selections. The directory is what
  says which [kind](#collection) a collection is.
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

**Series** (optional): what the album is part of, such as a trip, so that its
name says so wherever it is read. What groups the albums of a trip is an
[event](#event); the series only [says which one](#from-a-series-to-an-event)
when the album is imported. It is
meant for [at least two albums](#series-of-one-album).
[Whether it stays](#keeping-or-dropping-a-series) in the name afterwards is up
to the user.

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
  group, which an event named after it would read as tags.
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
Park` or `NP`. Two spellings sort apart, and one search does not find both. So a
name has one normalized form, and photree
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
place whose location ends differently from one album to the next, a location the
title repeats. They are guesses, so no check fails on them.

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

**Why:** photree orders albums by name. Part numbers give a day's albums their
order; without them, two albums of one day sort by whatever text follows the
date.

### Series of One Album

A series groups the albums that [follow each other](#from-a-series-to-an-event).
One that groups a single album is a warning, of `gallery import` for the new
albums and of `gallery check` for all: others may still have to be imported, but
the name may also be mistaken. `gallery check --fatal-warnings` fails on it. An
album that joins an event of the gallery is not alone, so its import says
nothing.

Renaming an album already imported leaves its event as it is: rename that one
too, with `gallery rename-collection`, or delete it.

**Why:** ` - ` separates the series from the title, so a name with one dash too
many reads as a series. What looks like one is then:

- **a route**: `2024-07-14 - Canmore - Banff`, better written
  `2024-07-14 - Canmore → Banff`;
- **a place**: `2024-07-14 - Jasper - Foggy day`, better written
  `2024-07-14 - Foggy day @ Jasper, AB, CA`;
- **half a title**: `2024-07-14 - Farewell party - Everyone came`, better
  written `2024-07-14 - Farewell party, everyone came`.

### Keeping or Dropping a Series

Once an album is in its event, its series says nothing more to photree. **There
is no rule yet for which album names keep it: the user judges**, album by album.
photree neither drops a series by itself nor suggests to.

The question to ask is whether the title and the location can be understood
alone, for an album is also seen outside its event: in a theme, or in an export.

| Album | Series | Because |
|---|---|---|
| `Mount Example - Descent @ Banff NP, AB, CA` | kept | `Descent` alone could be any hike's |
| `Office party - The speeches` | kept | the title only makes sense within the occasion |
| `Lisbon - Tram 28 @ Lisbon, PT` | dropped | the location says it already |
| `Iceland - Gullfoss waterfall @ Haukadalur, IS` | dropped | the title is a place of its own |

**Why there is no rule:** those that come to mind each fail on some albums.

- **One day or several** does not tell: the parts of a hike need their series,
  whether it lasts a day (`Ascent`, `Descent`) or five (`Foggy day`,
  `Lake to pass`), while a week in a city does not.
- **An event of the same name** does not either: every series has one, since the
  import creates it.
- **A location that repeats the series** only covers some: `Foggy day` keeps
  nothing of its hike when the location is the park.
- **Whether a title is clear** is a matter of meaning: `Summit` is vague and
  `Eiffel Tower` is not, though nothing in their form says so.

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

In both, the first album keeps its ID, and media keep theirs. An event that
listed the album split lists all of the new ones, and one that listed a merged
album lists the one it went into. When the albums merged were in several
events, the first of those events, in name order, keeps the album.

**Why:** a day's albums are told apart by parts, so a day can be cut anywhere.
Longer albums have no parts, so only their dates tell them apart, and two
albums sharing a day could not be put in order.

### Private Albums

An album tagged `[private]` holds content that must not mix with public
content. It is rendered under `browsable/private/` only, even when it is part of
a public event (see [Private Collections](#private-collections)), and is exempt
from date collisions: its numbering is its own.

When a day's albums are numbered:

- A private part corresponds to the public part of the same number
  (`01 [private]` is the private side of public `01`).
- Gaps are expected: only parts with private content get a private album.
- A private album may be unnumbered even when the public ones are numbered, as
  a catch-all for the day.

### What the User Says of an Album

Some of what matters about an album is in neither its name nor its photos. The
user writes it in the album's `.photree/curated/`, by hand or with `photree
album metadata set` and `edit`. photree uses it and never writes it by itself.

- **Its kind** is what the pictures are of: `event`, something that happened,
  which an album is when nothing is said, or `miscellaneous`, pictures kept
  together only because none was worth an album. The odd pictures of three
  months are `miscellaneous`: they are no trip and no party, whatever their
  dates say, and get [no event](#events-of-one-album).
- **Its activities** are what was done, such as `hiking` or `meal`. The
  [themes](#theme) that look for one show the album.
- **Its places**, as boxes, are where it was. Without them, that is the box
  around the photos and videos that have a position, which photree works out by
  itself. They are only written by hand, for the albums whose files have no
  position, in [`location.yaml`](./internals.md#curatedlocationyaml).
- **Its people** are who was there, each by the ID they have in
  [the gallery](#people).

`gallery list-metadata-suggestions` lists the albums without activities, their
own or those of their [GPS tracks](#gps-track), and those of a week or more
whose kind nobody wrote, as many of these are miscellaneous. Writing the kind,
even `event`, takes an album off the list.

photree has no list of the activities allowed: any word is one, so two can come
to mean the same thing. `gallery list-activities` lists those in use, with what
has each and the themes that look for it, and `gallery rename-activity` gives
one another name, or merges it into another. An activity that a
[GPS track](#gps-track) recorded cannot be renamed, as the recording would still
say it.

### People

photree knows nobody by itself: the user lists the people they care about in the
gallery's `.photree/curated/people.yaml`, each with an ID, a name and nicknames.
An album then says who was there in its own `.photree/curated/people.yaml`, by
ID:

```yaml
# <gallery>/.photree/curated/people.yaml
people:
- id: person_CGfDXY8hcYzXeZjaxPrrp
  name: Ada Lind
  nicknames: [Addie]

# <album>/.photree/curated/people.yaml
people:
- person: person_CGfDXY8hcYzXeZjaxPrrp
```

- **A name is written once.** Correcting it, or learning the surname of someone,
  changes one line, not each album they were in.
- **Each person has a theme of their own**, which photree makes by itself:
  [`browsable/`](#browsable-tree) has their albums under
  `themes/People/By person/<name>/`, and an event whole when they were in each
  of its albums. There is nothing to create or to keep up to date.
- **Two people cannot have the same name**, since each has a directory. Tell
  them apart in the name itself: `Ada (Oslo)`, or a surname. A nickname may be
  shared.
- **The two files are the user's**, comments included. An entry of an album may
  say more, such as how the user knows: photree reads only its `person`.
- **Being there is not being in a photo.** Whoever held the camera was there, so
  the list is not worked out from the [faces](#faces).
- `gallery people add` gives someone an ID, `gallery people list` shows them
  with how many albums they were in, and `album show` names those of an album.

#### Groups of people

A group is people who were often together: a school, a team, one side of a
family. The user lists its people in the gallery's
`.photree/curated/people-groups.yaml`, by hand or with the `gallery people
group` commands, and photree finds its albums:

```yaml
# <gallery>/.photree/curated/people-groups.yaml
groups:
- name: Paddling club
  people:
  - person_CGfDXY8hcYzXeZjaxPrrp  # Ada
  - person_CGfDXY8hcYzXeZjaxPrrq  # Bo
  - person_CGfDXY8hcYzXeZjaxPrrr  # Cy
  - person_CGfDXY8hcYzXeZjaxPrrs  # Di
```

- **An album is a group's when at least three of its people were there.** Two
  friends of a group also meet without it. `at-least` sets another number for a
  group: 2 for a small family.
- **Someone may be in any number of groups**, and an album too.
- **`browsable/` shows each group as a theme**, under
  `themes/People/By group/<name>/`, as it does each person. Beside it,
  `By group member/<name>/` has the albums with any of its people, however few:
  a coffee with one friend of the group is there, and not in the other.
- **An activity remains the way** to gather the albums that no number
  of people tells, such as `colleagues` for the dinners with colleagues whose
  names nobody wrote.
- **A theme may look for a group**, as [Theme](#theme) says: an activity then
  tells the dinners with friends from the hikes with them.
- **A group has no ID.** A theme refers to it by its name, so after renaming a
  group, correct the themes that look for it: a refresh stops until then.
- **`gallery people group add`, `add-people` and `remove-people` keep the
  comments of the file.** They take someone by ID, name or nickname, and refuse
  a group of fewer people than its albums need.
- `gallery people group list` shows how many albums each has, so that the
  number can be set by trying.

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
| Person | `person` | (kept in its external form) | `person_CGfDXY8hcYzXeZjaxPrrp` |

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
rebuilt from the archive by `album refresh`, so the `archive` export layout
leaves them out and still holds all the media and their IDs. It is not a
complete backup of an album: no layout exports `.photree/curated/`, the files
the user wrote, which nothing can rebuild. Back them up with
[`gallery curated export`](./usage.md#edit-and-back-up-curated-files).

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

A collection groups what belongs together: the days of a trip, or the best
photos of a year. It refers to its members by ID, and never moves or copies
them. The list is in the collection, not in the albums, so grouping albums
changes none of them.

There are four kinds, and the directory a collection is in sets its kind:

| Kind | Directory | Holds | Example |
|---|---|---|---|
| [Event](#event) | `collections/events/YYYY/` | albums and other events | `2024-07-14--2024-07-28 - Iceland` |
| [Era](#era) | `collections/eras/` | what starts during its periods | `2009-- - Living in Lisbon` |
| [Theme](#theme) | `collections/themes/<category>/`, or a folder in it | what its filter matches | `Canoe camping` |
| [Selection](#selection) | `collections/selections/` | images, videos, albums and events | `Best of 2024` |

**Why the directory:** the kind is then visible with `ls`, and cannot disagree
with a setting. Making an event of a directory is moving it there.

### Collection Naming

```text
[DATE - ] Title [@ Location] [tags]
```

The date is optional. When present, it follows the album date grammar, ranges
included; only that of an era may have no end (`2024--`). Title, location and
tags follow the album rules, and are checked the same way: `collection init`
refuses an invalid name, the checks report one, and `gallery refresh` stops on
one.

### Event

An event is something that happened: a trip, a wedding, a week of skiing. It
lists the albums that show it, and may list smaller events: a year abroad holds
a weekend at the sea, which holds its own albums.

- **An album is in one event at most, and so is an event.** `collection import`
  refuses an album that another event lists, the check reports it, and `gallery
  refresh` stops on it.
- **An event never contains itself**, directly or through the events it lists.
- **Its date is that of its members.** `gallery refresh` renames each event to
  the narrowest date covering its albums and nested events, and files it under
  the year it starts. So the date may be left out of a new event's name. An
  event that holds no album yet keeps the name it was given.
- **It may have activities**, which say what it was as a whole, such as `trip`
  or `wedding`. The [themes](#theme) that look for one show the event, so a
  theme of all the trips fills itself. They are the user's to write, in the
  `activities` of its `collection.yaml`: neither its length nor the activities
  of its albums tell a trip from a week of dinners.

#### Events of one album

Most albums are an event by themselves: a birthday, a day hike.
`gallery refresh` keeps an event for each, so that every event of the gallery is
found the same way, whether one album shows it or ten. Such an event **follows
its album** (`follows-album` in its `collection.yaml`).

- **An album gets one when no other event lists it** and its
  [kind](#what-the-user-says-of-an-album) is not `miscellaneous`.
- **It has the album's name**, and follows it when the album is renamed. The
  part is left out, and a series goes in the title: `Trip - Lake` gives
  `Trip, Lake`. A public album and the private one of the same name share one
  event.
- **It goes away** when the album joins another event, or becomes miscellaneous.
- **It stops following its album once the user makes something of it**: another
  title, an activity, a second album, a nested event. A refresh then only keeps
  its date, as for any event. One that the user put in an event or a theme, or
  that has a selection, is not removed either.
- **It is the album, everywhere else.** The [browsable tree](#browsable-tree)
  shows the album without a directory around it, unless there is a selection or
  a GPS track to put beside. The suggestions are about the album, and an import
  by name finds the album.
- **An album that has the name of an event it is not in gets none**, since the
  two would need the same directory.

#### From a series to an event

`gallery import` puts each new album that has a series in the event of the same
title:

- **The albums of a series follow each other**, in the order of their names: an
  album of something else between two of them ends the series there. So a title
  that comes back, such as Christmas or a favorite hike, is another event each
  time.
- **An album that covers several days interrupts nothing.** It is named after
  the first of them, and the others of the series were taken during it, as when
  a trip has an album for the place slept at.
- **The event that has one of them gets the others**, even those whose name
  dropped the series. An event made before its albums, with no date or on those
  days, is taken when no other fits.
- **Without one, an event is created**, for a single album too: the next ones
  join it, in the same import or later.

**This happens once, when the album enters the gallery.** Nothing reads the
series afterwards: a refresh neither puts an album back in an event it was taken
out of, which gets [its own](#events-of-one-album), nor edits its name. An album
imported later between two others does not split their event, and a reimport
changes no event either.

#### Saying it on import

`gallery import` and `gallery import-all` can be told what their new albums
belong to, so that nothing is left to sort out afterwards:

- **`--event "Iceland"`** puts them all in the event of that title, found or
  created as for a series, which it replaces.
  **`--event "Iceland/Glacier days"`** does so for each level, and nests the
  second event in the first. It takes titles and not a path: an event's date
  changes as albums join it. **An ID** in place of a title is that event,
  however far away: for a second one of the same title, or a trip resumed later.
  An album that an event lists already, or an event nested in another one,
  refuses the import.
- **`--event-activity trip`** gives an activity to that event, the outermost one
  when they are nested, so that the theme of all the trips shows it.
- **`--selection "To print"`** adds them to a selection that exists, given by
  name or ID.
- **`--activity hiking`** adds the activity to each album's
  `curated/activities.yaml`, and the themes that look for it show the album. An
  activity that no theme, no event and no other album has gets a warning, as it
  is likely misspelled.

The import then lists the [suggestions](#theme) about the new albums and their
events.

#### Suggested events

`gallery list-event-suggestions` guesses from the dates: it lists the albums and
events that are in no event but fall within one, each with the shortest such
event. An event is only suggested for a longer one. An album can be taken during
a trip and have nothing to do with it, so no check fails on them. Nothing is
suggested for an event dated by a month or a year alone, whose days are unknown.

#### Why one event at most

An event answers "what was this part of?", which has one answer. The gallery can
then be read as one timeline, in which each album appears once. When two events
seem to claim an album, one of them is usually part of the other, and nesting
says so.

### Era

An era is a part of a life: living in a city, a job, the years at university.
Nobody lists what is in it. It has **periods**, and `gallery refresh` works out
its members from them:

- **An album or an event belongs to the era when it starts during one of its
  periods**, and belongs whole, whenever it ends. Christmas in Lisbon is part
  of the Lisbon era even if it ends in the new year.
- **What is in an event follows the event.** An era lists the event, not its
  albums.

An era also has a **thread**, which says what it is about. Each thread is one
way to cut the same years into parts, so eras of different threads overlap
freely: the last months in Oslo may be the first of a job.

| Thread | What its eras are | Example |
|---|---|---|
| `home` | where the user lived, one season a year included | `Living in Lisbon` |
| `occupation` | studies, jobs, and the time between them | `University` |
| `lifestyle` | how the user lived | `On the road` |
| `relationship` | whom the user shared their life with | `Together with Ana` |

**There is no other thread**, so a typo cannot start one of its own. Visits to a
place the user does not live in are no era of `home`: each is an
[event](#event), and together they are a [theme](#theme).

```yaml
# collections/eras/2009-- - Living in Lisbon/.photree/collection.yaml
thread: home
periods:
- dates: 2009-09--2012-06
  title: First flat
- dates: 2014-01-15--2016
- dates: 2024-07--
```

- **Several periods** are for what stops and starts again: a place returned to
  each summer is one era, with a period for each stay. The periods of one era do
  not overlap.
- **A period's dates** follow the album date grammar, or have no end
  (`2024-07--`) while the era lasts.
- **A period may have a title**, which names it when the era is browsed, so it
  follows the rules of [Portable Names](#portable-names). Two periods of an era
  cannot share one.
- **Its name has the years of its periods**, from the first to the last:
  `2009--2016`, `2009` for a single year, or `2009--` while the era lasts.
  `gallery refresh` renames each era to them, as it does events, so they may be
  left out of a new era's name, and a gap between two periods does not show.

#### Why an era is computed and an event is not

An era covers everything in its years, so its dates say all there is to know. An
event does not: a dinner with friends may fall in the middle of a trip without
being part of it. Only a person knows, so an event lists its albums.

### Theme

A theme is what keeps coming back, whenever it was: a sport, a yearly party, the
colleagues of one job. Dates cannot tell it apart, since other things happened
in the same weeks. **Its filter alone fills it**: `gallery refresh` applies it
to the whole gallery. A filter has the `activities` it looks for, among those of
the albums and of the events, the [`regions`](#regions) it looks in, how many
people it needs, and of which groups. An album has the activities written in its
`curated/activities.yaml` and those of the [GPS tracks](#gps-track) it links to,
and an event [its own](#event).

```yaml
# collections/themes/Outdoors and sports/Canoe camping/.photree/collection.yaml
filter:
  activities:
  - canoeing
  - canoe-camping
```

- **One of the activities is enough**, and so is one of the regions. A filter
  that has both needs both: `hiking` in the `alps`.
- **An activity counts for what it is written about.** The one hike of a city
  trip is in `Hiking` by itself, without the rest of the trip, and a theme that
  looks for `trip` shows the trip, not each of its albums on its own.
- **A second activity may be needed too**: `meal`, and `family-gathering` or
  `social-gathering`, is the theme of the meals with family and friends. An
  event may have one itself and the other from all its albums.
- **An activity may be excluded**: `hiking` without `backpacking` is the theme
  of the day hikes. It leaves out what has it, and all that is in an event that
  has it, so the first day of a backpacking trip is no day hike.
- **An era tells a visit from a life there.** The region of Lisbon, outside the
  era `Living in Lisbon`, is the theme of the visits to it, and during that era,
  the theme of the years there. What is in an era is
  [what starts during it](#era), and all that is in an event goes with the
  event. An era only narrows what an activity or a region finds.
- **A number of people may be needed**: `birthday` or `party`, with at least 10
  people, is the theme of the big gatherings. An album has the people it
  [names](#people), or the clear faces of the photo that has the most, whichever
  is more: most guests of a big party have no name in the gallery. The faces of
  several photos are not added up, as the same people are in many. An event has
  as many as its album that has the most. Give an activity too, or a crowd of
  strangers at a show counts as a gathering.
- **Someone of a [group](#groups-of-people) may be needed**: `meal` or `party`,
  with someone of the `Paddling club`, is the theme of the evenings with those
  friends, with no activity of their own to remember. Of several groups, one
  person is enough, or as many as `group-people-at-least` says, all the groups
  taken together: two people of either side of a family make a family
  gathering. The `at-least` of a group is for its own directory of `browsable/`,
  not for the themes. Each album of an event needs them for the event to be
  shown whole.
- **An event whose every album fits is shown whole**, without an activity of its
  own: the ascent, the ridge and the descent of one hike are one entry of
  `Hiking`. Add the album of the dinner to that event, and the theme shows the
  three albums on their own again.
- **An event of the theme is shown whole**, with the albums and events in it
  that have nothing to do with the theme. So give an event an activity when it
  fits as a whole, such as a canoe camping trip in `Canoe camping`; otherwise
  leave it to the albums that do.
- **What an event of the theme holds is shown inside it only**, even when the
  filter matches it too.
- **To take out what the filter matched**, or to add what it missed, correct the
  activities of the album or the event, or where the album was.
- An album or an event may be in **any number of themes**.

#### Why nothing is added to a theme by hand

An album added by hand hides that its activity is missing: the other themes that
look for the activity miss it too, and nobody finds out. The list also goes
stale, since correcting the activities of an album does not take it off. So
`collection import` refuses a theme, and the check reports one without a filter.

Activities are the user's own words, so what no usual one tells gets its own:
`christmas`, or `paddling-club` for the outings with that club. What has nothing
in common but being picked goes in a [selection](#selection).

#### Regions

A region is a part of the world worth a theme, such as a mountain range. photree
knows none: the user draws those they care about, as polygons in the gallery's
`.photree/curated/regions.geojson`, each with an `id` and a `title`. Any map
editor that saves GeoJSON will do.

- **An album is in a region when at least half of it is.** Where the album was
  is [what the user wrote](#what-the-user-says-of-an-album), or else the box
  around its photos and videos. So rough polygons do.
- **The regions of a theme count together**: an album across the border of two
  is in a theme that looks for both.
- **An event is in a region when at least half of its located albums are.**
- **An album located nowhere is in no region.**
- `gallery list-regions` lists them, with how many albums are in each.
- A theme that looks for a region that is not in the file stops
  `gallery refresh`, as it would lose everything it shows. So does one that
  looks at an era that is gone.

#### Theme categories

A theme is of one **category**, the directory of `collections/themes/` it is in,
and the [browsable tree](#browsable-tree) shows the themes by category too:

| Category | Its themes | Example |
|---|---|---|
| `Celebrations` | holidays and family occasions | `Birthdays` |
| `Everyday life` | home, work and hobbies | `Life at home` |
| `Food and parties` | meals, bars, parties and games | `Barbecues` |
| `Music and shows` | concerts, festivals, theatre | `Concerts` |
| `Outdoors and sports` | what is done outside, and sports | `Canoe camping` |
| `People` | family, friends and colleagues | `Family` |
| `Places and trips` | a place gone back to, and ways of travelling | `Road trips` |

- **There is no other category**, so a typo cannot start one of its own: a theme
  anywhere else fails the checks and stops `gallery refresh`.
- **`gallery refresh` creates the seven directories**, so the categories are
  there to see before they have a theme.
- **Folders group the themes of a category**, as deep as needed, and the
  browsable tree has them too. A folder is any directory that is no theme, so
  make one to get it: `Outdoors and sports/Hikes/By region/Hikes in the Alps`. A
  theme holds no other theme.
- **Moving a theme to another category or folder** is moving its directory. What
  refers to it uses its ID.
- **A theme's name is its own across all categories**, so a name is enough to
  tell which theme is meant. The checks report two of one name.

#### Suggestions for a theme

A theme may have **suggestion words**, for what names tell and activities do
not, such as `Christmas`. `gallery list-theme-suggestions` lists the albums and
events with one of them in their series, title or location. **It adds nothing**:
the user gives those that belong an activity the theme looks for.
`collection decline-suggestions` turns down the others, which are then not
suggested again for that theme.

- **Words are whole**, in any case and with or without accents: `Cafe` finds
  `Café`, and `Orange` does not find `Orangerie`.
- **An event stands for all it holds**, so its albums are not suggested beside
  it.

#### Why a refresh does not look at names

An activity was written about the album on purpose, so an album either has it or
does not. A word in a title is a guess: "Orange" may be a company, a town or a
fruit. A refresh that acted on it would list albums that do not belong, and
renaming an album would silently move it from one theme to another.

### Selection

A selection holds what the user picked by hand: images and videos from any
album, such as the best of a year or the photos to print, and whole albums and
events, such as those to show to a friend. Each may be in any number of
selections. Nothing changes its name or its members but the user.

It may say what it is **of**: an event, an era, one period of an era, or a
theme. It is then shown inside it too, so the best photos of a trip are beside
the trip's albums, and those of a summer inside that summer. A selection of
nothing in particular, such as the best photos of all time, is shown only with
the other selections.

What an event of the selection holds is shown inside that event only, without
the selections of the event: one of them may be this selection.

### Private Collections

The `[private]` tag keeps an album or a collection out of `browsable/public/`.

- **A public collection may hold anything**, private or not. What is private in
  it is shown under `browsable/private/` only, and the rest under
  `browsable/public/`, at the same path. So a selection of the best photos of a
  trip needs no second one for the private ones.
- **A private collection is shown under `browsable/private/` only**, with all it
  holds. What is public in it stays public at its other places.
- **What a private event holds is private everywhere**, whatever its own name
  says.
- **An image or a video is as private as its album**, since it has no tag of its
  own.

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
- **What a track says was done counts for the albums that link to it**, so an
  album linked to a hike is in the theme that looks for hiking with nothing more
  to write. A watch also records the walk to a restaurant, so a theme of walks
  may leave out the albums of a `meal`.
- **The event of a series gets the activity too**, when a track is linked to one
  of its albums, so that a theme shows the whole outing and not only the album
  of the recorded day. The albums of the other days get nothing: each says what
  was done in it. This happens once, with the link, so an activity the user
  removes from the event stays removed. A `walk` is left out, for the reason
  above.
- **Where a file is put says which albums it is of**, never its time. The
  recordings in the `to-import-gps-tracks/` of an album are linked to it, and to
  the albums of the same series on the same day: a bike ride to the trailhead
  and the hike that follows may be two recordings and three albums. An album
  without a series gets its own only. An event shows the tracks of its albums. A
  link the user removes stays removed.
- **They show where a person lives and goes**, so no export includes them. In
  `browsable/`, a track is as private as the album that links to it: tag the
  album `[private]` to keep it out of `public/`.

## Derived Views

### Browsable Tree

`gallery refresh` generates `browsable/` at the gallery root: a navigable view
of the whole gallery, made of relative symlinks. It shows the same albums in
several places, one for each way of looking for them:

- **`timeline/`**, by year: every event, and every album that is in none. The
  albums of an event are inside it, so a two-week trip is one entry among the
  year's others.
- **`eras/`**, by thread: the eras of one thread side by side, such as every
  place lived in. An era's titled periods each have a directory; the rest of it
  is by year.
- **`themes/`**: each theme, in its category and folders, by year. So is each of
  the gallery's [people](#people) who was in an album, under
  `People/By person/`, and each of their [groups](#groups-of-people), under
  `People/By group/` and `People/By group member/`.
- **`events/`**, by length: one day, a few days, a week or more. A long trip is
  easy to find without knowing its year. Nested events are listed too. A month
  or a year alone (`2024-07`) is a date known roughly, so it counts as one day.
- **`selections/`**: each selection, its images and videos, then its albums and
  events by year. It is also inside what the selection is of.

The tree has two halves, `public/` and `private/`, and an album is in the
private one when it, or an event it is in, is private. A private album of a
public trip is under the same trip in the private half, so nothing is out of
reach, and `public/` can be shown to anyone. A private era hides itself, not its
albums: they stay public at their other places.

Each event also shows the **GPS tracks** its albums link to, in the same half as
the album. An event lists none itself, since its albums already say which outing
they show.

Inside an event, an album's name leaves out the series when it repeats the
event's title. Two albums left with one name are numbered `01`, `02` and so on.
The tree is derived entirely, and rebuilt on every refresh. See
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

- **Album layout**, what of each album goes:
  - `browsable-jpg` (the default): `<name>-jpg/` and `<name>-vid/`, the formats
    that open everywhere.
  - `browsable`: `<name>-img/` too.
  - `all`: the archive, `<name>-jpg/` and the album's metadata, with
    `<name>-img/` and `<name>-vid/` rebuilt in the share, with the
    export's [link mode](#link-mode).
  - `archive`: the archive and the metadata only. `album refresh` rebuilds the
    rest, so it suits a backup to a place that holds no links, such as MEGA.
- **Share layout**, how albums are arranged:
  - `flat`: side by side.
  - `albums`: by year, like a gallery (`2024/2024-06-15 - Summer Vacation/`). It
    requires the `all` album layout.
  - `by-month`: by month (`2024-06/2024-06-15 - Summer Vacation/`), that of the
    first day for a range of dates.

The metadata of `all` and `archive` is the album's ID and those of its media, so
the copy is still known as the same album. Neither layout exports the derived
caches, nor [the files the user wrote](#archive-browsable-and-derived).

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
| Activity | Word the user writes for what was done, such as `hiking`, in an album, an event or a GPS track; themes look for it |
| Album | Directory of the media of one event, day or period; named `DATE - Title` |
| Archive | `ios-<name>/` or `std-<name>/`: originals, edits and sidecars; the source of truth |
| Archive collision | A key that an import would add to an archive already holding it |
| Browsable | `<name>-img/`, `<name>-vid/`: the best variant of each item, rebuilt from the archive |
| Browsable tree | `browsable/` at the gallery root: symlinked view of albums and collections |
| Cache | `.photree/cache/`: EXIF timestamps and face data, rebuilt by refresh |
| Cluster | Anonymous set of faces believed to be one person, with a UUID |
| Collection | Event, era, theme or selection: a group of members, referenced by ID |
| Curated | Said of a collection whose members are listed one by one: a selection, or an event, but for one that follows its album |
| Date collision | Non-private single-day albums on one date that their parts do not tell apart |
| Derived | `<name>-jpg/`: the browsable images as JPEG |
| Directory to rebuild | Browsable or derived directory a refresh did not finish rebuilding, or that lacks the JPEG of an unsupported image, marked in the album's `.photree/needs-rebuild/` |
| Era | Collection of what started during its periods, such as the years in a city |
| Event | Collection of the albums, and smaller events, of something that happened |
| Export profile | Named share directory, layouts and link mode in the config file |
| External ID | `<type>_<base58>` form of an ID, shown and accepted by the CLI |
| Filter | What a theme looks for: activities, regions, eras, groups and numbers of people |
| Full check | The light check plus structure, metadata, integrity, dates and leftovers |
| Gallery | Root directory holding `albums/`, `collections/` and `gps-tracks/`, marked by `gallery.yaml` |
| GPS track | Directory of the recordings of one outing; named after its start and what was done |
| Group | People who were often together, such as a team, listed in the gallery's `people-groups.yaml` |
| Image Capture folder | Where macOS Image Capture exported an iPhone's files; the source of iOS imports |
| Image number | Digits of an iOS filename (`0410` in `IMG_E0410.HEIC`); the key of iOS items |
| Internal ID | UUID v7 form of an ID, stored in the YAML files |
| Key | Identifier of a media item within its source: image number or filename stem |
| Kind | Of a collection: event, era, theme or selection, set by the directory it is in. Of an album: `event`, or `miscellaneous` for pictures only kept together, as the user says |
| Light check | Naming rules and date collisions only |
| Link mode | How a browsable file refers to its archive file: hardlink, symlink or copy |
| Live Photo | iOS image plus a companion video sharing its image number |
| Media item | One image or video, identified by its key |
| Media source | Named archive of one person's or device's media within an album |
| Merge | Moving the media of several albums into the first one listed (`albums merge`) |
| Part | Two-digit number splitting one day into several albums |
| Period | Dates of a stretch of an era, possibly without an end |
| Person | Someone the user listed in the gallery, whom albums name by ID as having been there |
| Private | `[private]` tag; keeps an album or a collection out of the public browsable tree |
| Query | What decides the members of a theme, its filter, and of an era, its periods |
| Recording | One file of a GPS track, made by a device or an app |
| Region | Part of the world the user drew in the gallery's `regions.geojson`, for themes to look for |
| Reimport | `gallery import --reimport`: replacing an album's media, keeping its IDs |
| Selection | Collection of photos, videos, albums and events picked by hand |
| Selection list | List of filenames picking iOS items from the Image Capture folder |
| Series | Album name field naming what the album is part of |
| Share directory | Export destination, marked by a `.photree-share` file |
| Share layout / album layout | How an export arranges albums / what of each album it copies |
| Sidecar | `.AAE` file describing iOS edits |
| Split | Cutting an album into several by capture time (`album split`) |
| Staging area | `<gallery>/.photree/staging/`: where photree builds and parks albums and collections it moves |
| Staging entry | `to-import-{ios,std}-<name>`: the user's input to `album import`. `to-import-gps-tracks`: recordings for the gallery's GPS tracks |
| Stranded | An album or collection left hidden in the staging area by a command that was discarded |
| Suggestion | Guess a `list-*-suggestions` command prints, which fails no check and which nothing applies by itself |
| Theme | Collection of what keeps coming back, such as a sport, found by its filter |
| Thread | What an era is about: `home`, `occupation`, `lifestyle` or `relationship`; eras of different threads overlap |
| Unfinished command | A command that was killed, or whose changes could not be undone: it is resumed or rolled back before another changes files |
| Unsupported image | Photo that the [image engine](internals.md#image-engines) of this machine cannot convert, though nothing is wrong with it |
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
