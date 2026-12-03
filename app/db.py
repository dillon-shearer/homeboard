import contextlib
import re
import sqlite3
from datetime import UTC, date, datetime, time
from pathlib import Path

from app import settings

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
SETTINGS_FIELDS = (
    "interval_s",
    "transition",
    "fit",
    "shuffle",
    "captions",
    "channel",
    "channel_timeout_min",
    "screen_id",
    "clock_size",
    "caption_size",
    "clock_pos",
    "caption_pos",
    "clock_on_top",
    "date_size",
    "date_pos",
    "date_on_top",
    "date_show",
    "cover_size",
    "cover_pos",
    "cover_on_top",
    "cover_show",
    "brightness",
    "weather_location",
    "speaker_idle_minutes",
    "speaker_volume",
    "night_dim",
    "night_start",
    "night_end",
    "night_brightness",
    "day_brightness",
)
FITS = ("contain", "cover")
CHANNELS = ("photos", "screen")
CHANNEL_TIMEOUTS = (0, 2, 5, 10, 30)
POSITIONS = (
    "top-left",
    "top-center",
    "top-right",
    "middle-left",
    "middle-center",
    "middle-right",
    "bottom-left",
    "bottom-center",
    "bottom-right",
)
NIGHT_FIELDS = ("night_dim", "night_start", "night_end", "night_brightness", "day_brightness")
CLOCK_TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
OVERLAY_SIZE_MIN = 2
OVERLAY_SIZE_MAX = 12
LIST_KINDS = ("checklist", "notes")
LIST_NAME_MAX = 60
SCREEN_NAME_MAX = 60
COLLECTION_NAME_MAX = 60
WIDGET_KINDS = ("clock", "weather", "calendar", "lists", "spotify")
WIDGET_SIZES = ((2, 2), (2, 1), (1, 2), (1, 1))
ALLOWED_SIZES = {
    "clock": ((2, 1), (1, 1)),
    "weather": WIDGET_SIZES,
    "calendar": WIDGET_SIZES,
    "lists": WIDGET_SIZES,
    "spotify": WIDGET_SIZES,
}
GRID_COLS = 2
GRID_ROWS = 2
WEATHER_LOCATION_MAX = 40
ITEM_TEXT_MAX = 200
EVENT_TITLE_MAX = 120
REPEATS = ("never", "weekly", "monthly", "yearly")
_UNSET = object()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@contextlib.contextmanager
def _write_lock(conn: sqlite3.Connection):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.rollback()
        raise
    conn.commit()


def connect(path=None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path or settings.DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _migration_files():
    files = []
    for f in MIGRATIONS_DIR.glob("*.sql"):
        m = re.match(r"(\d+)_", f.name)
        if m:
            files.append((int(m.group(1)), f))
    return sorted(files)


def migrate(conn: sqlite3.Connection) -> int:
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY)")
    conn.commit()
    current = conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_version").fetchone()[0]
    foreign_keys = conn.execute("PRAGMA foreign_keys").fetchone()[0]
    conn.execute("PRAGMA foreign_keys=OFF")
    try:
        for version, f in _migration_files():
            if version <= current:
                continue
            sql = f.read_text(encoding="utf-8")
            try:
                conn.executescript(
                    f"BEGIN;\n{sql}\nINSERT INTO schema_version (version) VALUES ({version});"
                )
                if version in _MIGRATION_STEPS:
                    _MIGRATION_STEPS[version](conn)
                if foreign_keys and conn.execute("PRAGMA foreign_key_check").fetchone():
                    raise sqlite3.IntegrityError(f"migration {version} broke a foreign key")
                conn.commit()
            except Exception:
                if conn.in_transaction:
                    conn.rollback()
                raise
            current = version
    finally:
        conn.execute(f"PRAGMA foreign_keys={'ON' if foreign_keys else 'OFF'}")
    return current


def list_photos(
    conn: sqlite3.Connection, enabled_only=False, collection_id=None
) -> list[sqlite3.Row]:
    sql = "SELECT * FROM photos WHERE 1 = 1"
    args = []
    if enabled_only:
        sql += " AND enabled = 1"
    if collection_id is not None:
        sql += " AND id IN (SELECT photo_id FROM photo_collections WHERE collection_id = ?)"
        args.append(collection_id)
    return conn.execute(sql + " ORDER BY sort_order, id", args).fetchall()


_POOL_WHERE = (
    " WHERE p.enabled = 1 AND EXISTS (SELECT 1 FROM photo_collections pc"
    " JOIN collections c ON c.id = pc.collection_id"
    " WHERE pc.photo_id = p.id AND c.active = 1)"
)


def list_pool(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT p.* FROM photos p" + _POOL_WHERE + " ORDER BY p.sort_order, p.id"
    ).fetchall()


def pool_count(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM photos p" + _POOL_WHERE).fetchone()[0]


def photo_collection_ids(conn: sqlite3.Connection, photo_ids=None) -> dict[int, list[int]]:
    sql = (
        "SELECT pc.photo_id, pc.collection_id FROM photo_collections pc"
        " JOIN collections c ON c.id = pc.collection_id"
    )
    args = []
    if photo_ids is not None:
        photo_ids = list(photo_ids)
        if not photo_ids:
            return {}
        sql += f" WHERE pc.photo_id IN ({', '.join('?' * len(photo_ids))})"
        args = photo_ids
    out: dict[int, list[int]] = {}
    for r in conn.execute(sql + " ORDER BY c.sort_order, c.id", args):
        out.setdefault(r["photo_id"], []).append(r["collection_id"])
    return out


def unknown_photo_ids(conn: sqlite3.Connection, ids) -> list[int]:
    known = {r[0] for r in conn.execute("SELECT id FROM photos")}
    return [i for i in dict.fromkeys(ids) if i not in known]


def unknown_collection_ids(conn: sqlite3.Connection, ids) -> list[int]:
    known = {r[0] for r in conn.execute("SELECT id FROM collections")}
    return [i for i in dict.fromkeys(ids) if i not in known]


def set_photo_collections(conn: sqlite3.Connection, photo_id: int, collection_ids) -> None:
    with conn:
        conn.execute("DELETE FROM photo_collections WHERE photo_id = ?", (photo_id,))
        conn.executemany(
            "INSERT INTO photo_collections (photo_id, collection_id) VALUES (?, ?)",
            [(photo_id, c) for c in dict.fromkeys(collection_ids)],
        )


def get_photo(conn: sqlite3.Connection, id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM photos WHERE id = ?", (id,)).fetchone()


def insert_photo(
    conn: sqlite3.Connection,
    filename: str,
    thumb: str,
    width: int,
    height: int,
    caption: str | None = None,
    uploaded_by: str | None = None,
    enabled: bool = True,
    source_sha256: str | None = None,
    collection_ids=None,
) -> sqlite3.Row:
    with conn:
        cur = conn.execute(
            "INSERT INTO photos (filename, thumb, caption, enabled, sort_order, width, height,"
            " uploaded_at, uploaded_by, source_sha256)"
            " VALUES (?, ?, ?, ?, (SELECT COALESCE(MAX(sort_order), 0) + 10 FROM photos),"
            " ?, ?, ?, ?, ?)",
            (
                filename,
                thumb,
                caption,
                int(enabled),
                width,
                height,
                _now(),
                uploaded_by,
                source_sha256,
            ),
        )
        if collection_ids is None:
            conn.execute(
                "INSERT INTO photo_collections (photo_id, collection_id)"
                " SELECT ?, id FROM collections WHERE active = 1",
                (cur.lastrowid,),
            )
        else:
            conn.executemany(
                "INSERT OR IGNORE INTO photo_collections (photo_id, collection_id) VALUES (?, ?)",
                [(cur.lastrowid, c) for c in collection_ids],
            )
    return get_photo(conn, cur.lastrowid)


def has_source_sha256(conn: sqlite3.Connection, source_sha256: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM photos WHERE source_sha256 = ? LIMIT 1", (source_sha256,)
    ).fetchone()
    return row is not None


def update_photo(
    conn: sqlite3.Connection,
    id: int,
    caption=_UNSET,
    enabled=_UNSET,
    focus_x=_UNSET,
    focus_y=_UNSET,
) -> sqlite3.Row | None:
    fields = {}
    if caption is not _UNSET:
        fields["caption"] = caption
    if enabled is not _UNSET:
        fields["enabled"] = int(enabled)
    if focus_x is not _UNSET:
        fields["focus_x"] = int(focus_x)
    if focus_y is not _UNSET:
        fields["focus_y"] = int(focus_y)
    if fields:
        sets = ", ".join(f"{k} = ?" for k in fields)
        with conn:
            conn.execute(f"UPDATE photos SET {sets} WHERE id = ?", (*fields.values(), id))
    return get_photo(conn, id)


def delete_photo(conn: sqlite3.Connection, id: int) -> sqlite3.Row | None:
    row = get_photo(conn, id)
    if row is not None:
        with conn:
            conn.execute("DELETE FROM photos WHERE id = ?", (id,))
    return row


def set_order(conn: sqlite3.Connection, ids) -> None:
    ordered = list(dict.fromkeys(int(i) for i in ids))
    given = set(ordered)
    rest = [r["id"] for r in list_photos(conn) if r["id"] not in given]
    with conn:
        for n, pid in enumerate(ordered + rest, start=1):
            conn.execute("UPDATE photos SET sort_order = ? WHERE id = ?", (n * 10, pid))


_COLLECTION_SELECT = (
    "SELECT c.*, (SELECT COUNT(*) FROM photo_collections pc WHERE pc.collection_id = c.id)"
    " AS count FROM collections c"
)


def list_collections(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(_COLLECTION_SELECT + " ORDER BY c.sort_order, c.id").fetchall()


def get_collection(conn: sqlite3.Connection, id: int) -> sqlite3.Row | None:
    return conn.execute(_COLLECTION_SELECT + " WHERE c.id = ?", (id,)).fetchone()


def _check_collection_name(conn: sqlite3.Connection, name, exclude_id=None) -> str:
    name = _clean_text(name, COLLECTION_NAME_MAX, "name")
    for r in conn.execute("SELECT id, name FROM collections"):
        if r["id"] != exclude_id and r["name"].casefold() == name.casefold():
            raise ValueError("a collection with that name already exists")
    return name


def create_collection(conn: sqlite3.Connection, name) -> sqlite3.Row:
    with _write_lock(conn):
        name = _check_collection_name(conn, name)
        cur = conn.execute(
            "INSERT INTO collections (name, active, sort_order, created_at)"
            " VALUES (?, 0, (SELECT COALESCE(MAX(sort_order), 0) + 10 FROM collections), ?)",
            (name, _now()),
        )
    return get_collection(conn, cur.lastrowid)


def update_collection(
    conn: sqlite3.Connection, id: int, name=_UNSET, active=_UNSET
) -> sqlite3.Row | None:
    with _write_lock(conn):
        if conn.execute("SELECT 1 FROM collections WHERE id = ?", (id,)).fetchone() is None:
            return None
        fields = {}
        if name is not _UNSET:
            fields["name"] = _check_collection_name(conn, name, exclude_id=id)
        if active is not _UNSET:
            fields["active"] = int(bool(active))
        if fields:
            sets = ", ".join(f"{k} = ?" for k in fields)
            conn.execute(f"UPDATE collections SET {sets} WHERE id = ?", (*fields.values(), id))
    return get_collection(conn, id)


class LastCollectionError(Exception):
    pass


def delete_collection(conn: sqlite3.Connection, id: int) -> sqlite3.Row | None:
    with _write_lock(conn):
        row = get_collection(conn, id)
        if row is None:
            return None
        if conn.execute("SELECT COUNT(*) FROM collections").fetchone()[0] <= 1:
            raise LastCollectionError("keep at least one collection")
        conn.execute("DELETE FROM collections WHERE id = ?", (id,))
    return row


def change_collection_photos(
    conn: sqlite3.Connection, id: int, add=(), remove=()
) -> sqlite3.Row | None:
    with conn:
        conn.executemany(
            "INSERT OR IGNORE INTO photo_collections (photo_id, collection_id) VALUES (?, ?)",
            [(p, id) for p in dict.fromkeys(add)],
        )
        conn.executemany(
            "DELETE FROM photo_collections WHERE photo_id = ? AND collection_id = ?",
            [(p, id) for p in dict.fromkeys(remove)],
        )
    return get_collection(conn, id)


def get_settings(conn: sqlite3.Connection) -> sqlite3.Row:
    return conn.execute("SELECT * FROM settings WHERE id = 1").fetchone()


def update_settings(conn: sqlite3.Connection, **fields) -> sqlite3.Row:
    unknown = set(fields) - set(SETTINGS_FIELDS)
    if unknown:
        raise ValueError(f"unknown settings: {', '.join(sorted(unknown))}")
    if "interval_s" in fields:
        v = fields["interval_s"]
        if isinstance(v, bool) or not isinstance(v, int) or not 5 <= v <= 600:
            raise ValueError("interval_s must be an integer from 5 to 600")
    if "fit" in fields and fields["fit"] not in FITS:
        raise ValueError("fit must be 'contain' or 'cover'")
    if "channel" in fields and fields["channel"] not in CHANNELS:
        raise ValueError("channel must be 'photos' or 'screen'")
    if "channel_timeout_min" in fields:
        v = fields["channel_timeout_min"]
        if isinstance(v, bool) or v not in CHANNEL_TIMEOUTS:
            raise ValueError("channel_timeout_min must be one of 0, 2, 5, 10, 30")
    for k in ("clock_size", "caption_size", "date_size", "cover_size"):
        if k in fields:
            v = fields[k]
            if isinstance(v, bool) or not isinstance(v, int):
                raise ValueError(f"{k} must be an integer")
            if not OVERLAY_SIZE_MIN <= v <= OVERLAY_SIZE_MAX:
                raise ValueError(f"{k} must be from {OVERLAY_SIZE_MIN} to {OVERLAY_SIZE_MAX}")
    for k in ("clock_pos", "caption_pos", "date_pos", "cover_pos"):
        if k in fields and fields[k] not in POSITIONS:
            raise ValueError(f"{k} must be one of {', '.join(POSITIONS)}")
    for k in ("brightness", "night_brightness", "day_brightness"):
        if k in fields:
            v = fields[k]
            if isinstance(v, bool) or not isinstance(v, int) or not 10 <= v <= 100:
                raise ValueError(f"{k} must be an integer from 10 to 100")
    for k in ("night_start", "night_end"):
        if k in fields and not (isinstance(fields[k], str) and CLOCK_TIME.fullmatch(fields[k])):
            raise ValueError(f"{k} must be a time as HH:MM")
    if any(k in fields for k in NIGHT_FIELDS):
        fields["night_dim_last"] = None
    if "speaker_idle_minutes" in fields:
        v = fields["speaker_idle_minutes"]
        if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 120:
            raise ValueError("speaker_idle_minutes must be an integer from 1 to 120")
    if "speaker_volume" in fields:
        v = fields["speaker_volume"]
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 100:
            raise ValueError("speaker_volume must be an integer from 0 to 100")
    if "weather_location" in fields:
        v = fields["weather_location"]
        if not isinstance(v, str):
            raise ValueError("weather_location must be text")
        fields["weather_location"] = _clean_text(v, WEATHER_LOCATION_MAX, "weather_location")
        fields.update(weather_lat=None, weather_lon=None, weather_name=None)
    for k in (
        "transition",
        "shuffle",
        "captions",
        "clock_on_top",
        "date_on_top",
        "date_show",
        "cover_on_top",
        "cover_show",
        "night_dim",
    ):
        if k in fields:
            fields[k] = int(fields[k])
    fields["updated_at"] = _now()
    sets = ", ".join(f"{k} = ?" for k in fields)
    with _write_lock(conn):
        if "night_start" in fields or "night_end" in fields:
            current = get_settings(conn)
            start = fields.get("night_start", current["night_start"])
            end = fields.get("night_end", current["night_end"])
            if start == end:
                raise ValueError("night_start and night_end must differ")
        if "screen_id" in fields:
            fields["screen_id"] = _check_screen_id(conn, fields["screen_id"])
        conn.execute(f"UPDATE settings SET {sets} WHERE id = 1", tuple(fields.values()))
    return get_settings(conn)


def apply_night_level(conn: sqlite3.Connection, seen: sqlite3.Row, level: int, stamp: str) -> bool:
    with conn:
        cur = conn.execute(
            "UPDATE settings SET brightness = ?, night_dim_last = ?, updated_at = ?"
            " WHERE id = 1 AND night_dim = 1 AND night_start = ? AND night_end = ?"
            " AND night_brightness = ? AND day_brightness = ? AND night_dim_last IS ?",
            (
                level,
                stamp,
                _now(),
                seen["night_start"],
                seen["night_end"],
                seen["night_brightness"],
                seen["day_brightness"],
                seen["night_dim_last"],
            ),
        )
    return cur.rowcount == 1


def set_weather_place(conn: sqlite3.Connection, location: str, lat, lon, name) -> bool:
    with conn:
        cur = conn.execute(
            "UPDATE settings SET weather_lat = ?, weather_lon = ?, weather_name = ?"
            " WHERE id = 1 AND weather_location = ?",
            (lat, lon, name, location),
        )
    return cur.rowcount == 1


def get_current_photo_id(conn: sqlite3.Connection) -> int | None:
    return get_settings(conn)["current_photo_id"]


def set_current_photo_id(conn: sqlite3.Connection, id: int | None) -> None:
    with conn:
        conn.execute(
            "UPDATE settings SET current_photo_id = ? WHERE id = 1 AND current_photo_id IS NOT ?",
            (id, id),
        )


def _clean_text(value, limit: int, label: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError(f"{label} cannot be empty")
    if len(value) > limit:
        raise ValueError(f"{label} must be at most {limit} characters")
    return value


def _check_kind(kind) -> str:
    if kind not in LIST_KINDS:
        raise ValueError("kind must be 'checklist' or 'notes'")
    return kind


def list_lists(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM lists ORDER BY sort_order, id").fetchall()


def get_list(conn: sqlite3.Connection, id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM lists WHERE id = ?", (id,)).fetchone()


def create_list(conn: sqlite3.Connection, name, kind="checklist") -> sqlite3.Row:
    name = _clean_text(name, LIST_NAME_MAX, "name")
    kind = _check_kind(kind)
    with conn:
        cur = conn.execute(
            "INSERT INTO lists (name, kind, sort_order, created_at)"
            " VALUES (?, ?, (SELECT COALESCE(MAX(sort_order), 0) + 10 FROM lists), ?)",
            (name, kind, _now()),
        )
    return get_list(conn, cur.lastrowid)


def update_list(
    conn: sqlite3.Connection,
    id: int,
    name=_UNSET,
    kind=_UNSET,
    tv_open=_UNSET,
) -> sqlite3.Row | None:
    fields = {}
    if name is not _UNSET:
        fields["name"] = _clean_text(name, LIST_NAME_MAX, "name")
    if kind is not _UNSET:
        fields["kind"] = _check_kind(kind)
    if tv_open is not _UNSET:
        fields["tv_open"] = int(tv_open)
    if fields:
        sets = ", ".join(f"{k} = ?" for k in fields)
        with conn:
            conn.execute(f"UPDATE lists SET {sets} WHERE id = ?", (*fields.values(), id))
    return get_list(conn, id)


def delete_list(conn: sqlite3.Connection, id: int) -> sqlite3.Row | None:
    row = get_list(conn, id)
    if row is not None:
        with conn:
            conn.execute("DELETE FROM lists WHERE id = ?", (id,))
    return row


def reorder_lists(conn: sqlite3.Connection, ids) -> None:
    ordered = list(dict.fromkeys(int(i) for i in ids))
    known = [r["id"] for r in list_lists(conn)]
    unknown = [i for i in ordered if i not in known]
    if unknown:
        raise ValueError(f"unknown list ids: {unknown}")
    rest = [i for i in known if i not in set(ordered)]
    with conn:
        for n, lid in enumerate(ordered + rest, start=1):
            conn.execute("UPDATE lists SET sort_order = ? WHERE id = ?", (n * 10, lid))


def _check_screen_id(conn: sqlite3.Connection, screen_id) -> int | None:
    if screen_id is None:
        return None
    if get_screen(conn, screen_id) is None:
        raise ValueError(f"unknown screen id: {screen_id}")
    return screen_id


def list_screens(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM tv_screens ORDER BY sort_order, id").fetchall()


def get_screen(conn: sqlite3.Connection, id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM tv_screens WHERE id = ?", (id,)).fetchone()


def create_screen(conn: sqlite3.Connection, name) -> sqlite3.Row:
    name = _clean_text(name, SCREEN_NAME_MAX, "name")
    with conn:
        cur = conn.execute(
            "INSERT INTO tv_screens (name, sort_order, created_at)"
            " VALUES (?, (SELECT COALESCE(MAX(sort_order), 0) + 10 FROM tv_screens), ?)",
            (name, _now()),
        )
    return get_screen(conn, cur.lastrowid)


def update_screen(conn: sqlite3.Connection, id: int, name=_UNSET) -> sqlite3.Row | None:
    if name is not _UNSET:
        name = _clean_text(name, SCREEN_NAME_MAX, "name")
        with conn:
            conn.execute("UPDATE tv_screens SET name = ? WHERE id = ?", (name, id))
    return get_screen(conn, id)


def delete_screen(conn: sqlite3.Connection, id: int) -> sqlite3.Row | None:
    with _write_lock(conn):
        row = get_screen(conn, id)
        if row is None:
            return None
        s = get_settings(conn)
        showing = s["screen_id"] if s["screen_id"] is not None else list_screens(conn)[0]["id"]
        if s["channel"] == "screen" and showing == id:
            conn.execute("UPDATE settings SET channel = 'photos' WHERE id = 1")
        conn.execute("UPDATE settings SET screen_id = NULL WHERE screen_id = ?", (id,))
        conn.execute("DELETE FROM tv_screens WHERE id = ?", (id,))
    return row


def reorder_screens(conn: sqlite3.Connection, ids) -> None:
    ordered = list(dict.fromkeys(int(i) for i in ids))
    known = [r["id"] for r in list_screens(conn)]
    unknown = [i for i in ordered if i not in known]
    if unknown:
        raise ValueError(f"unknown screen ids: {unknown}")
    rest = [i for i in known if i not in set(ordered)]
    with conn:
        for n, sid in enumerate(ordered + rest, start=1):
            conn.execute("UPDATE tv_screens SET sort_order = ? WHERE id = ?", (n * 10, sid))


def _fill_widget_cells(conn: sqlite3.Connection) -> None:
    screens = [r[0] for r in conn.execute("SELECT DISTINCT screen_id FROM widgets")]
    for sid in screens:
        taken = set()
        for wd in list_widgets(conn, sid):
            w, h = wd["w"], wd["h"]
            free = [
                (c, r) for r in range(GRID_ROWS) for c in range(GRID_COLS) if (c, r) not in taken
            ]
            if not free:
                break
            col, row = free[0]
            cells = {(col + dc, row + dr) for dc in range(w) for dr in range(h)}
            if col + w > GRID_COLS or row + h > GRID_ROWS or cells & taken:
                break
            taken |= cells
            conn.execute("UPDATE widgets SET col = ?, row = ? WHERE id = ?", (col, row, wd["id"]))


_MIGRATION_STEPS = {13: _fill_widget_cells}


def list_widgets(conn: sqlite3.Connection, screen_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM widgets WHERE screen_id = ? ORDER BY sort_order, id", (screen_id,)
    ).fetchall()


def get_widget(conn: sqlite3.Connection, id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM widgets WHERE id = ?", (id,)).fetchone()


def _check_size(kind: str, w, h) -> tuple[int, int]:
    if isinstance(w, bool) or isinstance(h, bool) or (w, h) not in ALLOWED_SIZES[kind]:
        sizes = ", ".join(f"{sw}x{sh}" for sw, sh in ALLOWED_SIZES[kind])
        raise ValueError(f"a {kind} widget must be {sizes}")
    return w, h


def _check_cell(v, label: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or v < 0:
        raise ValueError(f"{label} must be a whole number from 0")
    return v


def _check_layout(widgets) -> None:
    taken = set()
    for wd in widgets:
        col, row, w, h = wd["col"], wd["row"], wd["w"], wd["h"]
        if col + w > GRID_COLS or row + h > GRID_ROWS:
            raise ValueError(f"a {w}x{h} widget at column {col}, row {row} leaves the grid")
        cells = {(col + dc, row + dr) for dc in range(w) for dr in range(h)}
        if cells & taken:
            raise ValueError(f"a {w}x{h} widget at column {col}, row {row} overlaps another widget")
        taken |= cells


def _check_widget_list(conn: sqlite3.Connection, kind: str, list_id) -> int | None:
    if list_id is None:
        return None
    if kind != "lists":
        raise ValueError("list_id is only for lists widgets")
    if get_list(conn, list_id) is None:
        raise ValueError(f"unknown list id: {list_id}")
    return list_id


def add_widget(
    conn: sqlite3.Connection, screen_id: int, kind, col, row, w=None, h=None, list_id=None
) -> sqlite3.Row:
    if kind not in WIDGET_KINDS:
        raise ValueError(f"kind must be one of {', '.join(WIDGET_KINDS)}")
    list_id = _check_widget_list(conn, kind, list_id)
    col, row = _check_cell(col, "col"), _check_cell(row, "row")
    if w is None and h is None:
        sizes = ALLOWED_SIZES[kind]
    else:
        sizes = [_check_size(kind, 1 if w is None else w, 1 if h is None else h)]
    with _write_lock(conn):
        current = [dict(r) for r in list_widgets(conn, screen_id)]
        error = None
        for sw, sh in sizes:
            try:
                _check_layout([*current, {"col": col, "row": row, "w": sw, "h": sh}])
            except ValueError as e:
                error = error or e
                continue
            cur = conn.execute(
                "INSERT INTO widgets (screen_id, kind, list_id, w, h, col, row, sort_order,"
                " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, (SELECT COALESCE(MAX(sort_order), 0)"
                " + 10 FROM widgets WHERE screen_id = ?), ?)",
                (screen_id, kind, list_id, sw, sh, col, row, screen_id, _now()),
            )
            break
        else:
            raise error
    return get_widget(conn, cur.lastrowid)


def update_widget(
    conn: sqlite3.Connection,
    id: int,
    w=_UNSET,
    h=_UNSET,
    col=_UNSET,
    row=_UNSET,
    list_id=_UNSET,
) -> sqlite3.Row | None:
    with _write_lock(conn):
        current = get_widget(conn, id)
        if current is None:
            return None
        _update_widget(conn, current, w, h, col, row, list_id)
    return get_widget(conn, id)


def _update_widget(conn: sqlite3.Connection, current, w, h, col, row, list_id) -> None:
    id = current["id"]
    fields = {}
    if w is not _UNSET or h is not _UNSET:
        fields["w"], fields["h"] = _check_size(
            current["kind"],
            current["w"] if w is _UNSET else w,
            current["h"] if h is _UNSET else h,
        )
    if col is not _UNSET:
        fields["col"] = _check_cell(col, "col")
    if row is not _UNSET:
        fields["row"] = _check_cell(row, "row")
    if list_id is not _UNSET:
        fields["list_id"] = _check_widget_list(conn, current["kind"], list_id)
    changes = {id: fields}
    if fields.keys() & {"w", "h", "col", "row"}:
        layout = {r["id"]: dict(r) for r in list_widgets(conn, current["screen_id"])}
        me = {**layout[id], **fields}
        if (me["col"], me["row"]) != (current["col"], current["row"]):
            for other in layout.values():
                if other["id"] != id and (other["col"], other["row"]) == (me["col"], me["row"]):
                    changes[other["id"]] = {"col": current["col"], "row": current["row"]}
        for wid, change in changes.items():
            layout[wid].update(change)
        _check_layout(layout.values())
    for wid, change in changes.items():
        if change:
            sets = ", ".join(f"{k} = ?" for k in change)
            conn.execute(f"UPDATE widgets SET {sets} WHERE id = ?", (*change.values(), wid))


def delete_widget(conn: sqlite3.Connection, id: int) -> sqlite3.Row | None:
    row = get_widget(conn, id)
    if row is not None:
        with conn:
            conn.execute("DELETE FROM widgets WHERE id = ?", (id,))
    return row


def list_items(conn: sqlite3.Connection, list_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM list_items WHERE list_id = ? ORDER BY pinned DESC, sort_order, id",
        (list_id,),
    ).fetchall()


def get_item(conn: sqlite3.Connection, id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM list_items WHERE id = ?", (id,)).fetchone()


def add_item(conn: sqlite3.Connection, list_id: int, text) -> sqlite3.Row:
    text = _clean_text(text, ITEM_TEXT_MAX, "text")
    with conn:
        cur = conn.execute(
            "INSERT INTO list_items (list_id, text, sort_order, created_at)"
            " VALUES (?, ?, (SELECT COALESCE(MAX(sort_order), 0) + 10 FROM list_items"
            " WHERE list_id = ?), ?)",
            (list_id, text, list_id, _now()),
        )
    return get_item(conn, cur.lastrowid)


def update_item(
    conn: sqlite3.Connection, id: int, text=_UNSET, done=_UNSET, pinned=_UNSET
) -> sqlite3.Row | None:
    fields = {}
    if text is not _UNSET:
        fields["text"] = _clean_text(text, ITEM_TEXT_MAX, "text")
    if done is not _UNSET:
        fields["done"] = int(done)
    if pinned is not _UNSET:
        fields["pinned"] = int(pinned)
    if fields:
        sets = ", ".join(f"{k} = ?" for k in fields)
        with conn:
            conn.execute(f"UPDATE list_items SET {sets} WHERE id = ?", (*fields.values(), id))
    return get_item(conn, id)


def delete_item(conn: sqlite3.Connection, id: int) -> sqlite3.Row | None:
    row = get_item(conn, id)
    if row is not None:
        with conn:
            conn.execute("DELETE FROM list_items WHERE id = ?", (id,))
    return row


def reorder_items(conn: sqlite3.Connection, list_id: int, ids) -> None:
    ordered = list(dict.fromkeys(int(i) for i in ids))
    known = [
        r["id"]
        for r in conn.execute(
            "SELECT id FROM list_items WHERE list_id = ? ORDER BY sort_order, id", (list_id,)
        )
    ]
    unknown = [i for i in ordered if i not in known]
    if unknown:
        raise ValueError(f"unknown item ids: {unknown}")
    rest = [i for i in known if i not in set(ordered)]
    with conn:
        for n, iid in enumerate(ordered + rest, start=1):
            conn.execute("UPDATE list_items SET sort_order = ? WHERE id = ?", (n * 10, iid))


def clear_done(conn: sqlite3.Connection, list_id: int) -> int:
    with conn:
        cur = conn.execute("DELETE FROM list_items WHERE list_id = ? AND done = 1", (list_id,))
    return cur.rowcount


def _check_date(value) -> str:
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        raise ValueError("date must be YYYY-MM-DD") from None


def _check_time(value) -> str | None:
    if value is None:
        return None
    try:
        at = time.fromisoformat(value)
    except (TypeError, ValueError):
        at = None
    if at is None or at.tzinfo is not None:
        raise ValueError("time must be HH:MM")
    return at.isoformat(timespec="minutes")


def _check_repeat(repeat) -> str:
    if repeat not in REPEATS:
        raise ValueError("repeat must be one of never, weekly, monthly, yearly")
    return repeat


def list_events(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM events ORDER BY date, time, id").fetchall()


def get_event(conn: sqlite3.Connection, id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM events WHERE id = ?", (id,)).fetchone()


def create_event(conn: sqlite3.Connection, title, day, at=None, repeat="never") -> sqlite3.Row:
    values = (
        _clean_text(title, EVENT_TITLE_MAX, "title"),
        _check_date(day),
        _check_time(at),
        _check_repeat(repeat),
        _now(),
    )
    with conn:
        cur = conn.execute(
            "INSERT INTO events (title, date, time, repeat, created_at) VALUES (?, ?, ?, ?, ?)",
            values,
        )
    return get_event(conn, cur.lastrowid)


def update_event(conn: sqlite3.Connection, id: int, **changes) -> sqlite3.Row | None:
    checks = {
        "title": lambda v: _clean_text(v, EVENT_TITLE_MAX, "title"),
        "date": _check_date,
        "time": _check_time,
        "repeat": _check_repeat,
    }
    unknown = set(changes) - set(checks)
    if unknown:
        raise ValueError(f"unknown event fields: {', '.join(sorted(unknown))}")
    fields = {k: checks[k](v) for k, v in changes.items()}
    if fields:
        sets = ", ".join(f"{k} = ?" for k in fields)
        with conn:
            conn.execute(f"UPDATE events SET {sets} WHERE id = ?", (*fields.values(), id))
    return get_event(conn, id)


def delete_event(conn: sqlite3.Connection, id: int) -> sqlite3.Row | None:
    row = get_event(conn, id)
    if row is not None:
        with conn:
            conn.execute("DELETE FROM events WHERE id = ?", (id,))
    return row


def list_spotify_playlists(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT id, name, cover FROM spotify_playlists ORDER BY position"
    ).fetchall()


def set_spotify_playlists(conn: sqlite3.Connection, playlists) -> list[sqlite3.Row]:
    rows = list({p["id"]: p for p in playlists}.values())
    with conn:
        conn.execute("DELETE FROM spotify_playlists")
        conn.executemany(
            "INSERT INTO spotify_playlists (id, name, cover, position) VALUES (?, ?, ?, ?)",
            [(p["id"], p.get("name"), p.get("cover"), n) for n, p in enumerate(rows)],
        )
    return list_spotify_playlists(conn)
