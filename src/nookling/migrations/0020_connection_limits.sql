-- Each connection's own limits, for how it is paid for: money per month (in its currency) and calls per day,
-- counting everything that goes through it, the owner's chats too. NULL: no limit.
ALTER TABLE connections ADD COLUMN limit_month REAL;
ALTER TABLE connections ADD COLUMN limit_calls INTEGER;
