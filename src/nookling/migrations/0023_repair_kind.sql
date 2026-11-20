-- Besides what doesn't work, what she asks the owner to do on the tablet: install this, log in here (phone.md).
ALTER TABLE repairs ADD COLUMN kind TEXT NOT NULL DEFAULT 'repair' CHECK (kind IN ('repair', 'ask'));
