#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DATABASE_URL="${DATABASE_URL:-sqlite:///planet_patrimonio.db}"
BACKUP_DIR="${BACKUP_DIR:-$PROJECT_ROOT/backups}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"

mkdir -p "$BACKUP_DIR"

if [[ "$DATABASE_URL" == sqlite:///* ]]; then
  raw_path="${DATABASE_URL#sqlite:///}"
  if [[ "$raw_path" = /* ]]; then
    source_path="$raw_path"
  else
    source_path="$PROJECT_ROOT/$raw_path"
  fi
  if [[ ! -f "$source_path" ]]; then
    candidate="$PROJECT_ROOT/instance/$(basename "$raw_path")"
    [[ -f "$candidate" ]] && source_path="$candidate"
  fi
  [[ -f "$source_path" ]] || { echo "Banco SQLite nao encontrado: $source_path" >&2; exit 1; }
  cp "$source_path" "$BACKUP_DIR/planet_patrimonio_$TIMESTAMP.db"
elif [[ "$DATABASE_URL" == postgresql://* || "$DATABASE_URL" == postgresql+psycopg://* ]]; then
  command -v pg_dump >/dev/null || { echo "pg_dump nao encontrado no PATH" >&2; exit 1; }
  pg_dump --format=custom --file="$BACKUP_DIR/planet_patrimonio_$TIMESTAMP.dump" "$DATABASE_URL"
else
  echo "DATABASE_URL nao suportado para backup: $DATABASE_URL" >&2
  exit 1
fi

if [[ "$RETENTION_DAYS" =~ ^[0-9]+$ && "$RETENTION_DAYS" -gt 0 ]]; then
  find "$BACKUP_DIR" -type f -mtime +"$RETENTION_DAYS" -delete
fi
