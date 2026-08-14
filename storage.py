from __future__ import annotations

import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .moderation import Rule, validate_rule


class GroupStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def initialize(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    group_id TEXT NOT NULL,
                    sender_id TEXT NOT NULL,
                    sender_name TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_messages_group
                    ON messages(group_id, id DESC);

                CREATE TABLE IF NOT EXISTS rules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    group_id TEXT NOT NULL,
                    kind TEXT NOT NULL CHECK(kind IN ('keyword', 'regex')),
                    pattern TEXT NOT NULL,
                    UNIQUE(group_id, kind, pattern)
                );
                CREATE INDEX IF NOT EXISTS idx_rules_group ON rules(group_id, id);

                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    group_id TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_memories_group
                    ON memories(group_id, id);

                CREATE TABLE IF NOT EXISTS warnings (
                    group_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    count INTEGER NOT NULL DEFAULT 0,
                    last_reason TEXT NOT NULL DEFAULT '',
                    updated_at INTEGER NOT NULL,
                    PRIMARY KEY(group_id, user_id)
                );

                CREATE TABLE IF NOT EXISTS global_bans (
                    user_id TEXT PRIMARY KEY,
                    reason TEXT NOT NULL DEFAULT '',
                    created_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS joins (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    group_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    joined_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_joins_group_time
                    ON joins(group_id, joined_at DESC);

                CREATE TABLE IF NOT EXISTS group_sessions (
                    group_id TEXT PRIMARY KEY,
                    unified_origin TEXT NOT NULL,
                    updated_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS keyword_replies (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    group_id TEXT NOT NULL,
                    match_mode TEXT NOT NULL CHECK(match_mode IN ('contains', 'exact', 'regex')),
                    trigger_text TEXT NOT NULL,
                    response_text TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1
                );
                CREATE INDEX IF NOT EXISTS idx_keyword_group
                    ON keyword_replies(group_id, id);

                CREATE TABLE IF NOT EXISTS schedules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    group_id TEXT NOT NULL,
                    unified_origin TEXT NOT NULL,
                    content TEXT NOT NULL,
                    interval_seconds INTEGER NOT NULL,
                    next_run INTEGER NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1
                );
                CREATE INDEX IF NOT EXISTS idx_schedules_due
                    ON schedules(enabled, next_run);

                CREATE TABLE IF NOT EXISTS votes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    group_id TEXT NOT NULL,
                    target_user_id TEXT NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    required_votes INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open'
                );
                CREATE TABLE IF NOT EXISTS vote_entries (
                    vote_id INTEGER NOT NULL REFERENCES votes(id) ON DELETE CASCADE,
                    voter_user_id TEXT NOT NULL,
                    PRIMARY KEY(vote_id, voter_user_id)
                );
                """
            )

    def add_message(
        self,
        group_id: str,
        sender_id: str,
        sender_name: str,
        content: str,
        limit: int,
    ) -> None:
        safe_limit = max(50, min(limit, 5000))
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO messages(group_id, sender_id, sender_name, content, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    group_id,
                    sender_id,
                    sender_name[:80],
                    content[:4000],
                    int(time.time()),
                ),
            )
            conn.execute(
                "DELETE FROM messages WHERE group_id = ? AND id NOT IN "
                "(SELECT id FROM messages WHERE group_id = ? ORDER BY id DESC LIMIT ?)",
                (group_id, group_id, safe_limit),
            )

    def recent_messages(self, group_id: str, limit: int) -> list[dict[str, str]]:
        safe_limit = max(1, min(limit, 100))
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT sender_id, sender_name, content FROM messages "
                "WHERE group_id = ? ORDER BY id DESC LIMIT ?",
                (group_id, safe_limit),
            ).fetchall()
        return [dict(row) for row in reversed(rows)]

    def add_rule(self, group_id: str, kind: str, pattern: str) -> int:
        pattern = pattern.strip()
        validate_rule(kind, pattern)
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO rules(group_id, kind, pattern) VALUES (?, ?, ?)",
                (group_id, kind, pattern),
            )
            return int(cursor.lastrowid)

    def list_rules(self, group_id: str) -> list[Rule]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, kind, pattern FROM rules WHERE group_id = ? ORDER BY id",
                (group_id,),
            ).fetchall()
        return [Rule(int(row["id"]), row["kind"], row["pattern"]) for row in rows]

    def delete_rule(self, group_id: str, rule_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM rules WHERE group_id = ? AND id = ?",
                (group_id, rule_id),
            )
            return cursor.rowcount > 0

    def add_memory(self, group_id: str, content: str) -> int:
        content = content.strip()
        if not content or len(content) > 2000:
            raise ValueError("记忆内容长度必须为 1-2000 个字符")
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO memories(group_id, content, created_at) VALUES (?, ?, ?)",
                (group_id, content, int(time.time())),
            )
            return int(cursor.lastrowid)

    def list_memories(self, group_id: str, limit: int = 50) -> list[tuple[int, str]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, content FROM memories WHERE group_id = ? ORDER BY id LIMIT ?",
                (group_id, max(1, min(limit, 100))),
            ).fetchall()
        return [(int(row["id"]), row["content"]) for row in rows]

    def delete_memory(self, group_id: str, memory_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM memories WHERE group_id = ? AND id = ?",
                (group_id, memory_id),
            )
            return cursor.rowcount > 0

    def add_warning(self, group_id: str, user_id: str, reason: str) -> int:
        now = int(time.time())
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO warnings(group_id, user_id, count, last_reason, updated_at) "
                "VALUES (?, ?, 1, ?, ?) ON CONFLICT(group_id, user_id) DO UPDATE SET "
                "count = count + 1, last_reason = excluded.last_reason, "
                "updated_at = excluded.updated_at",
                (group_id, user_id, reason[:256], now),
            )
            row = conn.execute(
                "SELECT count FROM warnings WHERE group_id = ? AND user_id = ?",
                (group_id, user_id),
            ).fetchone()
        return int(row["count"])

    def get_warning(self, group_id: str, user_id: str) -> int:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT count FROM warnings WHERE group_id = ? AND user_id = ?",
                (group_id, user_id),
            ).fetchone()
        return int(row["count"]) if row else 0

    def clear_warning(self, group_id: str, user_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM warnings WHERE group_id = ? AND user_id = ?",
                (group_id, user_id),
            )
            return cursor.rowcount > 0

    def ban_user(self, user_id: str, reason: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO global_bans(user_id, reason, created_at) VALUES (?, ?, ?) "
                "ON CONFLICT(user_id) DO UPDATE SET reason = excluded.reason, "
                "created_at = excluded.created_at",
                (user_id, reason[:500], int(time.time())),
            )

    def unban_user(self, user_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM global_bans WHERE user_id = ?", (user_id,)
            )
            return cursor.rowcount > 0

    def get_ban_reason(self, user_id: str) -> str | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT reason FROM global_bans WHERE user_id = ?", (user_id,)
            ).fetchone()
        return str(row["reason"]) if row else None

    def record_join(self, group_id: str, user_id: str, window_seconds: int) -> int:
        now = int(time.time())
        cutoff = now - max(10, window_seconds)
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO joins(group_id, user_id, joined_at) VALUES (?, ?, ?)",
                (group_id, user_id, now),
            )
            conn.execute("DELETE FROM joins WHERE joined_at < ?", (cutoff - 3600,))
            row = conn.execute(
                "SELECT COUNT(*) AS total FROM joins WHERE group_id = ? AND joined_at >= ?",
                (group_id, cutoff),
            ).fetchone()
        return int(row["total"])

    def remember_session(self, group_id: str, unified_origin: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO group_sessions(group_id, unified_origin, updated_at) "
                "VALUES (?, ?, ?) ON CONFLICT(group_id) DO UPDATE SET "
                "unified_origin = excluded.unified_origin, updated_at = excluded.updated_at",
                (group_id, unified_origin, int(time.time())),
            )

    def add_keyword_reply(
        self, group_id: str, mode: str, trigger: str, response: str
    ) -> int:
        trigger, response = trigger.strip(), response.strip()
        if mode not in {"contains", "exact", "regex"}:
            raise ValueError("匹配模式必须是 contains、exact 或 regex")
        if not trigger or len(trigger) > 256 or not response or len(response) > 2000:
            raise ValueError("触发词或回复内容长度无效")
        if mode == "regex":
            validate_rule("regex", trigger)
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO keyword_replies(group_id, match_mode, trigger_text, response_text) "
                "VALUES (?, ?, ?, ?)",
                (group_id, mode, trigger, response),
            )
            return int(cursor.lastrowid)

    def list_keyword_replies(self, group_id: str) -> list[dict[str, object]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, match_mode, trigger_text, response_text FROM keyword_replies "
                "WHERE group_id = ? AND enabled = 1 ORDER BY id",
                (group_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_keyword_reply(self, group_id: str, item_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM keyword_replies WHERE group_id = ? AND id = ?",
                (group_id, item_id),
            )
            return cursor.rowcount > 0

    def add_schedule(
        self,
        group_id: str,
        unified_origin: str,
        content: str,
        interval_seconds: int,
    ) -> int:
        interval = max(60, min(interval_seconds, 31_536_000))
        content = content.strip()
        if not content or len(content) > 2000:
            raise ValueError("定时消息长度必须为 1-2000 个字符")
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO schedules(group_id, unified_origin, content, interval_seconds, next_run) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    group_id,
                    unified_origin,
                    content,
                    interval,
                    int(time.time()) + interval,
                ),
            )
            return int(cursor.lastrowid)

    def list_schedules(self, group_id: str) -> list[dict[str, object]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, content, interval_seconds, next_run FROM schedules "
                "WHERE group_id = ? AND enabled = 1 ORDER BY id",
                (group_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_schedule(self, group_id: str, item_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM schedules WHERE group_id = ? AND id = ?",
                (group_id, item_id),
            )
            return cursor.rowcount > 0

    def claim_due_schedules(self, now: int | None = None) -> list[dict[str, object]]:
        current = int(time.time()) if now is None else int(now)
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, unified_origin, content, interval_seconds FROM schedules "
                "WHERE enabled = 1 AND next_run <= ? ORDER BY next_run LIMIT 20",
                (current,),
            ).fetchall()
            for row in rows:
                conn.execute(
                    "UPDATE schedules SET next_run = ? WHERE id = ?",
                    (current + int(row["interval_seconds"]), int(row["id"])),
                )
        return [dict(row) for row in rows]

    def start_vote(
        self,
        group_id: str,
        target_user_id: str,
        reason: str,
        required_votes: int,
        duration_seconds: int,
    ) -> int:
        required = max(2, min(required_votes, 100))
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO votes(group_id, target_user_id, reason, required_votes, expires_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    group_id,
                    target_user_id,
                    reason[:500],
                    required,
                    int(time.time()) + max(60, min(duration_seconds, 86400)),
                ),
            )
            return int(cursor.lastrowid)

    def cast_vote(
        self, group_id: str, vote_id: int, voter_user_id: str
    ) -> dict[str, object]:
        now = int(time.time())
        with self._lock, self._connect() as conn:
            vote = conn.execute(
                "SELECT * FROM votes WHERE id = ? AND group_id = ?",
                (vote_id, group_id),
            ).fetchone()
            if not vote or vote["status"] != "open":
                raise ValueError("投票不存在或已结束")
            if str(vote["target_user_id"]) == voter_user_id:
                raise ValueError("被投票用户不能给自己投票")
            if int(vote["expires_at"]) < now:
                conn.execute(
                    "UPDATE votes SET status = 'expired' WHERE id = ?", (vote_id,)
                )
                raise ValueError("投票已过期")
            try:
                conn.execute(
                    "INSERT INTO vote_entries(vote_id, voter_user_id) VALUES (?, ?)",
                    (vote_id, voter_user_id),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("你已经投过票") from exc
            row = conn.execute(
                "SELECT COUNT(*) AS total FROM vote_entries WHERE vote_id = ?",
                (vote_id,),
            ).fetchone()
            count = int(row["total"])
            passed = count >= int(vote["required_votes"])
            if passed:
                conn.execute(
                    "UPDATE votes SET status = 'passed' WHERE id = ?", (vote_id,)
                )
        return {
            "count": count,
            "required": int(vote["required_votes"]),
            "passed": passed,
            "target_user_id": str(vote["target_user_id"]),
            "reason": str(vote["reason"]),
        }
