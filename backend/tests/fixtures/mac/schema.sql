-- index idx_crate_tracks_track
CREATE INDEX idx_crate_tracks_track ON crate_tracks(track_id)
-- index idx_rb_cues_track
CREATE INDEX idx_rb_cues_track ON rb_cues(track_id)
-- index idx_rel_a
CREATE INDEX idx_rel_a ON relations(a)
-- index idx_rel_b
CREATE INDEX idx_rel_b ON relations(b)
-- index idx_track_sources_ext
CREATE INDEX idx_track_sources_ext ON track_sources(source, ext_id)
-- index idx_track_tags_tag
CREATE INDEX idx_track_tags_tag ON track_tags(tag_id)
-- index idx_tracks_bpm
CREATE INDEX idx_tracks_bpm ON tracks(bpm)
-- index idx_tracks_path
CREATE INDEX idx_tracks_path ON tracks(path)
-- index idx_user_cues_track
CREATE INDEX idx_user_cues_track ON user_cues(track_id)
-- index sqlite_autoindex_crate_exports_1 (sin SQL)
-- index sqlite_autoindex_crate_order_1 (sin SQL)
-- index sqlite_autoindex_crate_tracks_1 (sin SQL)
-- index sqlite_autoindex_crates_1 (sin SQL)
-- index sqlite_autoindex_export_selection_1 (sin SQL)
-- index sqlite_autoindex_meta_1 (sin SQL)
-- index sqlite_autoindex_mix_settings_1 (sin SQL)
-- index sqlite_autoindex_rb_xml_marks_1 (sin SQL)
-- index sqlite_autoindex_rb_xml_tempo_1 (sin SQL)
-- index sqlite_autoindex_relations_1 (sin SQL)
-- index sqlite_autoindex_session_plays_1 (sin SQL)
-- index sqlite_autoindex_tags_1 (sin SQL)
-- index sqlite_autoindex_tags_2 (sin SQL)
-- index sqlite_autoindex_track_sources_1 (sin SQL)
-- index sqlite_autoindex_track_tags_1 (sin SQL)
-- index sqlite_autoindex_tracks_1 (sin SQL)
-- table crate_exports
CREATE TABLE crate_exports (
    crate_id INTEGER NOT NULL REFERENCES crates(id) ON DELETE CASCADE,
    target TEXT NOT NULL,
    signature TEXT NOT NULL,
    exported_at TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (crate_id, target)
)
-- table crate_order
CREATE TABLE crate_order (
    crate_id INTEGER NOT NULL REFERENCES crates(id) ON DELETE CASCADE,
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    PRIMARY KEY (crate_id, track_id)
)
-- table crate_tracks
CREATE TABLE crate_tracks (
    crate_id INTEGER NOT NULL REFERENCES crates(id) ON DELETE CASCADE,
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    position INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (crate_id, track_id)
)
-- table crates
CREATE TABLE crates (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    parent_id INTEGER REFERENCES crates(id) ON DELETE CASCADE,
    rb_id TEXT UNIQUE,
    position INTEGER DEFAULT 0,
    hidden INTEGER NOT NULL DEFAULT 0,
    query TEXT,
    date TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
, source TEXT, home_position INTEGER)
-- table cue_overrides
CREATE TABLE cue_overrides (
    track_id INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE
)
-- table export_selection
CREATE TABLE export_selection (
    target TEXT NOT NULL,
    crate_id TEXT NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (target, crate_id)
)
-- table meta
CREATE TABLE meta (
    key TEXT PRIMARY KEY,
    value TEXT
)
-- table mix_settings
CREATE TABLE mix_settings (
    a INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    b INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    data TEXT NOT NULL,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (a, b)
)
-- table rb_cues
CREATE TABLE rb_cues (
    id INTEGER PRIMARY KEY,
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    kind INTEGER NOT NULL,                -- djmdCue.Kind: 0 memory cue, 1.. hot cue
    in_ms REAL NOT NULL,
    out_ms REAL,
    comment TEXT
)
-- table rb_xml_marks
CREATE TABLE rb_xml_marks (
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    idx INTEGER NOT NULL,
    name TEXT, type TEXT, start TEXT, end TEXT, num TEXT, red TEXT, green TEXT, blue TEXT,
    PRIMARY KEY (track_id, idx)
)
-- table rb_xml_tempo
CREATE TABLE rb_xml_tempo (
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    idx INTEGER NOT NULL,
    inizio TEXT, bpm TEXT, metro TEXT, battito TEXT,
    PRIMARY KEY (track_id, idx)
)
-- table rb_xml_tracks
CREATE TABLE rb_xml_tracks (
    track_id INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE
)
-- table relations
CREATE TABLE relations (
    id INTEGER PRIMARY KEY,
    a INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    b INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'user',             -- user | history | feedback
    weight REAL NOT NULL DEFAULT 1,
    count INTEGER NOT NULL DEFAULT 1,
    note TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(a, b, kind, source)
)
-- table session_plays
CREATE TABLE session_plays (
    crate_id INTEGER NOT NULL REFERENCES crates(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    PRIMARY KEY (crate_id, position)
)
-- table tags
CREATE TABLE tags (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    color TEXT,
    source TEXT NOT NULL DEFAULT 'user',             -- user | rekordbox
    rb_id TEXT UNIQUE,
    position INTEGER DEFAULT 0, hotkey TEXT,
    UNIQUE(name, category)
)
-- table track_quality
CREATE TABLE track_quality (
    track_id INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
    path TEXT, size INTEGER, mtime REAL,
    info TEXT NOT NULL,              -- JSON de quality.inspect
    measure TEXT,                    -- JSON de quality.measure (NULL = todavía no se escuchó)
    ver INTEGER,                     -- quality.QUALITY_VERSION de la medición
    score REAL, full INTEGER NOT NULL DEFAULT 0,
    updated TEXT DEFAULT CURRENT_TIMESTAMP
)
-- table track_sources
CREATE TABLE track_sources (
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    source TEXT NOT NULL,
    ext_id TEXT, path_raw TEXT,
    bpm REAL, key_raw TEXT, key_camelot TEXT,
    rating REAL, color TEXT, play_count INTEGER,
    date_added TEXT, last_played TEXT, comment TEXT,
    cues_json TEXT, grid_json TEXT, synced_at TEXT,
    PRIMARY KEY (track_id, source)
)
-- table track_tags
CREATE TABLE track_tags (
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    source TEXT NOT NULL DEFAULT 'user',             -- user | auto | rekordbox
    PRIMARY KEY (track_id, tag_id)
)
-- table tracks
CREATE TABLE tracks (
    id INTEGER PRIMARY KEY,
    rb_id TEXT UNIQUE,
    path TEXT,
    title TEXT, artist TEXT, album TEXT, label TEXT, genre TEXT, remixer TEXT,
    bpm REAL, key TEXT, key_raw TEXT, duration REAL,
    rb_rating INTEGER, rb_color TEXT, rb_comment TEXT,
    year INTEGER, bitrate INTEGER, filetype TEXT,
    artwork TEXT, anlz_dir TEXT,
    date_added TEXT, play_count INTEGER DEFAULT 0, last_played TEXT,
    source TEXT NOT NULL DEFAULT 'rekordbox',      -- rekordbox | traktor | serato… | local (= no está en ningún programa)
    -- análisis (rekordbox ANLZ o audio propio)
    energy_raw REAL, energy_auto INTEGER,
    intro_bars INTEGER, outro_bars INTEGER, breaks INTEGER,
    analyzed TEXT,                                   -- anlz | audio
    -- campos del usuario
    rating INTEGER, energy INTEGER, notes TEXT,
    hidden INTEGER NOT NULL DEFAULT 0,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
, reviewed TEXT, key_source TEXT, meta_user INTEGER, rb_offset_ms REAL, rb_offset_ver INTEGER, analysis_ver INTEGER, key_ver INTEGER, energy_fine REAL)
-- table universes
CREATE TABLE universes (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    crate_ids TEXT NOT NULL DEFAULT '[]',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
)
-- table user_cues
CREATE TABLE user_cues (
    id INTEGER PRIMARY KEY,
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,                   -- memory | hot | loop
    slot INTEGER,                         -- 0..7 = pad A..H
    start_ms REAL NOT NULL,
    end_ms REAL,
    name TEXT,
    color TEXT                            -- "r,g,b" (si no, el de rekordbox por defecto)
)
-- table user_grids
CREATE TABLE user_grids (
    track_id INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
    inizio REAL NOT NULL,
    bpm REAL NOT NULL,
    battito INTEGER NOT NULL DEFAULT 1
)
