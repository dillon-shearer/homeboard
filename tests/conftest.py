import os
import tempfile
import threading
from pathlib import Path

import pytest

LOCAL_TEMP = Path(os.environ["LOCALAPPDATA"]) / "Temp" if os.name == "nt" else Path("/tmp")
SCRATCH = LOCAL_TEMP / "homeboard-tests"
SCRATCH.mkdir(parents=True, exist_ok=True)
for _name in ("TEMP", "TMP", "TMPDIR"):
    os.environ[_name] = str(SCRATCH)
tempfile.tempdir = None

from app import nightdim, spotify  # noqa: E402
from tests.chrome import browser, chrome, server  # noqa: E402, F401


@pytest.fixture(autouse=True)
def _no_spotify_settle(monkeypatch):
    monkeypatch.setattr(spotify, "SETTLE_S", ())


@pytest.fixture(autouse=True)
def _no_night_dim(monkeypatch):
    monkeypatch.setattr(nightdim, "start", lambda db_path: threading.Event())
