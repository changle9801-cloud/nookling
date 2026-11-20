-- The day a connection's month starts again, for a monthly limit paid by billing cycle (a plan's credit comes on the
-- day it renews, not on the 1st). NULL: the 1st.
ALTER TABLE connections ADD COLUMN limit_day INTEGER;
