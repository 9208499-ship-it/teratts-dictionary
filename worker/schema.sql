-- Народный словарь TeraTTS: голоса пользователей (одна строка — одно слово одного устройства).
CREATE TABLE IF NOT EXISTS votes (
  word     TEXT NOT NULL,          -- слово строчными, без ударения
  stressed TEXT NOT NULL,          -- то же слово с «+» перед ударной гласной
  device   TEXT NOT NULL,          -- хэш случайного номера установки (не сам номер)
  net      TEXT NOT NULL,          -- хэш подсети (IPv4 /24, IPv6 /48), не сам адрес
  at       INTEGER NOT NULL,       -- когда (unix, с)
  PRIMARY KEY (word, device)
);
CREATE INDEX IF NOT EXISTS ix_votes_word ON votes (word, stressed);
-- Сколько слов устройство и подсеть прислали за сутки (защита от засорения).
CREATE TABLE IF NOT EXISTS daily (
  who  TEXT NOT NULL,
  day  TEXT NOT NULL,
  n    INTEGER NOT NULL,
  PRIMARY KEY (who, day)
);
