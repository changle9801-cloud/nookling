-- 家里的变化: each change the owner made to the house, with the house as it was before, so it can be undone.
CREATE TABLE house_history (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    at   REAL NOT NULL,
    what TEXT NOT NULL, -- "挪了沙发", "加了房间「阳光房」"
    doc  TEXT NOT NULL  -- rooms, doors, floors, pieces and kinds before the change
) STRICT;
