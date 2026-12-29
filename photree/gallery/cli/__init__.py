"""The ``photree gallery`` command group, with every command registered on it."""

# Imported for their side effect: each module registers its commands on `app`.
# The redundant `x as x` alias tells ruff and ty the import is intentional.
from photree.gallery.cli import (
    add_person_cmd as add_person_cmd,
    check_cmd as check_cmd,
    cluster_faces_cmd as cluster_faces_cmd,
    export_cmd as export_cmd,
    fix_cmd as fix_cmd,
    fix_ios_cmd as fix_ios_cmd,
    import_all_cmd as import_all_cmd,
    import_cmd as import_cmd,
    init_cmd as init_cmd,
    list_activities_cmd as list_activities_cmd,
    list_albums_cmd as list_albums_cmd,
    list_collections_cmd as list_collections_cmd,
    list_event_suggestions_cmd as list_event_suggestions_cmd,
    list_gps_tracks_cmd as list_gps_tracks_cmd,
    list_media_cmd as list_media_cmd,
    list_metadata_suggestions_cmd as list_metadata_suggestions_cmd,
    list_name_suggestions_cmd as list_name_suggestions_cmd,
    list_people_cmd as list_people_cmd,
    list_regions_cmd as list_regions_cmd,
    list_theme_suggestions_cmd as list_theme_suggestions_cmd,
    refresh_cmd as refresh_cmd,
    rename_activity_cmd as rename_activity_cmd,
    rename_collection_cmd as rename_collection_cmd,
    rename_from_csv_cmd as rename_from_csv_cmd,
    show_cmd as show_cmd,
    stats_cmd as stats_cmd,
)
from photree.gallery.cli.app import app

__all__ = ["app"]
