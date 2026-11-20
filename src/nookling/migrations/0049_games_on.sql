-- 游戏桌 (lively.md, 96) comes as a plugin. A home whose owner has already chosen plugins gets it switched on: it
-- was asked for. It is turned off in 扩展 → 插件 like any other. A home that has chosen none yet is left alone.
UPDATE home
SET value = json_set(value, '$.games', json('true'))
WHERE key = 'plugins' AND json_valid(value) AND json_extract(value, '$.games') IS NULL;
