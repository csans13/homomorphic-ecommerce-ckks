import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _compute_db_path(raw_db_path: str | None) -> Path:
    if raw_db_path:
        p = Path(raw_db_path)
        return p if p.is_absolute() else (BASE_DIR / p).resolve()
    return BASE_DIR / "data" / "app.db"


_INITIAL_ENV_DB_PATH = os.getenv("DB_PATH")
DB_PATH: Path = _compute_db_path(_INITIAL_ENV_DB_PATH)
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def resolve_db_path() -> Path:
    """Return active database path, honoring runtime `DB_PATH` env or `db.DB_PATH` overrides."""
    current_env = os.getenv("DB_PATH")
    if current_env != _INITIAL_ENV_DB_PATH:
        return _compute_db_path(current_env)
    return Path(DB_PATH)


def get_connection(*, autocommit: bool = False) -> sqlite3.Connection:
    target_path = resolve_db_path()
    target_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        target_path,
        timeout=5.0,
        isolation_level=None if autocommit else "",
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


@contextmanager
def immediate_transaction() -> Iterator[sqlite3.Connection]:
    """Execute a SQLite `BEGIN IMMEDIATE` write transaction with guaranteed commit/rollback."""
    conn = get_connection(autocommit=True)
    try:
        conn.execute("BEGIN IMMEDIATE;")
        yield conn
        conn.execute("COMMIT;")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK;")
        raise
    finally:
        conn.close()


def _migrate_legacy_user_crypto_if_needed(conn: sqlite3.Connection) -> None:
    """Rebuild a legacy `user_crypto` table into the current single-blob shape.

    Legacy shapes: separate `public_key_blob`/`relin_key_blob`/`private_key_blob`
    columns, or a single `public_context_blob` column (renamed to `params_blob`).
    """
    cols = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(user_crypto)").fetchall()
    }
    if not cols:
        return
    legacy_cols = {"public_key_blob", "relin_key_blob", "private_key_blob"}
    if not (cols & legacy_cols) and "public_context_blob" not in cols:
        return
    # Earlier drafts used `public_context_blob`; both map onto `params_blob`.
    context_col = "params_blob" if "params_blob" in cols else "public_context_blob"

    conn.execute("PRAGMA foreign_keys = OFF;")
    try:
        conn.execute("BEGIN IMMEDIATE;")
        conn.execute(
            """
            CREATE TABLE user_crypto_new (
              user_id TEXT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
              profile TEXT NOT NULL,
              poly_modulus_degree INTEGER NOT NULL,
              coeff_mod_bit_sizes TEXT NOT NULL,
              global_scale REAL NOT NULL,
              params_blob BLOB NOT NULL,
              lib_name TEXT NOT NULL,
              lib_version TEXT NOT NULL,
              format_version INTEGER NOT NULL DEFAULT 1,
              updated_at TEXT NOT NULL DEFAULT (strftime('%FT%R:%fZ', 'now'))
            )
            """
        )
        conn.execute(
            f"""
            INSERT INTO user_crypto_new (
                user_id, profile, poly_modulus_degree, coeff_mod_bit_sizes,
                global_scale, params_blob, lib_name, lib_version, format_version, updated_at
            )
            SELECT
                user_id, profile, poly_modulus_degree, coeff_mod_bit_sizes,
                global_scale, {context_col}, lib_name, lib_version, format_version, updated_at
            FROM user_crypto
            """
        )
        conn.execute("DROP TABLE user_crypto;")
        conn.execute("ALTER TABLE user_crypto_new RENAME TO user_crypto;")
        conn.execute("COMMIT;")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK;")
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON;")


def init_db() -> None:
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    conn = get_connection(autocommit=True)
    try:
        _migrate_legacy_user_crypto_if_needed(conn)
        conn.executescript(schema_sql)
    finally:
        conn.close()


if __name__ == "__main__":
    try:
        init_db()
        conn = get_connection()
        try:
            sql_ver = conn.execute("SELECT sqlite_version()").fetchone()[0]
            tables = [
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            ]
        finally:
            conn.close()
        print(f"Database initialized at: {resolve_db_path()}")
        print(f"SQLite version: {sql_ver}")
        print(f"Tables: {', '.join(tables)}")
    except sqlite3.Error as e:
        print("Database error:", e)
