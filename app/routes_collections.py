import sqlite3

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from app import db, events
from app.routes_photos import Conn

router = APIRouter(prefix="/api/collections")


class CollectionCreate(BaseModel):
    name: str


class CollectionPatch(BaseModel):
    name: str | None = None
    active: bool | None = None


class CollectionPhotos(BaseModel):
    add: list[int] = []
    remove: list[int] = []


def collection_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "active": bool(row["active"]),
        "count": row["count"],
    }


@router.get("")
def list_collections(conn: Conn):
    return [collection_dict(r) for r in db.list_collections(conn)]


@router.post("", status_code=201)
def create_collection(body: CollectionCreate, conn: Conn):
    try:
        row = db.create_collection(conn, body.name)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    events.publish("photos_changed")
    return collection_dict(row)


@router.patch("/{id}")
def patch_collection(id: int, body: CollectionPatch, conn: Conn):
    fields = {}
    if body.name is not None:
        fields["name"] = body.name
    if body.active is not None:
        fields["active"] = body.active
    try:
        row = db.update_collection(conn, id, **fields)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    if row is None:
        raise HTTPException(404, "collection not found")
    events.publish("photos_changed")
    return collection_dict(row)


@router.delete("/{id}", status_code=204)
def delete_collection(id: int, conn: Conn):
    try:
        row = db.delete_collection(conn, id)
    except db.LastCollectionError as e:
        raise HTTPException(409, str(e)) from e
    if row is None:
        raise HTTPException(404, "collection not found")
    events.publish("photos_changed")
    return Response(status_code=204)


@router.put("/{id}/photos")
def put_collection_photos(id: int, body: CollectionPhotos, conn: Conn):
    if db.get_collection(conn, id) is None:
        raise HTTPException(404, "collection not found")
    unknown = db.unknown_photo_ids(conn, body.add + body.remove)
    if unknown:
        raise HTTPException(400, f"unknown ids: {unknown}")
    row = db.change_collection_photos(conn, id, body.add, body.remove)
    events.publish("photos_changed")
    return collection_dict(row)
