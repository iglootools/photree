"""
What photree works out from the originals and edits of an album, and can rebuild.

Each module makes one kind of it. ``album/refresh.py`` runs them all: it stays above
this package because it also asks ``album/check/`` what is out of date.
"""
