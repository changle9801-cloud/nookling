-- What she wrote after using a tool read like a viewing report, not a note. Kept, and still opens from the feed,
-- but no longer among her notes: a note is written at a desk (lively.md, 13).
UPDATE notes SET kind = 'viewing'
WHERE kind = 'note' AND id IN (
    SELECT CAST(substr(ref, 6) AS INTEGER) FROM activities WHERE action = 'use' AND ref LIKE 'note:%'
);
