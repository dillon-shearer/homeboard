CREATE TABLE collections (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE photo_collections (
    photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
    collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    PRIMARY KEY (photo_id, collection_id)
);

CREATE INDEX photo_collections_collection_id ON photo_collections (collection_id);

INSERT INTO collections (name, active, sort_order, created_at)
VALUES ('Initial board', 1, 10, strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'));

INSERT INTO photo_collections (photo_id, collection_id)
SELECT p.id, c.id FROM photos p, collections c;
