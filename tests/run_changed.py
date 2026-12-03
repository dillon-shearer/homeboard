import re
import subprocess
import sys
from fnmatch import fnmatch
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

WATCHED = ("app/", "deploy/", "tests/", "requirements")

SHARED = [
    "app/__init__.py",
    "app/main.py",
    "app/db.py",
    "app/events.py",
    "app/settings.py",
    "app/migrations/*",
    "app/*/.gitkeep",
    "app/static/manifest.webmanifest",
    "app/static/icon-512.png",
    "tests/conftest.py",
    "tests/chrome.py",
    "requirements*.txt",
    "pyproject.toml",
]

CHROME_CSS = ["app/static/win95.css", "app/static/admin.css"]

EVERY_SOURCE_CHANGE = ["tests/test_no_comments.py"]

AREAS = {
    "lists": (
        [
            "app/routes_lists.py",
            "app/static/lists.js",
            "app/static/lists.css",
            "app/static/ui.js",
            "app/templates/lists.html",
        ],
        [
            "tests/test_lists_*.py",
            "tests/test_tv_lists.py",
            "tests/test_tv_touchscreen.py",
            "tests/test_screen_window.py",
        ],
    ),
    "screens and widgets": (
        [
            "app/routes_lists.py",
            "app/static/tv_admin.js",
            "app/static/ui.js",
        ],
        [
            "tests/test_tv_screens.py",
            "tests/test_widgets.py",
            "tests/test_widget_race.py",
            "tests/test_screen_window.py",
            "tests/test_channel.py",
            "tests/test_tv_admin.py",
            "tests/test_tv_admin_live_settings.py",
            "tests/test_tv_screen_slide.py",
            "tests/test_tv_spotify.py",
            "tests/test_tv_touchscreen.py",
            "tests/test_start_screen.py",
        ],
    ),
    "calendar": (
        [
            "app/calendar.py",
            "app/routes_calendar.py",
            "app/static/calendar.js",
            "app/static/calendar.css",
            "app/static/calendar_util.js",
            "app/static/ui.js",
            "app/templates/calendar.html",
        ],
        [
            "tests/test_calendar.py",
            "tests/test_calendar_page.py",
            "tests/test_tv_calendar.py",
            "tests/test_tv_day_dialog.py",
        ],
    ),
    "photos and uploads": (
        [
            "app/routes_photos.py",
            "app/routes_collections.py",
            "app/images.py",
            "app/static/admin.js",
            "app/static/ui.js",
            "app/templates/admin.html",
        ],
        [
            "tests/test_admin*.py",
            "tests/test_caption_limit.py",
            "tests/test_photo_*.py",
            "tests/test_photos_api.py",
            "tests/test_collections.py",
            "tests/test_upload_*.py",
            "tests/test_image*.py",
            "tests/test_static_versioning.py",
            "tests/test_title_close.py",
            "tests/test_clock_caption_form.py",
            "tests/test_start_screen.py",
            "tests/test_splash.py",
        ],
    ),
    "database connection used by every route": (
        [
            "app/routes_photos.py",
        ],
        [
            "tests/test_lists_api.py",
            "tests/test_calendar.py",
            "tests/test_settings_sse.py",
            "tests/test_sound.py",
            "tests/test_spotify.py",
            "tests/test_widgets.py",
        ],
    ),
    "photo screen": (
        [
            "app/static/display.js",
            "app/static/display.css",
            "app/static/player.js",
            "app/templates/display.html",
        ],
        [
            "tests/test_display*.py",
            "tests/test_caption_*.py",
            "tests/test_clock_minute.py",
            "tests/test_brightness.py",
            "tests/test_night_dim.py",
            "tests/test_overlay_settings.py",
            "tests/test_channel.py",
            "tests/test_tv_slide.py",
            "tests/test_control_panel*.py",
            "tests/test_kiosk_settings_dialog.py",
            "tests/test_now_playing_*.py",
            "tests/test_spotify_poll_backoff.py",
            "tests/test_spotify_live.py",
            "tests/test_splash.py",
            "tests/test_photo_focus.py",
            "tests/test_static_versioning.py",
            "tests/test_boot_handover.py",
            "tests/test_admin_address.py",
            "tests/test_player_shared.py",
            "tests/test_review_spotify.py",
            "tests/test_tv_screen.py",
        ],
    ),
    "TV page": (
        [
            "app/static/tv_screen.js",
            "app/static/tv.css",
            "app/static/tv_admin.js",
            "app/static/calendar_util.js",
            "app/static/player.js",
            "app/templates/tv_screen.html",
        ],
        [
            "tests/test_tv_*.py",
            "tests/test_channel.py",
            "tests/test_start_screen.py",
            "tests/test_settings_page.py",
            "tests/test_spotify_volume_buttons.py",
            "tests/test_control_panel_now_playing.py",
            "tests/test_spotify_live.py",
            "tests/test_player_shared.py",
            "tests/test_now_playing_refresh.py",
            "tests/test_review_spotify.py",
        ],
    ),
    "sound and Spotify": (
        [
            "app/routes_sound.py",
            "app/routes_spotify.py",
            "app/spotify.py",
            "app/static/sound.js",
            "app/static/sound.css",
            "app/static/player.js",
            "app/static/settings_sound.js",
            "app/static/showall.js",
            "app/templates/sound.html",
        ],
        [
            "tests/test_sound*.py",
            "tests/test_spotify*.py",
            "tests/test_settings_sound.py",
            "tests/test_settings_page.py",
            "tests/test_speaker_volume.py",
            "tests/test_control_panel*.py",
            "tests/test_kiosk_settings_dialog.py",
            "tests/test_now_playing_*.py",
            "tests/test_player_shared.py",
            "tests/test_show_all.py",
            "tests/test_review_spotify.py",
            "tests/test_bounded_work.py",
            "tests/test_tv_spotify*.py",
            "tests/test_tv_screen.py",
            "tests/test_helper_connect_bound.py",
        ],
    ),
    "settings": (
        [
            "app/routes_settings.py",
            "app/nightdim.py",
            "app/static/settings.js",
            "app/static/settings_sound.js",
            "app/static/ui.js",
            "app/templates/settings.html",
        ],
        [
            "tests/test_settings_*.py",
            "tests/test_interval_step.py",
            "tests/test_clock_caption_form.py",
            "tests/test_tv_admin*.py",
            "tests/test_brightness.py",
            "tests/test_overlay_settings.py",
            "tests/test_channel.py",
            "tests/test_kiosk_settings_dialog.py",
            "tests/test_admin_address.py",
            "tests/test_admin_live_updates.py",
            "tests/test_calendar.py",
            "tests/test_now_playing_cover.py",
            "tests/test_tv_screens.py",
            "tests/test_widgets.py",
            "tests/test_start_screen.py",
            "tests/test_tunnel.py",
            "tests/test_display_resume.py",
            "tests/test_photo_focus.py",
            "tests/test_weather.py",
        ],
    ),
    "weather": (
        [
            "app/weather.py",
        ],
        [
            "tests/test_weather.py",
            "tests/test_tv_weather.py",
            "tests/test_tv_touchscreen.py",
            "tests/test_tv_screen.py",
            "tests/test_settings_sse.py",
        ],
    ),
    "start and auth": (
        [
            "app/auth.py",
            "app/static/start.js",
            "app/static/about.js",
            "app/static/ui.js",
            "app/templates/start.html",
            "app/templates/about.html",
        ],
        [
            "tests/test_start_screen.py",
            "tests/test_tunnel.py",
            "tests/test_api_docs_off.py",
            "tests/test_title_close.py",
            "tests/test_static_versioning.py",
            "tests/test_https.py",
            "tests/test_spotify.py",
            "tests/test_admin_address.py",
            "tests/test_settings_sse.py",
        ],
    ),
    "deploy": (
        [
            "deploy/*",
        ],
        [
            "tests/test_deploy*.py",
            "tests/test_soloist_*.py",
            "tests/test_helper*.py",
            "tests/test_nginx_offline.py",
            "tests/test_https.py",
            "tests/test_tunnel.py",
            "tests/test_boot_*.py",
            "tests/test_kiosk_still.py",
            "tests/test_install_rollback.py",
            "tests/test_cec_pointer_rule.py",
            "tests/test_splash.py",
            "tests/test_review_spotify.py",
            "tests/test_settings_sound.py",
            "tests/test_speaker_volume.py",
            "tests/test_spotify_recovery.py",
            "tests/test_upload_admission.py",
        ],
    ),
    "core, run only with the full suite": (
        [],
        [
            "tests/test_db.py",
            "tests/test_healthz.py",
            "tests/test_no_comments.py",
        ],
    ),
    "test selection": (
        [
            "tests/run_changed.py",
        ],
        [
            "tests/test_run_changed.py",
        ],
    ),
}

IMPORT = re.compile(r"^from tests(?:\.(\w+)| import (\w+))", re.MULTILINE)

USES_CHROME = re.compile(
    r"\bdef \w+\([^)]*\b(?:chrome|browser)\b"
    r"|usefixtures\([^)]*\b(?:chrome|browser)\b"
    r"|_Chrome\("
    r"|win95\.css|admin\.css"
)


def _match(path, globs):
    return any(fnmatch(path, g) for g in globs)


def test_files(root=ROOT):
    return sorted(p.relative_to(root).as_posix() for p in (root / "tests").glob("test_*.py"))


def _importers(names, root=ROOT):
    found = set(names)
    graph = {}
    for t in test_files(root):
        text = (root / t).read_text(encoding="utf-8")
        graph[t] = {f"tests/{a or b}.py" for a, b in IMPORT.findall(text)}
    grew = True
    while grew:
        grew = False
        for t, deps in graph.items():
            if t not in found and deps & found:
                found.add(t)
                grew = True
    return found


def _css_readers(root=ROOT):
    return {
        t for t in test_files(root) if USES_CHROME.search((root / t).read_text(encoding="utf-8"))
    }


def select(paths, root=ROOT):
    paths = [p.replace("\\", "/").removeprefix("./") for p in paths]
    paths = [p for p in paths if p.startswith(WATCHED)]
    if not paths:
        return []
    all_tests = test_files(root)
    picked = set()
    changed_tests = set()
    for p in paths:
        if _match(p, SHARED):
            return "all"
        if fnmatch(p, "tests/test_*.py"):
            changed_tests.add(p)
            continue
        picked.update(EVERY_SOURCE_CHANGE)
        if _match(p, CHROME_CSS):
            picked.update(_css_readers(root))
            continue
        areas = [tests for sources, tests in AREAS.values() if _match(p, sources)]
        if not areas:
            return "all"
        for tests in areas:
            picked.update(t for t in all_tests if _match(t, tests))
    picked.update(_importers(changed_tests, root))
    return sorted(t for t in picked if (root / t).exists())


def unmapped(root=ROOT):
    sources = [s for s, _ in AREAS.values()]
    tests = [t for _, t in AREAS.values()] + [EVERY_SOURCE_CHANGE]
    missing = []
    for top in ("app", "deploy"):
        for p in sorted((root / top).rglob("*")):
            rel = p.relative_to(root).as_posix()
            if not p.is_file() or "__pycache__" in rel or _match(rel, SHARED + CHROME_CSS):
                continue
            if not any(_match(rel, s) for s in sources):
                missing.append(rel)
    for t in test_files(root):
        if not any(_match(t, g) for g in tests):
            missing.append(t)
    return missing


def changed_files():
    out = subprocess.run(
        ["git", "diff", "--name-only", "master"],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=True,
    ).stdout
    return out.split()


def main(argv):
    show = "--list" in argv
    args = [a for a in argv if a != "--list"]
    picked = select(args or changed_files())
    if show:
        if picked == "all":
            print("all")
        elif picked:
            print("\n".join(picked))
        return 0
    if not picked:
        return 0
    cmd = [sys.executable, "-m", "pytest", "-q", "-n", "4"]
    if picked != "all":
        cmd += picked
    return subprocess.call(cmd, cwd=ROOT)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
