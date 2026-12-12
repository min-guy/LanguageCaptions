-- app.db initial schema (PRODUCTION_PLAN A10)
CREATE TABLE media (
  id TEXT PRIMARY KEY,
  source TEXT NOT NULL,
  site TEXT,
  source_ref TEXT,
  title TEXT,
  episode TEXT,
  lang TEXT,
  duration_ms INTEGER,
  sub_offset_ms INTEGER NOT NULL DEFAULT 0,
  local_path TEXT,
  fingerprint TEXT,
  added_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  last_position_ms INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX idx_media_source_ref ON media(source, source_ref);
CREATE INDEX idx_media_fingerprint ON media(fingerprint);

CREATE TABLE media_alias (
  media_id TEXT NOT NULL REFERENCES media(id) ON DELETE CASCADE,
  url_pattern TEXT,
  title_norm TEXT
);
CREATE INDEX idx_media_alias_media ON media_alias(media_id);
CREATE INDEX idx_media_alias_url ON media_alias(url_pattern);
CREATE INDEX idx_media_alias_title ON media_alias(title_norm);

CREATE TABLE subtitle_track (
  id TEXT PRIMARY KEY,
  media_id TEXT NOT NULL REFERENCES media(id) ON DELETE CASCADE,
  lang TEXT NOT NULL,
  kind TEXT NOT NULL,
  origin TEXT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX idx_subtitle_track_media ON subtitle_track(media_id);

CREATE TABLE subtitle_line (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  track_id TEXT NOT NULL REFERENCES subtitle_track(id) ON DELETE CASCADE,
  idx INTEGER NOT NULL,
  start_ms INTEGER NOT NULL,
  end_ms INTEGER NOT NULL,
  text TEXT NOT NULL,
  tokens_json TEXT,
  translation TEXT,
  UNIQUE(track_id, idx)
);
CREATE INDEX idx_subtitle_line_time ON subtitle_line(track_id, start_ms);

CREATE TABLE lexeme (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lang TEXT NOT NULL,
  lemma TEXT NOT NULL,
  reading TEXT NOT NULL DEFAULT '',
  pos TEXT NOT NULL DEFAULT '',
  UNIQUE(lang, lemma, reading, pos)
);

CREATE TABLE user_word (
  lexeme_id INTEGER PRIMARY KEY REFERENCES lexeme(id) ON DELETE CASCADE,
  state TEXT NOT NULL DEFAULT 'unknown' CHECK (state IN ('unknown','learning','known','ignored')),
  seen_count INTEGER NOT NULL DEFAULT 0,
  lookup_count INTEGER NOT NULL DEFAULT 0,
  first_seen_at TEXT,
  updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX idx_user_word_state ON user_word(state);

CREATE TABLE token_override (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lang TEXT NOT NULL,
  text TEXT NOT NULL,
  split_json TEXT NOT NULL
);
CREATE INDEX idx_token_override_text ON token_override(lang, text);

CREATE TABLE card (
  id TEXT PRIMARY KEY,
  lexeme_id INTEGER REFERENCES lexeme(id) ON DELETE SET NULL,
  template TEXT NOT NULL CHECK (template IN ('sentence','listening','word','cloze')),
  sentence TEXT NOT NULL,
  translation TEXT,
  notes TEXT,
  audio_path TEXT,
  image_path TEXT,
  media_id TEXT REFERENCES media(id) ON DELETE SET NULL,
  start_ms INTEGER,
  end_ms INTEGER,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX idx_card_lexeme ON card(lexeme_id);
CREATE INDEX idx_card_media ON card(media_id);

CREATE TABLE review_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  card_id TEXT NOT NULL REFERENCES card(id) ON DELETE CASCADE,
  reviewed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  rating INTEGER NOT NULL,
  fsrs_state_json TEXT
);
CREATE INDEX idx_review_log_card ON review_log(card_id, reviewed_at);

CREATE TABLE job (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  media_id TEXT REFERENCES media(id) ON DELETE SET NULL,
  status TEXT NOT NULL DEFAULT 'queued',
  progress REAL NOT NULL DEFAULT 0,
  payload_json TEXT,
  error TEXT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX idx_job_status ON job(status, created_at);

CREATE TABLE ai_cache (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE settings (
  key TEXT PRIMARY KEY,
  value_json TEXT NOT NULL
);

CREATE TABLE device_profile (
  machine_id TEXT PRIMARY KEY,
  hardware_json TEXT,
  selected_models_json TEXT,
  updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
