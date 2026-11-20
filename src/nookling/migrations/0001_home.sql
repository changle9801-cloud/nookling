-- Things about the whole home, one value per key: when it was set up, and later its name, run mode, budget...
CREATE TABLE home (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
) STRICT;

INSERT INTO home (key, value) VALUES ('created_at', strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
