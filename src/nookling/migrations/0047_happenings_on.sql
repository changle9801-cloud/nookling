-- 家里会发生的事 (lively.md, 66) comes as a plugin, like 炉火、唱片和灶台. A home whose owner has already chosen
-- plugins gets it switched on: it was asked for, and left off nothing would ever happen in the home by itself.
-- It is turned off in 扩展 → 插件 like any other, and each happening has a switch of its own on the 事件 page.
-- A home that has chosen none yet is left alone.
UPDATE home
SET value = json_set(value, '$.happenings', json('true'))
WHERE key = 'plugins' AND json_valid(value) AND json_extract(value, '$.happenings') IS NULL;
