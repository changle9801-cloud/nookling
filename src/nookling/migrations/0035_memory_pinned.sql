-- 常驻 is the owner's alone (2026-11-09). Importance 3 also meant "always remembered", so whatever the home wrote as
-- important by itself (what she found out, what she learned, a first reply) came to mind every time, and left little room
-- for what touches on the talk. Importance now only says how much it weighs when it does touch on it.
ALTER TABLE memories ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0;
-- Pinned by the owner: written so, brought as such from the old home, or marked later (which changed its updated time).
UPDATE memories SET pinned = 1
WHERE importance >= 3 AND status != 'merged' AND (source = 'owner' OR source LIKE 'import:%' OR updated > created);
