"""
The rules that give a name one way to be written.

Applied by the album and collection naming modules:

- **The text rules** (:func:`normalize_text`) hold everywhere: one form for
  accents, arrows, quotes, dashes and spaces.
- **The replacements** (:class:`NameRules`) are a gallery's own, such as ``NP``
  for ``National Park``.

It also finds what a name cannot hold because some place it may be copied to
refuses it: :func:`find_unportable_characters`, :func:`has_unportable_ending` and
:func:`is_device_name`.

They live in the foundation layer because ``gallery.yaml`` holds the
replacements and checks them as it loads.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum, auto
from functools import lru_cache

from photree.common.kebab import kebab
from photree.common.unicode import nfc

_LONG_DASHES = "\u2010\u2011\u2012\u2013\u2014\u2015"
"""Hyphens and dashes other than ``-``. The minus sign is not one of them."""

# Direction marks, zero-width spaces, soft hyphens. The zero-width joiners are
# left alone: emoji and some scripts need them.
_INVISIBLE_RE = re.compile(
    "[\u00ad\u200b\u200e\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]",
)

_TEXT_RULES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern), replacement)
    for pattern, replacement in (
        # Double quotes too: Windows refuses '"' in a name.
        (r"[\u2018\u2019\u201b\u201c\u201d\u201e\u201f\"]", "'"),
        (r"\u2026", "..."),
        # Two-way arrows first: they contain a one-way arrow.
        (rf"\s*(?:<[-={_LONG_DASHES}]+>|\u2194)\s*", " \u2194 "),
        (
            rf"\s*(?:[-={_LONG_DASHES}]+>|[\u2192\u21d2\u2794\u279c\u279d\u279e\u27f6])\s*",
            " \u2192 ",
        ),
        # A spaced one could stand for a separator, which would change how the
        # name reads: find_spaced_dashes reports it instead.
        (rf"(?<=\S)[{_LONG_DASHES}](?=\S)", "-"),
        (r"\s+", " "),
        (r" +([,;])", r"\1"),
        # Before a letter only: "1,5 km" and "10,000" are numbers.
        (r",(?=[^\W\d_])", ", "),
        (r"\( +", "("),
        (r" +\)", ")"),
        # The space of a final " - " stays: it is what shows the title is missing.
        (r"^ +|(?<! -) +$", ""),
    )
)

_SPACED_DASH_RE = re.compile(rf"\S*(?:\s[{_LONG_DASHES}]|[{_LONG_DASHES}]\s)\S*")


UNPORTABLE_CHARACTERS = ':<>\\|?*"'
"""
The characters a name cannot hold, besides the ``/`` of paths and control characters.

Windows refuses each of them, on its own drives and through WSL2, and rclone
cannot open a folder of MEGA with a ``:`` in its name. :func:`normalize_text`
replaces the ``"``, so only a name that is not normalized holds one.
"""

_UNPORTABLE_RE = re.compile(rf"[{re.escape(UNPORTABLE_CHARACTERS)}\x00-\x1f\x7f]")

# With an extension as without: Windows reads "NUL.old" as the device too.
_DEVICE_NAME_RE = re.compile(
    r"(?:CON|PRN|AUX|NUL|(?:COM|LPT)[0-9\u00b9\u00b2\u00b3]) *(?:\..*)?",
    re.IGNORECASE,
)


def normalize_text(text: str) -> str:
    """Return *text* as the text rules write it. Applying it again changes nothing."""
    result = _INVISIBLE_RE.sub("", nfc(text))
    # Each rule works on what the ones before it left: a plain fold.
    for pattern, replacement in _TEXT_RULES:
        result = pattern.sub(replacement, result)
    return result


def find_spaced_dashes(text: str) -> tuple[str, ...]:
    """Return each long dash of *text* with a space beside it, with its neighbours."""
    return tuple(m.group(0).strip() for m in _SPACED_DASH_RE.finditer(text))


def find_unportable_characters(text: str) -> tuple[str, ...]:
    """Return each character of *text* that a name cannot hold, once."""
    return tuple(dict.fromkeys(_UNPORTABLE_RE.findall(text)))


def replace_unportable_characters(text: str, replacement: str) -> str:
    """Return *text* with *replacement* for each character a name cannot hold."""
    return _UNPORTABLE_RE.sub(replacement, text)


def has_unportable_ending(name: str) -> bool:
    """Return whether *name* ends with a dot or a space, which Windows drops."""
    return name.endswith((".", " "))


def is_device_name(name: str) -> bool:
    """Return whether Windows reads *name* as a device, such as ``NUL`` or ``COM1``."""
    return _DEVICE_NAME_RE.fullmatch(name) is not None


class ReplacementProblem(StrEnum):
    """Why a replacement cannot be used."""

    EMPTY = auto()
    RESERVED_TEXT = auto()
    """It holds text with a meaning in a name: a separator, ``@``, ``/``, a tag."""
    NOT_NORMALIZED = auto()
    """The text rules would rewrite it, so it would never match, or never stay."""
    UNPORTABLE = auto()
    """It holds a character that names cannot."""
    UNSTABLE = auto()
    """Another replacement would rewrite its result."""
    SEVERAL_PLACES = auto()
    """A location replacement holding a comma, though it stands for one place."""


class InvalidReplacementError(ValueError):
    """A replacement of a gallery's :class:`NameRules` that cannot be used."""

    def __init__(self, problem: ReplacementProblem, source: str, target: str) -> None:
        """Build the error from its *problem* and the replacement."""
        self.problem = problem
        self.source = source
        self.target = target
        super().__init__(f"{kebab(problem)}: {source!r} -> {target!r}")


type Replacements = tuple[tuple[str, str], ...]
"""Each text to replace, with what replaces it."""


@lru_cache
def _words_re(words: tuple[str, ...]) -> re.Pattern[str]:
    # The longest first, so "Provincial Park Reserve" wins over "Provincial Park".
    longest_first = sorted(words, key=len, reverse=True)
    return re.compile(
        rf"(?<!\w)(?:{'|'.join(re.escape(w) for w in longest_first)})(?!\w)",
    )


@dataclass(frozen=True)
class NameRules:
    """
    A gallery's own replacements, on top of the text rules.

    *names* replaces whole words of any series, title or location, minding the
    case. *places* replaces a whole element of a location, between commas:
    ``Alberta`` in ``Banff, Alberta``, but not in a title.
    """

    names: Replacements = ()
    places: Replacements = ()

    @classmethod
    def of(cls, names: Mapping[str, str], places: Mapping[str, str]) -> NameRules:
        """
        Return the rules of these two tables.

        Raises :class:`InvalidReplacementError` for the first replacement that
        cannot be used.
        """
        rules = cls(tuple(names.items()), tuple(places.items()))
        rules._require_valid()
        return rules

    def replace_words(self, text: str) -> str:
        """Return a series or a title with the replacements made."""
        if not self.names:
            return text
        by_source = dict(self.names)
        return _words_re(tuple(by_source)).sub(lambda m: by_source[m[0]], text)

    def replace_places(self, location: str) -> str:
        """Return a location with the replacements made."""
        by_source = dict(self.places)
        return ", ".join(
            by_source.get(place, place)
            for place in self.replace_words(location).split(", ")
        )

    def _require_valid(self) -> None:
        problems = (
            (problem, source, target)
            for source, target, is_place in (
                *((s, t, False) for s, t in self.names),
                *((s, t, True) for s, t in self.places),
            )
            if (problem := self._problem(source, target, is_place=is_place)) is not None
        )
        if (first := next(problems, None)) is not None:
            raise InvalidReplacementError(*first)

    def _problem(
        self,
        source: str,
        target: str,
        *,
        is_place: bool,
    ) -> ReplacementProblem | None:
        texts = (source, target)
        rewritten = (
            self.replace_places(target) if is_place else self.replace_words(target)
        )
        match texts:
            case _ if not all(t.strip() for t in texts):
                return ReplacementProblem.EMPTY
            case _ if any(r in t for t in texts for r in (" - ", "@", "/", "[", "]")):
                return ReplacementProblem.RESERVED_TEXT
            case _ if any(normalize_text(t) != t for t in texts):
                return ReplacementProblem.NOT_NORMALIZED
            case _ if any(find_unportable_characters(t) for t in texts):
                return ReplacementProblem.UNPORTABLE
            case _ if is_place and any("," in t for t in texts):
                return ReplacementProblem.SEVERAL_PLACES
            case _ if rewritten != target:
                return ReplacementProblem.UNSTABLE
            case _:
                return None


NO_REPLACEMENTS = NameRules()
"""The rules outside any gallery: the text rules alone."""
