# common/db.py – Verbindungshelfer zur Postgres/PostGIS-Datenbank.
import psycopg

import config


def connect(autocommit: bool = False):
    """Öffnet eine Verbindung zur Projektdatenbank (Parameter aus config/.env)."""
    return psycopg.connect(
        host=config.DB_HOST,
        port=config.DB_PORT,
        dbname=config.DB_NAME,
        user=config.DB_USER,
        password=config.DB_PASSWORD,
        autocommit=autocommit,
    )


def apply_schema(conn, schema_path: str = "db/schema.sql") -> None:
    """Spielt das Schema ein (setzt die Datenhaltung sauber zurück)."""
    with open(schema_path, "r", encoding="utf-8") as fh:
        sql = fh.read()
    with conn.cursor() as cur:
        cur.execute(sql)
    conn.commit()
