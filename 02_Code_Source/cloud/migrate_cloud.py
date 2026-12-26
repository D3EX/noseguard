
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "cloud.db"

conn = sqlite3.connect(DB_PATH)

columns = {
    row[1] for row in conn.execute("PRAGMA table_info(mesures)")
}

if "event_id" not in columns:
    conn.execute("ALTER TABLE mesures ADD COLUMN event_id TEXT")
    print("[OK] Colonne event_id ajoutee")

if "session_id" not in columns:
    conn.execute("ALTER TABLE mesures ADD COLUMN session_id TEXT")
    print("[OK] Colonne session_id ajoutee")

conn.execute("""
    CREATE UNIQUE INDEX IF NOT EXISTS idx_cloud_event_id
    ON mesures(event_id)
    WHERE event_id IS NOT NULL
""")

conn.commit()
conn.close()

print("[OK] Migration Cloud terminee")
