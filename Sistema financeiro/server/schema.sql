PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS accounts (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'checking', institution TEXT DEFAULT '',
  opening_balance INTEGER NOT NULL DEFAULT 0, color TEXT DEFAULT '#a7833d', created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS categories (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('income','expense')),
  icon TEXT DEFAULT 'CircleDollarSign', color TEXT DEFAULT '#a7833d', UNIQUE(user_id,name,kind)
);
CREATE TABLE IF NOT EXISTS cards (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name TEXT NOT NULL, brand TEXT DEFAULT 'Visa', last_four TEXT DEFAULT '',
  limit_amount INTEGER NOT NULL DEFAULT 0, closing_day INTEGER NOT NULL DEFAULT 20,
  due_day INTEGER NOT NULL DEFAULT 5, created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS transactions (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  pair_id TEXT, type TEXT NOT NULL, description TEXT NOT NULL, amount INTEGER NOT NULL CHECK(amount > 0),
  category_id TEXT REFERENCES categories(id) ON DELETE SET NULL,
  account_id TEXT REFERENCES accounts(id) ON DELETE SET NULL,
  card_id TEXT REFERENCES cards(id) ON DELETE SET NULL,
  date TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'paid', payment_method TEXT DEFAULT '',
  notes TEXT DEFAULT '', recurrence TEXT DEFAULT '', installment_group TEXT DEFAULT '',
  installment_number INTEGER, installment_total INTEGER, import_hash TEXT, card_invoice_month TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS transactions_user_date ON transactions(user_id,date);
CREATE UNIQUE INDEX IF NOT EXISTS transactions_import_unique ON transactions(user_id,import_hash) WHERE import_hash IS NOT NULL;
CREATE TABLE IF NOT EXISTS budgets (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  category_id TEXT NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
  amount INTEGER NOT NULL CHECK(amount >= 0), month TEXT NOT NULL,
  UNIQUE(user_id,category_id,month)
);
CREATE TABLE IF NOT EXISTS goals (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name TEXT NOT NULL, target_amount INTEGER NOT NULL CHECK(target_amount > 0),
  saved_amount INTEGER NOT NULL DEFAULT 0 CHECK(saved_amount >= 0), due_date TEXT DEFAULT '', icon TEXT DEFAULT 'Target', color TEXT DEFAULT '#a7833d'
);
CREATE TABLE IF NOT EXISTS goal_contributions (
  id TEXT PRIMARY KEY, goal_id TEXT NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  amount INTEGER NOT NULL CHECK(amount > 0), date TEXT NOT NULL, note TEXT DEFAULT ''
);
