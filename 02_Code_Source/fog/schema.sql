
CREATE TABLE IF NOT EXISTS mesures(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts INTEGER,
    node TEXT,
    seq INTEGER,
    payload TEXT,
    cls_edge INTEGER,
    cls_fog INTEGER,
    proba_fog REAL,
    sent_cloud INTEGER DEFAULT 0,
    event_id TEXT,
    session_id TEXT
);

CREATE INDEX IF NOT EXISTS idx_mesures_sent
ON mesures(sent_cloud);



CREATE TABLE IF NOT EXISTS alertes(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts INTEGER,
    node TEXT,
    payload TEXT
);

CREATE TABLE IF NOT EXISTS statuts(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts INTEGER,
    node TEXT,
    payload TEXT
);
