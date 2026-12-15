-- Training: each word's rank in dict.db's frequency list (filled lazily by app.learning.training.rank_lexemes).
CREATE TABLE lexeme_freq (
  lexeme_id INTEGER PRIMARY KEY REFERENCES lexeme(id) ON DELETE CASCADE,
  rank INTEGER
);

-- Which dict.db the ranks of a language came from (a rebuilt dict.db re-ranks).
CREATE TABLE freq_source (
  lang TEXT PRIMARY KEY,
  stamp TEXT NOT NULL
);
