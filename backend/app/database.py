"""SQLite persistence layer for call logs, transcript turns, and agent settings."""

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Optional
import uuid

from .config import config
from .models import (
    AgentSettings,
    AgentSettingsUpdate,
    CallCategory,
    CallRecord,
    CallStatus,
    SpeakerRole,
    TranscriptTurn,
    TriggerReason,
)


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


class Database:
    """Lightweight SQLite store for CallAnsweringAgent state."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db_path = db_path or config.db_path
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS calls (
                    id TEXT PRIMARY KEY,
                    caller_number TEXT NOT NULL,
                    caller_name TEXT NOT NULL DEFAULT 'Unknown Caller',
                    trigger_reason TEXT NOT NULL DEFAULT 'no_answer',
                    provider TEXT NOT NULL DEFAULT 'simulator',
                    external_call_sid TEXT,
                    status TEXT NOT NULL DEFAULT 'active_ai',
                    category TEXT NOT NULL DEFAULT 'Unknown',
                    caller_purpose TEXT NOT NULL DEFAULT '',
                    owner_report TEXT NOT NULL DEFAULT '',
                    intent_headline TEXT NOT NULL DEFAULT 'Screening incoming call...',
                    summary TEXT NOT NULL DEFAULT '',
                    is_urgent INTEGER NOT NULL DEFAULT 0,
                    is_spam INTEGER NOT NULL DEFAULT 0,
                    started_at TEXT NOT NULL,
                    ended_at TEXT,
                    duration_seconds INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS turns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    call_id TEXT NOT NULL REFERENCES calls(id) ON DELETE CASCADE,
                    speaker TEXT NOT NULL,
                    text TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_turns_call_id ON turns(call_id);
                CREATE INDEX IF NOT EXISTS idx_calls_started_at ON calls(started_at DESC);
                """
            )
            existing_cols = {
                row["name"] for row in conn.execute("PRAGMA table_info(calls)").fetchall()
            }
            if "caller_purpose" not in existing_cols:
                conn.execute("ALTER TABLE calls ADD COLUMN caller_purpose TEXT NOT NULL DEFAULT ''")
            if "owner_report" not in existing_cols:
                conn.execute("ALTER TABLE calls ADD COLUMN owner_report TEXT NOT NULL DEFAULT ''")
            row = conn.execute("SELECT payload FROM settings WHERE id = 1").fetchone()
            if row is None:
                defaults = AgentSettings(
                    virtual_number=config.active_virtual_number(),
                    telephony_provider="plivo" if config.telephony_provider == "plivo" else "exotel",
                )
                conn.execute(
                    "INSERT INTO settings (id, payload, updated_at) VALUES (1, ?, ?)",
                    (defaults.model_dump_json(), utc_now_iso()),
                )

    def get_settings(self) -> AgentSettings:
        """Fetch current agent settings."""
        with self._connect() as conn:
            row = conn.execute("SELECT payload FROM settings WHERE id = 1").fetchone()
            if not row:
                return AgentSettings()
            return AgentSettings.model_validate_json(row["payload"])

    def update_settings(self, patch: AgentSettingsUpdate) -> AgentSettings:
        """Apply partial updates to stored agent settings."""
        current = self.get_settings()
        updated_data = current.model_dump()
        for key, value in patch.model_dump(exclude_none=True).items():
            updated_data[key] = value
        updated = AgentSettings.model_validate(updated_data)
        with self._connect() as conn:
            conn.execute(
                "UPDATE settings SET payload = ?, updated_at = ? WHERE id = 1",
                (updated.model_dump_json(), utc_now_iso()),
            )
        return updated

    def create_call(
        self,
        caller_number: str,
        trigger_reason: TriggerReason = "no_answer",
        provider: str = "simulator",
        external_call_sid: Optional[str] = None,
        caller_name: str = "Unknown Caller",
    ) -> CallRecord:
        """Create and persist a new call record."""
        call_id = f"call_{uuid.uuid4().hex[:12]}"
        started_at = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO calls (
                    id, caller_number, caller_name, trigger_reason, provider,
                    external_call_sid, status, category, intent_headline, started_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'active_ai', 'Unknown', 'Screening incoming call...', ?)
                """,
                (call_id, caller_number, caller_name, trigger_reason, provider, external_call_sid, started_at),
            )
        return self.get_call(call_id)  # type: ignore[return-value]

    def add_turn(self, call_id: str, speaker: SpeakerRole, text: str) -> TranscriptTurn:
        """Append a transcript turn to an existing call."""
        now = utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO turns (call_id, speaker, text, created_at) VALUES (?, ?, ?, ?)",
                (call_id, speaker, text, now),
            )
            turn_id = cur.lastrowid
        return TranscriptTurn(id=int(turn_id), call_id=call_id, speaker=speaker, text=text, created_at=now)

    def update_call(
        self,
        call_id: str,
        *,
        status: Optional[CallStatus] = None,
        caller_name: Optional[str] = None,
        category: Optional[CallCategory] = None,
        caller_purpose: Optional[str] = None,
        owner_report: Optional[str] = None,
        intent_headline: Optional[str] = None,
        summary: Optional[str] = None,
        is_urgent: Optional[bool] = None,
        is_spam: Optional[bool] = None,
        ended: bool = False,
    ) -> Optional[CallRecord]:
        """Update call metadata, status, or summary fields."""
        existing = self.get_call(call_id)
        if not existing:
            return None

        ended_at = existing.ended_at
        duration = existing.duration_seconds
        if ended and not ended_at:
            ended_at = utc_now_iso()
            start_dt = datetime.fromisoformat(existing.started_at)
            end_dt = datetime.fromisoformat(ended_at)
            duration = max(1, int((end_dt - start_dt).total_seconds()))

        with self._connect() as conn:
            conn.execute(
                """
                UPDATE calls
                SET status = ?,
                    caller_name = ?,
                    category = ?,
                    caller_purpose = ?,
                    owner_report = ?,
                    intent_headline = ?,
                    summary = ?,
                    is_urgent = ?,
                    is_spam = ?,
                    ended_at = ?,
                    duration_seconds = ?
                WHERE id = ?
                """,
                (
                    status or existing.status,
                    caller_name or existing.caller_name,
                    category or existing.category,
                    caller_purpose if caller_purpose is not None else existing.caller_purpose,
                    owner_report if owner_report is not None else existing.owner_report,
                    intent_headline or existing.intent_headline,
                    summary if summary is not None else existing.summary,
                    int(is_urgent if is_urgent is not None else existing.is_urgent),
                    int(is_spam if is_spam is not None else existing.is_spam),
                    ended_at,
                    duration,
                    call_id,
                ),
            )
        return self.get_call(call_id)

    def get_call(self, call_id: str) -> Optional[CallRecord]:
        """Fetch a single call record including all transcript turns."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM calls WHERE id = ?", (call_id,)).fetchone()
            if not row:
                return None
            turn_rows = conn.execute(
                "SELECT * FROM turns WHERE call_id = ? ORDER BY id ASC",
                (call_id,),
            ).fetchall()
        return self._row_to_call(row, turn_rows)

    def get_call_by_external_sid(self, external_call_sid: str) -> Optional[CallRecord]:
        """Look up a call by Exotel/Plivo CallSid."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id FROM calls WHERE external_call_sid = ? ORDER BY started_at DESC LIMIT 1",
                (external_call_sid,),
            ).fetchone()
        if not row:
            return None
        return self.get_call(row["id"])

    def list_calls(self, limit: int = 50) -> list[CallRecord]:
        """List recent calls newest-first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM calls ORDER BY started_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            result: list[CallRecord] = []
            for row in rows:
                turn_rows = conn.execute(
                    "SELECT * FROM turns WHERE call_id = ? ORDER BY id ASC",
                    (row["id"],),
                ).fetchall()
                result.append(self._row_to_call(row, turn_rows))
        return result

    def delete_call(self, call_id: str) -> bool:
        """Delete a call record."""
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM calls WHERE id = ?", (call_id,))
            return cur.rowcount > 0

    @staticmethod
    def _row_to_call(row: sqlite3.Row, turn_rows: list[sqlite3.Row]) -> CallRecord:
        turns = [
            TranscriptTurn(
                id=t["id"],
                call_id=t["call_id"],
                speaker=t["speaker"],
                text=t["text"],
                created_at=t["created_at"],
            )
            for t in turn_rows
        ]
        return CallRecord(
            id=row["id"],
            caller_number=row["caller_number"],
            caller_name=row["caller_name"],
            trigger_reason=row["trigger_reason"],
            provider=row["provider"],
            external_call_sid=row["external_call_sid"],
            status=row["status"],
            category=row["category"],
            caller_purpose=row["caller_purpose"] if "caller_purpose" in row.keys() else "",
            owner_report=row["owner_report"] if "owner_report" in row.keys() else "",
            intent_headline=row["intent_headline"],
            summary=row["summary"],
            is_urgent=bool(row["is_urgent"]),
            is_spam=bool(row["is_spam"]),
            started_at=row["started_at"],
            ended_at=row["ended_at"],
            duration_seconds=row["duration_seconds"],
            turns=turns,
        )
