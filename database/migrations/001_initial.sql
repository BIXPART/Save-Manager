-- Versão 1 do esquema local.
-- Listas de regras são guardadas como JSON para evoluírem sem migração.

CREATE TABLE IF NOT EXISTS games (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    icon_path   TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS game_os_rules (
    game_id     TEXT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    os_name     TEXT NOT NULL CHECK (os_name IN ('windows', 'linux')),
    save_roots  TEXT NOT NULL DEFAULT '[]',
    include     TEXT NOT NULL DEFAULT '[]',
    purge       TEXT NOT NULL DEFAULT '[]',
    restore_map TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (game_id, os_name)
);

CREATE TABLE IF NOT EXISTS operations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id     TEXT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL,
    stage       TEXT,
    status      TEXT NOT NULL,
    detail      TEXT,
    error       TEXT,
    started_at  TEXT NOT NULL,
    finished_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_operations_game
    ON operations (game_id, started_at);

CREATE TABLE IF NOT EXISTS version_cache (
    game_id     TEXT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    version     INTEGER NOT NULL,
    filename    TEXT NOT NULL,
    size        INTEGER,
    sha256      TEXT,
    created_at  TEXT NOT NULL,
    app_version TEXT,
    PRIMARY KEY (game_id, version)
);

CREATE TABLE IF NOT EXISTS snapshots (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id      TEXT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    operation_id INTEGER REFERENCES operations(id) ON DELETE SET NULL,
    path         TEXT NOT NULL,
    sha256       TEXT,
    created_at   TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_snapshots_game
    ON snapshots (game_id, created_at);
