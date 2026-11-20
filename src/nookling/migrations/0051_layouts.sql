-- Whole layouts the owner keeps (lively.md, 108): the house as it stood, under a name, to put back later or send
-- to someone. ``doc`` is the house's shape (layouts.py): rooms, doors, floors, furniture, and the owner's own kinds
-- of furniture standing in it. Where anyone is is not in it.
CREATE TABLE layouts (
    id       TEXT PRIMARY KEY,
    name     TEXT NOT NULL,
    doc      TEXT NOT NULL,
    created  REAL NOT NULL,
    rooms    INTEGER NOT NULL DEFAULT 0,
    pieces   INTEGER NOT NULL DEFAULT 0
);
