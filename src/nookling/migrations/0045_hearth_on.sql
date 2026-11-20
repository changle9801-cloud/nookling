-- 炉火、唱片和灶台 (lively.md, 39) comes as a plugin, like 盆栽 and 书架. A home whose owner has already chosen plugins
-- gets it switched on: it was asked for, and left off the fireplace, the record player and the stove would stay
-- scenery. It is turned off in 扩展 → 插件 like any other. A home that has chosen none yet is left alone.
UPDATE home
SET value = json_set(value, '$.hearth', json('true'))
WHERE key = 'plugins' AND json_valid(value) AND json_extract(value, '$.hearth') IS NULL;
