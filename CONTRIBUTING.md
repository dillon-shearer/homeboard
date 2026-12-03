# Contributing

## Run it

Needs Python 3.11 or newer.

```
python -m venv .venv
python -m pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
```

Open http://localhost:8000/ for the board and http://localhost:8000/admin for the phone pages. Data goes to `./data` unless `HOMEBOARD_DATA` is set.

## Test it

```
python tests/run_changed.py
```

runs the tests for the areas your change touches. `python -m pytest -q -n 4` runs everything. Never use `-n auto`. See [Build and test](README.md#build-and-test) in the README.

## Rules

- **No code comments.** Not in Python, JS, CSS, HTML, shell or SQL. `tests/test_no_comments.py` fails on any comment. Say it in the commit message instead.
- **UI changes follow the [UI standard](docs/UI_STANDARD.md).** Read it before any change under `app/static` or `app/templates`.
- **Tests follow [When to write a test](README.md#when-to-write-a-test).** Cheapest layer that can see the bug, one test per behaviour, no fixed sleeps.
- **Surgical changes.** Change only what the task needs and keep all existing behaviour. Do not move or rename files under `app/` or `deploy/`: the Pi and the static URLs depend on those paths.
- **No secrets or personal data in the repo.** Keys, tokens, passwords, addresses and the like go in env files on the Pi (`/etc/homeboard/`), never in tracked files.

## How it fits together

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
