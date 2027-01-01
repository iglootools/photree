"""The type of an activity, which albums, events, themes and recordings share."""

from typing import NewType

Activity = NewType("Activity", str)
"""What was done, such as ``hiking``: a word of the user, or read in a recording."""
