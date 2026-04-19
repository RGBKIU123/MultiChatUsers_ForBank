# ============================================================
#  db.py — SQLite3 Database Layer for the Kivy Chat App
#
#  Tables:
#    clients    → every TCP connection (connect / disconnect)
#    messages   → every message routed through the server
#    events     → server-level lifecycle events (start, error, …)
#
#  Usage (server):
#    from db import ChatDB
#    db = ChatDB()                        # opens / creates chat.db
#    db.log_client_connected(addr)
#    db.log_message(sender_addr, size_bytes)
#    db.log_client_disconnected(addr)
#
#  Usage (client — optional, for local sent/received history):
#    from db import ChatDB
#    db = ChatDB("client_history.db")
#    db.log_sent_message(plain_text)
#    db.log_received_message(plain_text)
# ============================================================

import sqlite3
import threading
import datetime
import os
from contextlib import contextmanager


# ── Module-level lock so multiple threads share one connection safely ──
_lock = threading.Lock()


class ChatDB:
    """
    Thread-safe SQLite3 database for the chat application.

    Parameters
    ----------
    path : str
        File path for the SQLite database.
        Defaults to 'chat.db' in the current working directory.
    """

    def __init__(self, path: str = "chat.db"):
        self.path = path
        self._local = threading.local()   # per-thread connection cache
        self._init_schema()
        print(f"[DB] Opened database at '{os.path.abspath(path)}'")

    # ──────────────────────────────────────────────────────────────
    #  Internal helpers
    # ──────────────────────────────────────────────────────────────

    def _get_conn(self) -> sqlite3.Connection:
        """
        Return a per-thread SQLite connection (created lazily).
        check_same_thread=False is safe here because we gate every
        write behind _lock.
        """
        if not hasattr(self._local, "conn") or self._local.conn is None:
            self._local.conn = sqlite3.connect(
                self.path,
                check_same_thread=False,
                detect_types=sqlite3.PARSE_DECLTYPES | sqlite3.PARSE_COLNAMES,
            )
            self._local.conn.row_factory = sqlite3.Row
            self._local.conn.execute("PRAGMA journal_mode=WAL")   # better concurrency
            self._local.conn.execute("PRAGMA foreign_keys=ON")
        return self._local.conn

    @contextmanager
    def _cursor(self):
        """Context manager: acquire lock, yield cursor, commit or rollback."""
        with _lock:
            conn = self._get_conn()
            cur  = conn.cursor()
            try:
                yield cur
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                cur.close()

    @staticmethod
    def _now() -> str:
        return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # ──────────────────────────────────────────────────────────────
    #  Schema creation
    # ──────────────────────────────────────────────────────────────

    def _init_schema(self):
        """Create all tables if they don't already exist."""
        with _lock:
            conn = self._get_conn()
            conn.executescript("""
                -- ------------------------------------------------
                -- clients: one row per TCP connection
                -- ------------------------------------------------
                CREATE TABLE IF NOT EXISTS clients (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    host            TEXT    NOT NULL,
                    port            INTEGER NOT NULL,
                    connected_at    TEXT    NOT NULL,
                    disconnected_at TEXT,               -- NULL while still live
                    messages_sent   INTEGER NOT NULL DEFAULT 0,
                    bytes_sent      INTEGER NOT NULL DEFAULT 0
                );

                -- ------------------------------------------------
                -- messages: every message the server relays
                -- ------------------------------------------------
                CREATE TABLE IF NOT EXISTS messages (
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    client_id    INTEGER REFERENCES clients(id) ON DELETE SET NULL,
                    sender_host  TEXT    NOT NULL,
                    sender_port  INTEGER NOT NULL,
                    size_bytes   INTEGER NOT NULL,
                    recipients   INTEGER NOT NULL DEFAULT 0,
                    sent_at      TEXT    NOT NULL,
                    -- Optional: store decrypted text only from the *client* side
                    plain_text   TEXT
                );

                -- ------------------------------------------------
                -- events: server / client lifecycle log
                -- ------------------------------------------------
                CREATE TABLE IF NOT EXISTS events (
                    id         INTEGER PRIMARY KEY AUTOINCREMENT,
                    level      TEXT NOT NULL DEFAULT 'INFO',  -- INFO | WARN | ERROR
                    source     TEXT NOT NULL,                 -- 'server' | 'client'
                    message    TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
            """)
            conn.commit()

    # ──────────────────────────────────────────────────────────────
    #  Server-side API
    # ──────────────────────────────────────────────────────────────

    def log_client_connected(self, addr: tuple) -> int:
        """
        Record a new TCP connection.

        Parameters
        ----------
        addr : (host, port)  — as returned by socket.accept()

        Returns
        -------
        int : the new row's id (use it in log_message / log_client_disconnected)
        """
        host, port = addr
        with self._cursor() as cur:
            cur.execute(
                "INSERT INTO clients (host, port, connected_at) VALUES (?, ?, ?)",
                (host, port, self._now()),
            )
            row_id = cur.lastrowid

        self.log_event("INFO", "server", f"Client connected: {host}:{port} (id={row_id})")
        return row_id

    def log_client_disconnected(self, addr: tuple):
        """
        Stamp the disconnect time on the most-recent open connection for addr.

        Parameters
        ----------
        addr : (host, port)
        """
        host, port = addr
        with self._cursor() as cur:
            cur.execute(
                """
                UPDATE clients
                SET    disconnected_at = ?
                WHERE  host = ? AND port = ? AND disconnected_at IS NULL
                ORDER  BY id DESC
                LIMIT  1
                """,
                (self._now(), host, port),
            )

        self.log_event("INFO", "server", f"Client disconnected: {host}:{port}")

    def log_message(
        self,
        sender_addr: tuple,
        size_bytes: int,
        recipients: int = 0,
        plain_text: str | None = None,
    ):
        """
        Record a relayed message and update the sender's stats.

        Parameters
        ----------
        sender_addr : (host, port)
        size_bytes  : length of the encrypted payload
        recipients  : how many clients received the broadcast
        plain_text  : decrypted content (only available on client side)
        """
        host, port = sender_addr
        now = self._now()

        with self._cursor() as cur:
            # Resolve the active client_id for this address
            cur.execute(
                """
                SELECT id FROM clients
                WHERE  host = ? AND port = ? AND disconnected_at IS NULL
                ORDER  BY id DESC LIMIT 1
                """,
                (host, port),
            )
            row = cur.fetchone()
            client_id = row["id"] if row else None

            # Insert message record
            cur.execute(
                """
                INSERT INTO messages
                    (client_id, sender_host, sender_port, size_bytes, recipients, sent_at, plain_text)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (client_id, host, port, size_bytes, recipients, now, plain_text),
            )

            # Update rolling stats on the client row
            if client_id is not None:
                cur.execute(
                    """
                    UPDATE clients
                    SET messages_sent = messages_sent + 1,
                        bytes_sent    = bytes_sent    + ?
                    WHERE id = ?
                    """,
                    (size_bytes, client_id),
                )

    def log_event(self, level: str, source: str, message: str):
        """
        Append an entry to the events log.

        Parameters
        ----------
        level   : 'INFO' | 'WARN' | 'ERROR'
        source  : 'server' | 'client'
        message : free-form description
        """
        with self._cursor() as cur:
            cur.execute(
                "INSERT INTO events (level, source, message, created_at) VALUES (?, ?, ?, ?)",
                (level, source, message, self._now()),
            )

    # ──────────────────────────────────────────────────────────────
    #  Client-side API  (local message history)
    # ──────────────────────────────────────────────────────────────

    def log_sent_message(self, plain_text: str):
        """Store a message the local user sent (client.py usage)."""
        self.log_message(
            sender_addr=("localhost", 0),
            size_bytes=len(plain_text.encode("utf-8")),
            recipients=1,
            plain_text=plain_text,
        )

    def log_received_message(self, plain_text: str, sender_host: str = "remote"):
        """Store a message received from another client (client.py usage)."""
        now = self._now()
        with self._cursor() as cur:
            cur.execute(
                """
                INSERT INTO messages
                    (client_id, sender_host, sender_port, size_bytes, recipients, sent_at, plain_text)
                VALUES (NULL, ?, 0, ?, 1, ?, ?)
                """,
                (sender_host, len(plain_text.encode("utf-8")), now, plain_text),
            )

    # ──────────────────────────────────────────────────────────────
    #  Query helpers  (useful for admin scripts / debugging)
    # ──────────────────────────────────────────────────────────────

    def get_active_clients(self) -> list[sqlite3.Row]:
        """Return all clients that have not yet disconnected."""
        with self._cursor() as cur:
            cur.execute(
                "SELECT * FROM clients WHERE disconnected_at IS NULL ORDER BY connected_at"
            )
            return cur.fetchall()

    def get_recent_messages(self, limit: int = 50) -> list[sqlite3.Row]:
        """Return the most recent `limit` messages, newest first."""
        with self._cursor() as cur:
            cur.execute(
                "SELECT * FROM messages ORDER BY id DESC LIMIT ?",
                (limit,),
            )
            return cur.fetchall()

    def get_client_stats(self) -> list[sqlite3.Row]:
        """Return per-client message and byte totals, sorted by messages sent."""
        with self._cursor() as cur:
            cur.execute(
                """
                SELECT   host, port, connected_at, disconnected_at,
                         messages_sent, bytes_sent
                FROM     clients
                ORDER BY messages_sent DESC
                """
            )
            return cur.fetchall()

    def get_events(self, level: str | None = None, limit: int = 100) -> list[sqlite3.Row]:
        """Return recent events, optionally filtered by level ('INFO'/'WARN'/'ERROR')."""
        with self._cursor() as cur:
            if level:
                cur.execute(
                    "SELECT * FROM events WHERE level = ? ORDER BY id DESC LIMIT ?",
                    (level, limit),
                )
            else:
                cur.execute(
                    "SELECT * FROM events ORDER BY id DESC LIMIT ?",
                    (limit,),
                )
            return cur.fetchall()

    def close(self):
        """Close the per-thread connection if open."""
        conn = getattr(self._local, "conn", None)
        if conn:
            conn.close()
            self._local.conn = None
            print("[DB] Connection closed")
