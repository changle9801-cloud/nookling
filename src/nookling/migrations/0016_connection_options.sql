-- A connection kind's own settings (plug-points.md, 3): for another command-line agent, its arguments and how
-- the prompt goes in and the answer comes out. JSON; '{}' for the kinds that have none.
ALTER TABLE connections ADD COLUMN options TEXT NOT NULL DEFAULT '{}';
