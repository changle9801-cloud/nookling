-- 书架 (lively.md, 34) comes as a plugin, like 盆栽 and 相框. A home whose owner has already chosen plugins gets it
-- switched on: it was asked for, and left off it would do nothing anyone could see. It is turned off in 扩展 →
-- 插件 like any other. A home that has chosen none yet is left alone.
UPDATE home
SET value = json_set(value, '$.books', json('true'))
WHERE key = 'plugins' AND json_valid(value) AND json_extract(value, '$.books') IS NULL;
