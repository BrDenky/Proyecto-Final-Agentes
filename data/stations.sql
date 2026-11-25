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
  ('LAT-01', 'latacunga', 'Electrolinera Latacunga Norte', 'CCS2', 50.0, 'available', 0.0),
  ('AMB-01', 'ambato', 'Punto Carga Ambato Centro', 'CHAdeMO', 50.0, 'available', 0.0),
  ('RIO-01', 'riobamba', 'Supercargador Riobamba Sur', 'CCS2', 60.0, 'available', 5.0),
  ('ALA-01', 'alausi', 'Estación Alausí Panamericana', 'CCS2', 25.0, 'available', 0.0);
