from tests.run_changed import select, unmapped


def test_a_ticket_runs_only_the_tests_for_the_areas_it_changed(tmp_path):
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
    for css in ("app/static/win95.css", "app/static/admin.css"):
        picked = select([css])
        assert picked != "all"
        assert {
            "tests/test_tv_screen.py",
            "tests/test_settings_sound.py",
            "tests/test_lists_page.py",
            "tests/test_static_versioning.py",
        } <= set(picked)
        assert not {"tests/test_db.py", "tests/test_calendar.py", "tests/test_deploy.py"} & set(
            picked
        )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_new_page.py").write_text("def test_page(chrome):\n    pass\n")
    (tmp_path / "tests" / "test_new_node.py").write_text(
        "from tests.chrome import needs_node\n\n\ndef test_dom():\n    pass\n"
    )
    assert select(["app/static/win95.css"], tmp_path) == ["tests/test_new_page.py"]
    assert unmapped() == []
