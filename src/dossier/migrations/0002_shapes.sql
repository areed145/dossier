CREATE TABLE dossier_shapes (
  name_id TEXT PRIMARY KEY REFERENCES dossier_names (id) ON DELETE CASCADE,
  sent    TEXT NOT NULL
);
