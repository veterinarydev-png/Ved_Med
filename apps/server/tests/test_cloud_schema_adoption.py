from __future__ import annotations

from scripts.adopt_supabase_schema import blocking_schema_diffs


def test_cloud_schema_adoption_allows_only_extra_indexes():
    diffs = [
        ("remove_index", "existing_extra_index"),
        ("add_index", "required_application_index"),
        ("modify_nullable", "public", "users", "is_admin", True, False),
    ]
    assert blocking_schema_diffs(diffs) == diffs[1:]
