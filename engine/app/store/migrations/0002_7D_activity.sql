-- 7D: daily activity counters (watch time, lookups) and word state history (new known/learning words).
CREATE TABLE activity_day (
  day TEXT NOT NULL,
  kind TEXT NOT NULL,
  amount INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, kind)
);

CREATE TABLE word_event (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lexeme_id INTEGER NOT NULL,
  state TEXT NOT NULL,
  at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX idx_word_event_at ON word_event(at);

CREATE TRIGGER trg_user_word_ins AFTER INSERT ON user_word WHEN NEW.state <> 'unknown'
BEGIN INSERT INTO word_event(lexeme_id, state) VALUES (NEW.lexeme_id, NEW.state); END;

CREATE TRIGGER trg_user_word_upd AFTER UPDATE OF state ON user_word WHEN NEW.state <> OLD.state
BEGIN INSERT INTO word_event(lexeme_id, state) VALUES (NEW.lexeme_id, NEW.state); END;
