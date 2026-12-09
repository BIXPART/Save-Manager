-- Versão 2 do esquema local.
-- Guarda os identificadores das pastas do jogo no Google Drive para evitar
-- consultas repetidas e preservar o vínculo mesmo se o nome for alterado.

ALTER TABLE games ADD COLUMN drive_folder_id TEXT;
ALTER TABLE games ADD COLUMN drive_recovery_folder_id TEXT;
