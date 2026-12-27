"""Name the activity of a recording as an album's curated activities do."""

import re

_SAME_AS = {
    "biking": "cycling",
    "bike": "cycling",
    "generic": None,
    "hike": "hiking",
    "other": None,
    "run": "running",
    "walking": "walk",
}
"""The names the formats give, for those photree names otherwise or leaves out."""


def parse_activity(name: str) -> str | None:
    """
    Return the activity *name* stands for, in kebab-case.

    ``None`` when it says nothing: some apps write a number of their own.
    """
    words = re.findall(r"[a-z]+", name.lower())
    activity = "-".join(words)
    return _SAME_AS.get(activity, activity) or None
