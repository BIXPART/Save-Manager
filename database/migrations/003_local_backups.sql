-- Versão 3 do esquema local.
-- Guarda o nome da pasta local de backups de cada jogo, relativo à pasta
-- "backups" do programa. O UUID do jogo continua sendo a identidade estável.

ALTER TABLE games ADD COLUMN local_backup_dir TEXT;
