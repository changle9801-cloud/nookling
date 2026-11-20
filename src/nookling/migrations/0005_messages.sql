-- What was said at home, in order. `chat` is 'home' for the family chat; private chats come later.
CREATE TABLE messages (
    id       INTEGER PRIMARY KEY,
    chat     TEXT NOT NULL DEFAULT 'home',
    at       REAL NOT NULL,              -- Unix seconds
    speaker  TEXT NOT NULL,              -- 'owner', or a member's id
    name     TEXT NOT NULL,              -- what the speaker was called at the time
    text     TEXT NOT NULL,
    mentions TEXT NOT NULL DEFAULT '[]'  -- JSON list of the member ids it addressed
) STRICT;

CREATE INDEX messages_chat ON messages (chat, id);
