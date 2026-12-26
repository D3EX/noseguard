
-- Table des mesures
CREATE TABLE IF NOT EXISTS mesures(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recu INTEGER,
    ts INTEGER,
    node TEXT,
    seq INTEGER,
    cls_edge INTEGER,
    cls_fog INTEGER,
    payload TEXT
);

-- Registre des modeles
CREATE TABLE IF NOT EXISTS modeles(
    version INTEGER PRIMARY KEY,
    created TEXT,
    f1 REAL,
    path TEXT
);

-- Journal de derive
CREATE TABLE IF NOT EXISTS derive(
    ts INTEGER,
    node TEXT,
    sensor TEXT,
    baseline_shift REAL
);
