"""
VOLT-AI 2.0 Persistent SQLite Session Memory & Recovery Store.

Stores agent sessions, conversation history, execution plans, tool calls,
tool results, modified files, approval decisions, tasks, verification results,
and checkpoint references — with automatic secret redaction before saving.
"""
import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from cli.security import scrub_data, scrub_secrets

DEFAULT_SESSIONS_DB = Path.home() / ".volt-ai" / "sessions.db"


class SessionStore:
    """SQLite-backed session persistence for VOLT-AI 2.0."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_SESSIONS_DB
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS agent_sessions (
                    session_id TEXT PRIMARY KEY,
                    workspace TEXT NOT NULL,
                    task_prompt TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'running',
                    model TEXT NOT NULL DEFAULT 'VOLT-AI',
                    permission_mode TEXT NOT NULL DEFAULT 'approval',
                    plan_text TEXT DEFAULT '',
                    verification_status TEXT DEFAULT 'unverified',
                    checkpoint_id TEXT DEFAULT '',
                    iterations INTEGER DEFAULT 0,
                    tokens_in INTEGER DEFAULT 0,
                    tokens_out INTEGER DEFAULT 0,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS session_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT,
                    tool_calls_json TEXT,
                    tool_call_id TEXT,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS session_tool_calls (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    arguments_json TEXT,
                    ok INTEGER NOT NULL,
                    output_text TEXT,
                    error_text TEXT,
                    duration_ms INTEGER DEFAULT 0,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS session_modifications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    diff_text TEXT,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS session_approvals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    permission_level TEXT NOT NULL,
                    summary TEXT,
                    approved INTEGER NOT NULL,
                    mode TEXT NOT NULL,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS session_tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL,
                    notes TEXT DEFAULT ''
                );
                """
            )

    def create_session(
        self,
        workspace: str,
        task_prompt: str,
        model: str = "VOLT-AI",
        permission_mode: str = "approval",
        session_id: Optional[str] = None,
    ) -> str:
        sid = session_id or f"sess_{int(time.time())}_{uuid.uuid4().hex[:6]}"
        now = time.time()
        clean_prompt = scrub_secrets(task_prompt) or ""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_sessions (
                    session_id, workspace, task_prompt, status, model,
                    permission_mode, created_at, updated_at
                ) VALUES (?, ?, ?, 'running', ?, ?, ?, ?)
                """,
                (sid, str(workspace), clean_prompt, model, permission_mode, now, now),
            )
        return sid

    def update_session(self, session_id: str, **fields: Any) -> None:
        allowed = {
            "status", "model", "permission_mode", "plan_text",
            "verification_status", "checkpoint_id", "iterations",
            "tokens_in", "tokens_out",
        }
        updates = {k: scrub_data(v) for k, v in fields.items() if k in allowed}
        if not updates:
            return
        updates["updated_at"] = time.time()
        cols = ", ".join(f"{k} = ?" for k in updates.keys())
        vals = list(updates.values()) + [session_id]
        with self._connect() as conn:
            conn.execute(f"UPDATE agent_sessions SET {cols} WHERE session_id = ?", vals)

    def append_message(self, session_id: str, seq: int, msg: Dict[str, Any]) -> None:
        clean_msg = scrub_data(msg)
        content = clean_msg.get("content")
        if isinstance(content, (list, dict)):
            content = json.dumps(content)
        tc_json = json.dumps(clean_msg.get("tool_calls")) if clean_msg.get("tool_calls") else None
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO session_messages (session_id, seq, role, content, tool_calls_json, tool_call_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    seq,
                    clean_msg.get("role", "user"),
                    content,
                    tc_json,
                    clean_msg.get("tool_call_id"),
                    time.time(),
                ),
            )

    def replace_messages(self, session_id: str, messages: List[Dict[str, Any]]) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM session_messages WHERE session_id = ?", (session_id,))
        for idx, m in enumerate(messages):
            self.append_message(session_id, idx, m)

    def record_tool_call(
        self,
        session_id: str,
        tool_name: str,
        arguments: Dict[str, Any],
        ok: bool,
        output: str,
        error: Optional[str],
        duration_ms: int,
    ) -> None:
        clean_args = json.dumps(scrub_data(arguments))
        clean_out = (scrub_secrets(output) or "")[:8000]
        clean_err = scrub_secrets(error) if error else None
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO session_tool_calls (session_id, tool_name, arguments_json, ok, output_text, error_text, duration_ms, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (session_id, tool_name, clean_args, 1 if ok else 0, clean_out, clean_err, duration_ms, time.time()),
            )

    def record_modification(self, session_id: str, file_path: str, diff_text: str) -> None:
        clean_diff = (scrub_secrets(diff_text) or "")[:12000]
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO session_modifications (session_id, file_path, diff_text, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (session_id, file_path, clean_diff, time.time()),
            )

    def record_approval(
        self,
        session_id: str,
        tool_name: str,
        permission_level: str,
        summary: str,
        approved: bool,
        mode: str,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO session_approvals (session_id, tool_name, permission_level, summary, approved, mode, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (session_id, tool_name, permission_level, scrub_secrets(summary) or "", 1 if approved else 0, mode, time.time()),
            )

    def save_tasks(self, session_id: str, tasks: List[Dict[str, Any]]) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM session_tasks WHERE session_id = ?", (session_id,))
            for t in tasks:
                conn.execute(
                    """
                    INSERT INTO session_tasks (session_id, task_id, title, status, notes)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (session_id, t["id"], t["title"], t["status"], scrub_secrets(t.get("notes") or "") or ""),
                )

    def load_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM agent_sessions WHERE session_id = ?", (session_id,)).fetchone()
            if not row:
                return None
            data = dict(row)
            msg_rows = conn.execute(
                "SELECT * FROM session_messages WHERE session_id = ? ORDER BY seq ASC",
                (session_id,),
            ).fetchall()
            messages: List[Dict[str, Any]] = []
            for mr in msg_rows:
                m: Dict[str, Any] = {"role": mr["role"], "content": mr["content"]}
                if mr["tool_calls_json"]:
                    m["tool_calls"] = json.loads(mr["tool_calls_json"])
                if mr["tool_call_id"]:
                    m["tool_call_id"] = mr["tool_call_id"]
                messages.append(m)
            data["messages"] = messages
            data["tasks"] = [
                dict(tr) for tr in conn.execute("SELECT task_id AS id, title, status, notes FROM session_tasks WHERE session_id = ?", (session_id,)).fetchall()
            ]
            data["modifications"] = [
                dict(mod) for mod in conn.execute("SELECT file_path, diff_text, created_at FROM session_modifications WHERE session_id = ? ORDER BY id ASC", (session_id,)).fetchall()
            ]
            data["tool_calls"] = [
                dict(tc) for tc in conn.execute("SELECT * FROM session_tool_calls WHERE session_id = ? ORDER BY id ASC", (session_id,)).fetchall()
            ]
            return data

    def get_latest_session(self, workspace: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            if workspace:
                row = conn.execute(
                    "SELECT session_id FROM agent_sessions WHERE workspace = ? ORDER BY updated_at DESC LIMIT 1",
                    (str(workspace),),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT session_id FROM agent_sessions ORDER BY updated_at DESC LIMIT 1"
                ).fetchone()
            if not row:
                return None
        return self.load_session(row["session_id"])

    def list_sessions(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT session_id, workspace, task_prompt, status, model, permission_mode, verification_status, iterations, updated_at "
                "FROM agent_sessions ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_session(self, session_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM agent_sessions WHERE session_id = ?", (session_id,))
            conn.execute("DELETE FROM session_messages WHERE session_id = ?", (session_id,))
            conn.execute("DELETE FROM session_tool_calls WHERE session_id = ?", (session_id,))
            conn.execute("DELETE FROM session_modifications WHERE session_id = ?", (session_id,))
            conn.execute("DELETE FROM session_approvals WHERE session_id = ?", (session_id,))
            conn.execute("DELETE FROM session_tasks WHERE session_id = ?", (session_id,))
            return cur.rowcount > 0
