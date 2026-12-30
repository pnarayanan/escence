"""Apply versioned SQL migrations to the configured Postgres database."""

import argparse
import os
from pathlib import Path

import psycopg
from psycopg import sql

from escence.config import load_dotenv

_MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def ensure_app_role(
    conn: psycopg.Connection,
    *,
    role_name: str = "escence_app",
    password: str | None = None,
) -> bool:
    """Create/update the restricted app role when a password is configured."""
    app_password = password or os.environ.get("ESCENCE_APP_DB_PASSWORD")
    if not app_password:
        return False
    exists = conn.execute(
        "SELECT 1 FROM pg_roles WHERE rolname = %s",
        (role_name,),
    ).fetchone()
    if exists is None:
        conn.execute(
            sql.SQL(
                "CREATE ROLE {} LOGIN PASSWORD {} "
                "NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"
            ).format(sql.Identifier(role_name), sql.Literal(app_password))
        )
    else:
        conn.execute(
            sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD {}").format(
                sql.Identifier(role_name),
                sql.Literal(app_password),
            )
        )
    conn.execute(
        sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
            sql.Identifier(conn.info.dbname),
            sql.Identifier(role_name),
        )
    )
    return True


def run_migrations(dsn: str | None = None) -> list[str]:
    """Apply any unapplied .sql migrations in name order."""
    load_dotenv()
    database_url = dsn or os.environ.get("MIGRATION_DATABASE_URL")
    if not database_url:
        raise RuntimeError("MIGRATION_DATABASE_URL is not set")

    applied_now: list[str] = []
    with psycopg.connect(database_url, autocommit=True) as conn:
        ensure_app_role(conn)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
        applied = {
            row[0]
            for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
        }
        for path in sorted(_MIGRATIONS_DIR.glob("*.sql")):
            version = path.name
            if version in applied:
                continue
            sql_text = path.read_text(encoding="utf-8")
            with conn.transaction():
                conn.execute(sql_text)
                conn.execute(
                    "INSERT INTO schema_migrations (version) VALUES (%s)",
                    (version,),
                )
            applied_now.append(version)
    return applied_now


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply Escence Postgres migrations")
    parser.add_argument("--dsn", default=None, help="Migration database URL")
    args = parser.parse_args(argv)
    applied = run_migrations(args.dsn)
    if applied:
        for version in applied:
            print(f"applied {version}")
    else:
        print("no migrations to apply")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
