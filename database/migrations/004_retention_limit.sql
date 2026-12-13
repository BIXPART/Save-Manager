-- Versão 4 do esquema local.
-- Número de backups (Drive e cópia local) mantidos por jogo, entre 5 e 20.

ALTER TABLE games ADD COLUMN retention_limit INTEGER NOT NULL DEFAULT 10
    CHECK (retention_limit BETWEEN 5 AND 20);
