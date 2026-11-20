-- A member's sleep time, if she has one: "23:00-07:00" in the owner's time of day; empty: she doesn't sleep.
ALTER TABLE members ADD COLUMN sleep TEXT NOT NULL DEFAULT '';
