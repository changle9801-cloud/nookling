-- What she thought she might do today, when she got up (lively.md, 3). One a day for each member.
CREATE TABLE plans (
    member TEXT NOT NULL,
    day TEXT NOT NULL,  -- the home's date, YYYY-MM-DD
    at INTEGER NOT NULL,
    text TEXT NOT NULL,
    PRIMARY KEY (member, day)
);
