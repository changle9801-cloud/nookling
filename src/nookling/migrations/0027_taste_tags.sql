-- What kind of thing it was and how it felt, so that what she likes can be added up (lively.md, 13).
ALTER TABLE tastes ADD COLUMN tag TEXT NOT NULL DEFAULT '';     -- the kind of thing, as she calls it
ALTER TABLE tastes ADD COLUMN feel TEXT NOT NULL DEFAULT '';    -- 上头, 还行, 没感觉, 腻了
ALTER TABLE tastes ADD COLUMN shared INTEGER NOT NULL DEFAULT 0; -- she told the family about it
