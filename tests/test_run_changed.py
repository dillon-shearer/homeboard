from tests.run_changed import select, unmapped


def test_a_ticket_runs_only_the_tests_for_the_areas_it_changed():
    lists = select(["app/static/lists.js"])
    assert "tests/test_lists_page.py" in lists
    assert "tests/test_spotify.py" not in lists
    assert {"tests/test_lists_api.py", "tests/test_lists_page.py"} <= set(
        select(["app/routes_lists.py"])
    )
    assert select(["app/db.py"]) == "all"
    assert select(["app/brand_new_file.py"]) == "all"
    assert select(["tests/test_healthz.py"]) == ["tests/test_healthz.py"]
    assert "tests/test_settings_sound.py" in select(["tests/test_lists_page.py"])
    assert select(["docs/UI_STANDARD.md", "README.md"]) == []
    assert unmapped() == []
