ALTER TABLE dossier_facts ADD COLUMN copies TEXT NOT NULL DEFAULT '{}';
ALTER TABLE dossier_shapes RENAME TO dossier_told;
