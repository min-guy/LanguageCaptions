"""dict.db schema. Single source of truth; the engine only reads it (engine/app/dictionary)."""

SCHEMA_VERSION = 1

# src values: jmdict, kanjidic2, cedict, handedict (-> chain step "dict");
#             wikt:<edition> (-> chain step "wiktionary").
DDL = """
CREATE TABLE dict_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE dict_entry(
  id INTEGER PRIMARY KEY,
  lang TEXT NOT NULL,            -- target language of the headword
  headword TEXT NOT NULL,
  reading TEXT,                  -- display reading (kana / pinyin with tone marks)
  reading_norm TEXT,             -- see dictpipe.norm.reading_norm (mirrored in the engine)
  pos TEXT,
  common INTEGER NOT NULL DEFAULT 0,
  freq_rank INTEGER,
  src TEXT NOT NULL
);

CREATE TABLE dict_sense(
  id INTEGER PRIMARY KEY,
  entry_id INTEGER NOT NULL REFERENCES dict_entry(id),
  help_lang TEXT NOT NULL,
  ord INTEGER NOT NULL,
  gloss TEXT NOT NULL,
  src TEXT NOT NULL
);

-- lookup keys. kind 0 = headword, 1 = alternate written form, 2 = reading (reading_norm)
CREATE TABLE dict_key(
  lang TEXT NOT NULL,
  key TEXT NOT NULL,
  entry_id INTEGER NOT NULL,
  kind INTEGER NOT NULL,
  PRIMARY KEY(lang, key, entry_id, kind)
) WITHOUT ROWID;

-- Japanese pitch accent (Kanjium): downstep mora positions, e.g. "0" (heiban) or "1,0" (either)
CREATE TABLE IF NOT EXISTS dict_pitch(
  headword TEXT NOT NULL, reading TEXT NOT NULL, accents TEXT NOT NULL,
  PRIMARY KEY(headword, reading)
) WITHOUT ROWID;

CREATE TABLE dict_freq(
  lang TEXT NOT NULL, word TEXT NOT NULL, rank INTEGER NOT NULL, count INTEGER NOT NULL,
  PRIMARY KEY(lang, word)
) WITHOUT ROWID;
"""

INDEXES = """
CREATE INDEX dict_sense_entry ON dict_sense(entry_id, help_lang, ord);
CREATE INDEX dict_key_entry ON dict_key(entry_id);
CREATE INDEX dict_entry_head ON dict_entry(lang, headword);
"""

FTS = """
CREATE VIRTUAL TABLE dict_fts USING fts5(
  headword, reading, glosses,
  entry_id UNINDEXED, lang UNINDEXED, help_langs UNINDEXED,
  tokenize='unicode61 remove_diacritics 2'
);
"""
