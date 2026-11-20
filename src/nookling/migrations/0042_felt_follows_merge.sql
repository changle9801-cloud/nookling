-- 0040 put the old home's diary feelings back on the memory of having written the diary, but five of the seven
-- had since been said again by a tidier line (merged): the feeling sat on the one set aside, where nobody sees it
-- (lively.md, 28, 补). It goes to what says it now, as memory.merge does from here on: the same member, and only
-- where that one says nothing of its own.
UPDATE memories
SET felt = (
    SELECT o.felt FROM memories o
    WHERE o.replaced_by = memories.id AND o.felt != '' AND o.member = memories.member
    ORDER BY o.id LIMIT 1
)
WHERE felt = ''
  AND EXISTS (
    SELECT 1 FROM memories o
    WHERE o.replaced_by = memories.id AND o.felt != '' AND o.member = memories.member
  );

-- With a feeling of her own a memory stays clear a month, not a week (memory.fade): those that faded in the
-- hours between are clear again, and fade by the rule when their month is up.
UPDATE memories SET faded = NULL WHERE faded IS NOT NULL AND felt != '';
