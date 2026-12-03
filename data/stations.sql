CREATE TABLE IF NOT EXISTS stations (
  id            TEXT PRIMARY KEY,
  node_id       TEXT NOT NULL,
  name          TEXT,
  connector     TEXT NOT NULL,
  power_kw      REAL NOT NULL,
  status        TEXT NOT NULL,
  est_wait_min  REAL DEFAULT 0
);

INSERT OR REPLACE INTO stations (id, node_id, name, connector, power_kw, status, est_wait_min) VALUES
  ('REC-01', 'recreo', 'Estación simulada El Recreo', 'CCS2', 60.0, 'available', 2.0),
  ('CEN-01', 'centro', 'Estación simulada Centro Histórico', 'CCS2', 100.0, 'available', 1.0),
  ('MAR-01', 'mariscal', 'Estación simulada La Mariscal', 'CHAdeMO', 50.0, 'available', 0.0),
  ('CAR-01', 'carolina', 'Estación simulada La Carolina', 'CCS2', 75.0, 'available', 3.0);
