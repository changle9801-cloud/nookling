-- 向量记忆 (plug-points.md, 5): what each memory means, as a model put it, so recall can find what is near in
-- meaning. Worked out once per memory and model; again when the memory's words change (digest).
CREATE TABLE memory_vectors (
    memory INTEGER NOT NULL,  -- memories.id
    model  TEXT NOT NULL,     -- the embedding model, and where it ran
    digest TEXT NOT NULL,     -- of the words it was worked out from
    vector BLOB NOT NULL,     -- float32, unit length
    PRIMARY KEY (memory, model)
) STRICT;
