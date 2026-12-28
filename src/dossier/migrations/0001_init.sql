CREATE TABLE dossier_setups (
  seq  {serial},
  site TEXT NOT NULL UNIQUE,
  body TEXT NOT NULL,
  at   TEXT NOT NULL,
  by   TEXT NOT NULL
);
CREATE TABLE dossier_documents (
  id         TEXT PRIMARY KEY,
  site       TEXT NOT NULL,
  source     TEXT NOT NULL,
  key        TEXT NOT NULL,
  title      TEXT NOT NULL,
  type       TEXT NOT NULL,
  current    TEXT,
  gone       INTEGER NOT NULL DEFAULT 0,
  problem    TEXT,
  first_seen TEXT NOT NULL,
  updated    TEXT NOT NULL,
  UNIQUE (site, source, key)
);
CREATE TABLE dossier_versions (
  id          TEXT PRIMARY KEY,
  document_id TEXT NOT NULL REFERENCES dossier_documents (id) ON DELETE CASCADE,
  number      INTEGER NOT NULL,
  sha256      TEXT NOT NULL,
  reading     TEXT NOT NULL,
  media       TEXT NOT NULL,
  state       TEXT NOT NULL,
  pages       INTEGER NOT NULL DEFAULT 0,
  facts       INTEGER NOT NULL DEFAULT 0,
  problems    TEXT NOT NULL DEFAULT '[]',
  at          TEXT NOT NULL,
  by          TEXT,
  UNIQUE (document_id, number)
);
CREATE TABLE dossier_names (
  id          TEXT PRIMARY KEY,
  document_id TEXT NOT NULL REFERENCES dossier_documents (id) ON DELETE CASCADE,
  site        TEXT NOT NULL,
  text        TEXT NOT NULL,
  state       TEXT NOT NULL,
  entity      TEXT,
  entity_name TEXT,
  entity_kind TEXT,
  could_be    TEXT NOT NULL DEFAULT '[]',
  decision    INTEGER,
  by          TEXT,
  at          TEXT NOT NULL,
  UNIQUE (document_id, text)
);
CREATE INDEX dossier_names_state ON dossier_names (site, state);
CREATE INDEX dossier_names_entity ON dossier_names (entity);
CREATE TABLE dossier_facts (
  id          TEXT PRIMARY KEY,
  version_id  TEXT NOT NULL REFERENCES dossier_versions (id) ON DELETE CASCADE,
  document_id TEXT NOT NULL,
  seq         INTEGER NOT NULL,
  kind        TEXT NOT NULL,
  text        TEXT NOT NULL,
  data        TEXT NOT NULL,
  spot        TEXT NOT NULL,
  confidence  REAL NOT NULL
);
CREATE INDEX dossier_facts_version ON dossier_facts (version_id, seq);
CREATE TABLE dossier_fact_names (
  fact_id TEXT NOT NULL REFERENCES dossier_facts (id) ON DELETE CASCADE,
  name_id TEXT NOT NULL REFERENCES dossier_names (id) ON DELETE CASCADE,
  role    TEXT NOT NULL,
  PRIMARY KEY (fact_id, name_id, role)
);
CREATE INDEX dossier_fact_names_name ON dossier_fact_names (name_id);
CREATE TABLE dossier_connections (
  id          TEXT PRIMARY KEY,
  document_id TEXT NOT NULL REFERENCES dossier_documents (id) ON DELETE CASCADE,
  site        TEXT NOT NULL,
  start_name  TEXT NOT NULL REFERENCES dossier_names (id) ON DELETE CASCADE,
  end_name    TEXT NOT NULL REFERENCES dossier_names (id) ON DELETE CASCADE,
  state       TEXT NOT NULL,
  relation    TEXT,
  by          TEXT,
  at          TEXT NOT NULL,
  UNIQUE (document_id, start_name, end_name)
);
