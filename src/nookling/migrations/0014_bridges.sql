-- Bridges (n4-takeover.md, 4): the family chat also lives in another app, the Telegram group.
ALTER TABLE messages ADD COLUMN via TEXT NOT NULL DEFAULT '';   -- where the owner said it: '' at home, or a bridge
ALTER TABLE messages ADD COLUMN image TEXT NOT NULL DEFAULT ''; -- a picture with it: a file name under images/

-- Which message over there is which message here: to quote it, and to know what a reaction was on.
-- A message sent in several parts has a row for each part.
CREATE TABLE bridged (
    bridge     TEXT NOT NULL,    -- telegram
    message    INTEGER NOT NULL, -- messages.id
    outside    TEXT NOT NULL,    -- the chat over there
    outside_id INTEGER NOT NULL, -- the message's id over there
    PRIMARY KEY (bridge, outside, outside_id)
) STRICT;
CREATE INDEX bridged_message ON bridged (bridge, message);
