-- 画笔 (lively.md, 129): a painting she laid down stroke by stroke herself, its strokes beside the picture.
ALTER TABLE drawings ADD COLUMN hand INTEGER NOT NULL DEFAULT 0;
