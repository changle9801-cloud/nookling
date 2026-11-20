-- Using a tool on the house's furniture in her own time (living-things.md, 4): which tool, so each can be
-- capped per member per day.
ALTER TABLE activities ADD COLUMN tool TEXT NOT NULL DEFAULT '';
