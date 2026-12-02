# Home Board

A DIY wall board. A Raspberry Pi drives a monitor that shows a full screen photo slideshow, and phones on the home LAN manage the photos through a small admin site.

UI changes follow the [UI standard](docs/UI_STANDARD.md).

## Build and test

Needs Python 3.11 or newer. There is no build step: the server is Python and the pages are plain HTML and JS.

Install the dependencies and the test tools:

```
python -m pip install -r requirements-dev.txt
```

Run the full suite:

```
python -m pytest -q -n 4
```

Never use `-n auto`: it starts one worker and one Chrome per core and locks up the PC.

The board's `test` step runs `python tests/run_changed.py`. A ticket runs only the tests for the areas its changed files belong to (lists, calendar, TV page, sound and Spotify, deploy and so on), using 4 workers. A change to a shared file (`app/main.py`, `app/db.py`, `tests/conftest.py`, requirements and the like) or to a file in no area runs the full suite. A change to `win95.css` or `admin.css` runs the Chrome tests only: every test file that uses the headless Chrome fixtures, plus every test file that names one of those CSS files. A ticket that changes no file under `app/`, `deploy/`, `tests/` or `requirements*.txt` runs nothing. `python tests/run_changed.py --list <files>` prints what would run. The area map lives in that script; `tests/test_run_changed.py` fails when a file under `app/` or `deploy/`, or a test file, is in no area, so add new files to it.

Test scratch files (pytest folders, Chrome profiles) always go to the local temp folder, `%LOCALAPPDATA%\Temp\homeboard-tests` on Windows and `/tmp/homeboard-tests` elsewhere, whatever TEMP, TMP and TMPDIR say. `tests/conftest.py` sets this.

### When to write a test

- A test pins a behaviour a user would notice break: a request that returns the wrong thing, a tap that does nothing, data that is lost. It does not assert markup, CSS values, element ids, a count of rows, a schema version number, or the full list of settings keys.
- Use the cheapest layer that can see the bug: pure Python first, then FastAPI TestClient, then the node fake-DOM harness, then headless Chrome. Chrome is only for touch, focus, layout overflow and page scripts the node harness cannot run.
- At most one Chrome session per page per file, and one file per page (TV page, lists page, photos page, screens window, sound page). A new Chrome check joins the existing file for that page as a new assertion inside the existing session. It does not launch another Chrome.
- No fixed sleeps. Wait by polling a condition with a bound (the pattern in tests/chrome.py). A sleep over 0.1 s is a bug.
- One new behaviour, one test. Do not add a second test for the same path from another angle, and do not keep an old test when a new one covers it.
- Before adding a test file, grep tests/ for one that already covers the page or module and add there.
- The one approved source-text test is tests/test_no_comments.py, which fails on any code comment.

Tests live under `tests/` as `test_*.py` files. The board runs the same two steps for each ticket: `worktree_setup` and `test` in `.kanban95/config.json`. Both skip cleanly while `requirements-dev.txt` or the tests do not exist yet.

## Run on the desktop

Create a venv and activate it (`.venv\Scripts\activate` on Windows, `source .venv/bin/activate` elsewhere), then install and start:

```
python -m venv .venv
python -m pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Open http://localhost:8000/healthz. Data goes to `./data` unless `HOMEBOARD_DATA` is set.

## Weather

The weather widget needs the internet. `GET /api/weather` looks up the place in `weather_location` (a zip or a town name, set in settings) and fetches a 7 day forecast from Open-Meteo (no account or key), with api.zippopotam.us as a fallback for zip lookup. It refreshes at most every 30 minutes and keeps the last good forecast in `weather.json` in the data dir, next to `homeboard.db` (`/var/lib/homeboard/weather.json` on the Pi). When the internet is down it serves that file, with `stale` true once it is older than 90 minutes.
