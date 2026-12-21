-- db/schema.sql – Datenbankschema OpenTour (PostgreSQL + PostGIS).
-- Nach WP0 EINGEFROREN. Änderungen nur durch WP8 mit Begründung im Report.
-- Enthält DROPs → erneutes Ausführen setzt die Datenhaltung sauber zurück
-- (jeder Lauf überschreibt das Ergebnis, so die Vorgabe).

CREATE EXTENSION IF NOT EXISTS postgis;

DROP TABLE IF EXISTS tour_stops CASCADE;
DROP TABLE IF EXISTS tours CASCADE;
DROP TABLE IF EXISTS travel_matrix CASCADE;
DROP TABLE IF EXISTS sync_points CASCADE;
DROP TABLE IF EXISTS vehicles CASCADE;
DROP TABLE IF EXISTS customers CASCADE;

-- Kunden. Node-Key im Solver/der Matrix: 'c:<id>'.
CREATE TABLE customers (
    id                 SERIAL PRIMARY KEY,
    kundennr           TEXT UNIQUE NOT NULL,
    name               TEXT NOT NULL,
    strasse            TEXT,
    plz                TEXT,
    ort                TEXT,
    lat                DOUBLE PRECISION,
    lon                DOUBLE PRECISION,
    geom               geometry(Point, 4326),
    bedarf             INTEGER NOT NULL DEFAULT 1 CHECK (bedarf >= 1),
                                          -- = Belieferungen pro Tag (1…MAX_RUNDEN), KEINE Menge.
                                          -- Kein oberer CHECK: MAX_RUNDEN ist konfigurierbar.
    prio               INTEGER NOT NULL DEFAULT 2 CHECK (prio BETWEEN 1 AND 3),
                                          -- Reihenfolge innerhalb der Tour: 1 zuerst, 3 zuletzt.
    split_erforderlich BOOLEAN NOT NULL DEFAULT FALSE,
    split_teil1        INTEGER,           -- Rest aus dem Mengen-Modell: ohne Ladekapazität gibt es
    split_teil2        INTEGER,           -- keine Teilmengen mehr. Spalten bleiben leer stehen.
    zeitfenster_von    INTEGER,           -- Sek. ab Mitternacht: frühestens anliefern
    zeitfenster_bis    INTEGER,           --                      spätestens anliefern
    spielraum_min      INTEGER NOT NULL DEFAULT 0,  -- Wie viel SPÄTER als zugesagt darf dieser Kunde
                                          -- beliefert werden? Die EINZIGE Angabe, die eine Zusage
                                          -- LOCKERT (alles andere hier kann sie nur verschärfen).
                                          -- Eine AUSGEHANDELTE Zusage: mit dem Kunden gesprochen.
    fix_ankunft        INTEGER,           -- Sek. ab Mitternacht: EXAKTE Ankunft (engeres Constraint
                                          -- als das Fenster; schließen sich aus, siehe model._zeitfelder)
    geocode_ok         BOOLEAN NOT NULL DEFAULT TRUE,  -- FALSE = nicht geocodierbar (übersprungen)
    in_coverage        BOOLEAN NOT NULL DEFAULT TRUE   -- FALSE = außerhalb der OSRM-Kartenabdeckung
                                                       -- (Distanz-Agent WP8: OSRM-Snap > OFFMAP_SNAP_MAX_M);
                                                       -- wird mit Warnung von der Optimierung ausgeschlossen.
);

-- Fahrzeuge. OHNE Ladekapazität: Die Ladung begrenzt laut Betrieb nichts – die Runden entstehen
-- durch feste Abfahrtszeiten, nicht durch volle Fahrzeuge.
-- Der Zeitanker hängt am FAHRZEUG, nicht an der Tour: welche Tour ein Fahrzeug fährt,
-- entscheidet erst der Solver. Genau EIN Anker je Fahrzeug (siehe common/vrp.py).
CREATE TABLE vehicles (
    id            SERIAL PRIMARY KEY,
    name          TEXT NOT NULL,
    anker_typ     TEXT,                            -- NULL/'' = globaler TOUR_START
                                                   -- 'abfahrt'   = Depot-Abfahrt steht fest
                                                   -- 'rueckkehr' = Depot-Rückkehr steht fest
    anker_zeit_sek INTEGER,                        -- Sek. ab Mitternacht (Pflicht, wenn anker_typ)
    gesperrt      BOOLEAN NOT NULL DEFAULT FALSE   -- TRUE = Tour nicht neu optimieren
);

-- Sync-/Übergabepunkte. Node-Key: 's:<id>'.
CREATE TABLE sync_points (
    id            SERIAL PRIMARY KEY,
    name          TEXT NOT NULL,
    lat           DOUBLE PRECISION,
    lon           DOUBLE PRECISION,
    geom          geometry(Point, 4326),
    ziel_kunde_id INTEGER REFERENCES customers(id),   -- Kunde, dessen Ware übergeben wird
    menge         INTEGER NOT NULL                     -- Transfermenge q
);

-- Vollständige Fahrzeit-/Distanzmatrix (persistiert für Nachvollziehbarkeit).
-- Keys: 'depot' | 'c:<id>' | 's:<id>'.
CREATE TABLE travel_matrix (
    von_key      TEXT NOT NULL,
    nach_key     TEXT NOT NULL,
    fahrzeit_sek INTEGER NOT NULL,
    distanz_m    INTEGER NOT NULL,
    PRIMARY KEY (von_key, nach_key)
);

-- Ergebnis: eine Tour je eingesetztem Fahrzeug.
CREATE TABLE tours (
    id           SERIAL PRIMARY KEY,
    vehicle_id   INTEGER NOT NULL REFERENCES vehicles(id),
    farbe        TEXT,              -- Kartenfarbe
    fahrzeit_sek INTEGER,
    distanz_m    INTEGER,
    n_stopps     INTEGER
);

-- Ergebnis: Stopps je Tour in Reihenfolge (seq ab 0 = Depot-Start).
CREATE TABLE tour_stops (
    id          SERIAL PRIMARY KEY,
    tour_id     INTEGER NOT NULL REFERENCES tours(id) ON DELETE CASCADE,
    seq         INTEGER NOT NULL,
    stop_typ    TEXT NOT NULL,      -- 'depot' | 'kunde' | 'sync_abgabe' | 'sync_annahme'
    ref_key     TEXT,               -- 'depot' | 'c:<id>' | 's:<id>'
    name        TEXT,
    adresse     TEXT,
    lat         DOUBLE PRECISION,
    lon         DOUBLE PRECISION,
    ankunft_sek INTEGER NOT NULL,   -- Sek. ab Mitternacht (nur Solver-Werte!)
    abfahrt_sek INTEGER NOT NULL,
    UNIQUE (tour_id, seq)
);

CREATE INDEX idx_customers_geom ON customers USING GIST (geom);
CREATE INDEX idx_sync_geom ON sync_points USING GIST (geom);
