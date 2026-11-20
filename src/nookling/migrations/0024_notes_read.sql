-- A note says where it was written, and when the owner first opened it: everyone gets to know (lively.md, 13).
ALTER TABLE notes ADD COLUMN piece TEXT NOT NULL DEFAULT '';
ALTER TABLE notes ADD COLUMN owner_read REAL;
