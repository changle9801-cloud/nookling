-- How it felt, in her own word, kept with what she remembers (lively.md, 27). Only ever what she said herself, where
-- she was already speaking for herself; blank when she said nothing.
ALTER TABLE memories ADD COLUMN felt TEXT NOT NULL DEFAULT '';

-- The old home's diary entries had feelings (好奇, 好笑, 无语…), which the move flattened into a bracket at the end of
-- the note: 「……（好笑、无语、好奇）」. Those are hers, so they go back onto the memory of having written that
-- diary. rtrim(text, text-without-brackets) leaves the text up to its last 「（」.
UPDATE memories
SET felt = (
    SELECT rtrim(substr(n.text, length(rtrim(n.text, replace(n.text, '（', ''))) + 1), '）')
    FROM notes n
    WHERE n.member = memories.member
      AND n.kind = 'note'
      AND n.text LIKE '%（%）'
      AND memories.text LIKE '写了一篇日记《' || n.title || '》%'
    LIMIT 1
)
WHERE source LIKE 'import%'
  AND text LIKE '写了一篇日记《%'
  AND EXISTS (
    SELECT 1 FROM notes n
    WHERE n.member = memories.member
      AND n.kind = 'note'
      AND n.text LIKE '%（%）'
      AND memories.text LIKE '写了一篇日记《' || n.title || '》%'
      AND length(rtrim(substr(n.text, length(rtrim(n.text, replace(n.text, '（', ''))) + 1), '）')) BETWEEN 1 AND 12
  );
