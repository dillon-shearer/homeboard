# Home Board

Home Board is a DIY family wall board. A Raspberry Pi drives a touchscreen on the wall that shows a photo slideshow and "TV screens" of widgets: the clock, the weather, the calendar, shopping lists and what is playing on Spotify. Everyone in the house runs it from their phone through a small web site on the home network, styled like Windows 95. It is a Python (FastAPI) app with plain HTML and JS pages and no build step.

| The board | The phone Start page |
| --- | --- |
| ![The board showing the Daily Brief TV screen](docs/img/board.png) | ![The phone Start page](docs/img/start.png) |

The screenshots use generated sample data (`python scripts/shot.py --readme docs/img`).

## Features

- **Photos and collections.** Upload photos from a phone, caption them, set a focus point, hide or delete them, and group them into collections. The board shows the chosen collections as a slideshow.
- **TV screens and widgets.** Lay out screens of widgets (clock, weather, calendar, lists, Spotify) on a grid from the phone. Swipe sideways on the board to change channel between the photos and each screen.
- **Lists.** Checklists and notes, edited on the phone, tickable on the board.
- **Calendar.** Events with times and repeats, shown on the board as a day or week.
- **Weather.** A 7 day forecast for a zip code or town, with no account or key.
- **Spotify.** The board is a Spotify Connect speaker that plays through a Bluetooth soundbar. Control playback, the queue, playlists and the volume from the phone or the board.
- **Control Panel.** Drag down on the board to open it: change channel, brightness, speaker and music, and the board settings.
- **Night dim.** The screen dims at a set time each night and comes back in the morning.
- **Away from home.** An optional https address and a password-protected Cloudflare Tunnel.

### Weather

The weather widget needs the internet. `GET /api/weather` looks up the place in `weather_location` (a zip or a town name, set in settings) and fetches a 7 day forecast from Open-Meteo (no account or key), with api.zippopotam.us as a fallback for zip lookup. It refreshes at most every 30 minutes and keeps the last good forecast in `weather.json` in the data dir, next to `homeboard.db` (`/var/lib/homeboard/weather.json` on the Pi). When the internet is down it serves that file, with `stale` true once it is older than 90 minutes.

## Hardware

- Raspberry Pi 4B with Raspberry Pi OS Lite (64-bit, Bookworm).
- A 10.1 inch 1024x600 HDMI touchscreen with USB touch (no driver needed).
- A Bluetooth soundbar for music.
- Phones on the same Wi-Fi.

## Run on a desktop

Create a venv and activate it (`.venv\Scripts\activate` on Windows, `source .venv/bin/activate` elsewhere), then install and start:

```
python -m venv .venv
python -m pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Open http://localhost:8000/ for the board and http://localhost:8000/admin for the phone pages. Data goes to `./data` unless `HOMEBOARD_DATA` is set. Spotify, the soundbar and reboot need the services on the Pi.

## Install on a Pi

Follow the [Pi setup guide](deploy/PI_SETUP.md). It takes a blank SD card to a working board, step by step, and covers https, the tunnel, the soundbar, Spotify, backups, updates and troubleshooting.

## Project layout

- `app/`: the FastAPI app: routes, database code, migrations, page templates and static files.
- `deploy/`: everything for the Pi: install script, systemd units, nginx config, kiosk and boot splash, the helper service, Soloist scripts and the setup guide.
- `docs/`: the UI standard, the architecture notes and the README screenshots.
- `scripts/`: developer tools: headless screenshots and the app icon.
- `tests/`: the pytest suite and the changed-files test runner.
- `.kanban95/`: settings for the Kanban95 board that the project's agents work from.

## Rules and docs

- [CONTRIBUTING.md](CONTRIBUTING.md): how to run and test, and the house rules.
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): the services on the Pi, the data dir, live updates and where each page's script lives.
- [docs/UI_STANDARD.md](docs/UI_STANDARD.md): the rules every UI change follows.
- [deploy/PI_SETUP.md](deploy/PI_SETUP.md): the Pi setup guide.
- [CLAUDE.md](CLAUDE.md): the short rule list for coding agents.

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

## License

MIT. See [LICENSE](LICENSE).
