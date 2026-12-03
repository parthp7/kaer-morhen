-- The queue: one row per phone send. Bodies are opaque text; n8n parses them.
-- received_at is an ISO-8601 UTC string, so string comparison orders it correctly.
CREATE TABLE IF NOT EXISTS inbox (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  received_at TEXT    NOT NULL,
  body        TEXT    NOT NULL
);

-- The daily retention sweep deletes by age.
CREATE INDEX IF NOT EXISTS inbox_received_at ON inbox (received_at);
