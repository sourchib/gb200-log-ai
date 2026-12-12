"""SQLite persistence for diagnosis history and generated GB200 log bundles."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import List, Optional

from app.config import settings
from app.models import DiagnosisHistoryItem, DiagnosisResult


class TriageStorage:
    def __init__(self, data_dir: Optional[Path] = None) -> None:
        self.data_dir = (data_dir or settings.data_dir).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.generated_dir = self.data_dir / "generated"
        self.generated_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "triage_history.db"
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS diagnoses (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    rack_identity TEXT NOT NULL,
                    overall_severity TEXT NOT NULL,
                    categories_json TEXT NOT NULL,
                    xid_codes_json TEXT NOT NULL,
                    file_count INTEGER NOT NULL,
                    ai_mode TEXT NOT NULL,
                    executive_summary_short TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def save_diagnosis(self, result: DiagnosisResult) -> None:
        xid_codes = sorted({ev.code for ev in result.xid_events})
        clean_summary = (result.executive_summary or "").replace("**", "").replace("`", "")
        short_summary = clean_summary.strip().replace("\n", " ")[:180]
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO diagnoses (
                    id, created_at, rack_identity, overall_severity,
                    categories_json, xid_codes_json, file_count, ai_mode,
                    executive_summary_short, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    result.id,
                    result.created_at,
                    result.rack_identity,
                    result.overall_severity,
                    json.dumps(result.categories),
                    json.dumps(xid_codes),
                    len(result.files),
                    result.ai_mode,
                    short_summary,
                    result.model_dump_json(),
                ),
            )
            conn.commit()

    def list_history(self, limit: int = 50) -> List[DiagnosisHistoryItem]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, created_at, rack_identity, overall_severity,
                       categories_json, xid_codes_json, file_count, ai_mode,
                       executive_summary_short
                FROM diagnoses
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

        items: List[DiagnosisHistoryItem] = []
        for r in rows:
            items.append(
                DiagnosisHistoryItem(
                    id=r["id"],
                    created_at=r["created_at"],
                    rack_identity=r["rack_identity"],
                    overall_severity=r["overall_severity"],
                    categories=json.loads(r["categories_json"]),
                    xid_codes=json.loads(r["xid_codes_json"]),
                    file_count=r["file_count"],
                    ai_mode=r["ai_mode"],
                    executive_summary_short=r["executive_summary_short"],
                )
            )
        return items

    def get_diagnosis(self, diag_id: str) -> Optional[DiagnosisResult]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM diagnoses WHERE id = ?",
                (diag_id,),
            ).fetchone()
        if not row:
            return None
        return DiagnosisResult.model_validate_json(row["payload_json"])

    def delete_diagnosis(self, diag_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM diagnoses WHERE id = ?", (diag_id,))
            conn.commit()
            return cur.rowcount > 0

    def clear_all_diagnoses(self) -> int:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM diagnoses")
            conn.commit()
            return cur.rowcount

    def save_generated_bundle(self, filename: str, data: bytes) -> Path:
        safe_name = "".join(c if c.isalnum() or c in "._-" else "_" for c in filename)
        target = (self.generated_dir / safe_name).resolve()
        if self.generated_dir not in target.parents:
            raise ValueError("Invalid generated bundle filename")
        target.write_bytes(data)
        return target


storage = TriageStorage()
