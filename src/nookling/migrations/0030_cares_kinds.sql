-- Besides what she wants to know: something she wants to show people outside, and, once she has, whether anyone
-- answered (lively.md, 13).
ALTER TABLE cares ADD COLUMN kind TEXT NOT NULL DEFAULT 'wonder' CHECK (kind IN ('wonder', 'out', 'back'));
