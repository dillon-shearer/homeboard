import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import db, events
from app.main import create_app


def _jpeg(color):
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        yield c


def _upload(client, n, query=""):
    start = len(client.get("/api/photos?all=1").json())
    files = [
        ("files", (f"{i}.jpg", _jpeg(((start + i) * 40, 10, 200)), "image/jpeg")) for i in range(n)
    ]
    r = client.post("/api/photos" + query, files=files)
    assert r.status_code == 201
    return [p["id"] for p in r.json()["created"]]


def _ids(client, query=""):
    return [p["id"] for p in client.get("/api/photos" + query).json()]


def _collections(client):
    return {c["name"]: c for c in client.get("/api/collections").json()}


def _new(client, name):
    r = client.post("/api/collections", json={"name": name})
    assert r.status_code == 201
    return r.json()["id"]


def _active(client, id, on):
    assert client.patch(f"/api/collections/{id}", json={"active": on}).status_code == 200


def test_migration_puts_existing_photos_in_initial_board(tmp_path, monkeypatch):
    path = tmp_path / "homeboard.db"
    conn = db.connect(path)
    files = db._migration_files()
    monkeypatch.setattr(db, "_migration_files", lambda: [f for f in files if f[0] <= 20])
    db.migrate(conn)
    with conn:
        for i in range(3):
            conn.execute(
                "INSERT INTO photos (filename, thumb, sort_order, width, height, uploaded_at)"
                " VALUES (?, ?, ?, 10, 10, '2026-01-01')",
                (f"{i}.jpg", f"{i}.t.jpg", i),
            )
    monkeypatch.setattr(db, "_migration_files", lambda: files)
    db.migrate(conn)
    conn.close()
    with TestClient(create_app(tmp_path)) as c:
        assert c.get("/api/collections").json() == [
            {"id": 1, "name": "Initial board", "active": True, "count": 3}
        ]
        assert len(_ids(c)) == 3


def test_active_collections_make_the_pool(client):
    initial = _collections(client)["Initial board"]["id"]
    a, b = _new(client, "A"), _new(client, "B")
    assert _collections(client)["A"]["active"] is False
    p1, p2, p3, p4 = _upload(client, 4, f"?collection={a}")
    r = client.put(f"/api/collections/{b}/photos", json={"add": [p3, p4], "remove": []})
    assert r.json()["count"] == 2
    client.put(f"/api/collections/{a}/photos", json={"remove": [p3, p4]})
    _active(client, initial, False)
    assert _ids(client) == []
    _active(client, a, True)
    assert _ids(client) == [p1, p2]
    _active(client, b, True)
    assert _ids(client) == [p1, p2, p3, p4]
    client.put(f"/api/collections/{a}/photos", json={"add": [p3]})
    assert _ids(client) == [p1, p2, p3, p4]
    client.patch(f"/api/photos/{p2}", json={"enabled": False})
    assert _ids(client) == [p1, p3, p4]
    _active(client, a, False)
    _active(client, b, False)
    assert _ids(client) == []
    assert _ids(client, "?all=1") == [p1, p2, p3, p4]
    assert _ids(client, f"?all=1&collection={b}") == [p3, p4]
    assert client.get("/api/status").json()["photo_count"] == 0
    r = client.put(f"/api/collections/{a}/photos", json={"add": [999]})
    assert r.status_code == 400


def test_upload_goes_to_given_or_every_active_collection(client):
    initial = _collections(client)["Initial board"]["id"]
    a, b = _new(client, "A"), _new(client, "B")
    _active(client, a, True)
    (only_b,) = _upload(client, 1, f"?collection={b}")
    assert client.get("/api/photos?all=1").json()[0]["collection_ids"] == [b]
    (plain,) = _upload(client, 1)
    photos = {p["id"]: p for p in client.get("/api/photos?all=1").json()}
    assert photos[only_b]["collection_ids"] == [b]
    assert sorted(photos[plain]["collection_ids"]) == sorted([initial, a])
    r = client.patch(f"/api/photos/{plain}", json={"collection_ids": [b]})
    assert r.json()["collection_ids"] == [b]
    assert client.patch(f"/api/photos/{plain}", json={"collection_ids": [999]}).status_code == 400


def test_delete_keeps_photos_and_refuses_last(client):
    initial = _collections(client)["Initial board"]["id"]
    ids = _upload(client, 2)
    a = _new(client, "A")
    assert client.delete(f"/api/collections/{initial}").status_code == 204
    assert _ids(client, "?all=1") == ids
    r = client.delete(f"/api/collections/{a}")
    assert r.status_code == 409
    assert r.json()["detail"] == "keep at least one collection"


def test_names_trimmed_unique_ignoring_case(client):
    a = _new(client, "  Summer  ")
    assert _collections(client)["Summer"]["id"] == a
    assert client.post("/api/collections", json={"name": "SUMMER"}).status_code == 422
    assert client.post("/api/collections", json={"name": "   "}).status_code == 422
    assert client.post("/api/collections", json={"name": "x" * 61}).status_code == 422
    r = client.patch(f"/api/collections/{a}", json={"name": "initial BOARD"})
    assert r.status_code == 422


def test_patch_active_publishes_photos_changed(client):
    a = _new(client, "A")
    events.last_event = None
    _active(client, a, True)
    assert events.last_event == "photos_changed"


def test_empty_active_collection_renders_empty_screen(client):
    initial = _collections(client)["Initial board"]["id"]
    _upload(client, 1)
    assert 'id="empty"' not in client.get("/").text
    a = _new(client, "A")
    _active(client, a, True)
    _active(client, initial, False)
    assert 'id="empty"' in client.get("/").text


def test_every_collection_write_publishes_photos_changed(client):
    (photo,) = _upload(client, 1)
    writes = [
        lambda: client.post("/api/collections", json={"name": "A"}),
        lambda: client.patch("/api/collections/2", json={"name": "B"}),
        lambda: client.put("/api/collections/2/photos", json={"add": [photo]}),
        lambda: client.delete("/api/collections/2"),
    ]
    for write in writes:
        events.last_event = None
        assert write().is_success
        assert events.last_event == "photos_changed"
