from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DB_PATH = Path("data/gb200_platform.db")


def get_conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS diagnoses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                archive_name TEXT NOT NULL,
                diagnostic_artifacts_json TEXT NOT NULL DEFAULT '{}',
                rack_node TEXT DEFAULT '',
                severity TEXT NOT NULL,
                primary_subsystem TEXT NOT NULL,
                executive_summary TEXT NOT NULL,
                root_cause_hypothesis TEXT NOT NULL,
                affected_components_json TEXT NOT NULL,
                evidences_json TEXT NOT NULL,
                l1_steps_json TEXT NOT NULL,
                l2_notes TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS forum_threads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                author TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'OPEN',
                diagnosis_id INTEGER NULL,
                body TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (diagnosis_id) REFERENCES diagnoses(id)
            );

            CREATE TABLE IF NOT EXISTS forum_replies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                thread_id INTEGER NOT NULL,
                author TEXT NOT NULL,
                role_tag TEXT DEFAULT 'Engineer',
                body TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (thread_id) REFERENCES forum_threads(id)
            );
            """
        )
        diagnosis_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(diagnoses)")
        }
        if "diagnostic_artifacts_json" not in diagnosis_columns:
            conn.execute(
                "ALTER TABLE diagnoses ADD COLUMN diagnostic_artifacts_json TEXT NOT NULL DEFAULT '{}'"
            )
        cur = conn.execute("SELECT COUNT(*) AS c FROM forum_threads")
        if cur.fetchone()["c"] == 0:
            now = datetime.now(timezone.utc).isoformat()
            conn.execute(
                """
                INSERT INTO forum_threads (title, category, author, status, diagnosis_id, body, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "[SOP & Diskusi] Penanganan NVLink Down & Xid 74 pada Compute Tray GB200",
                    "NVLINK_FABRIC",
                    "NOC Lead",
                    "RESOLVED",
                    None,
                    "Gunakan thread ini untuk berbagi temuan lapangan saat muncul Xid 74 atau PCIe AER Fatal pada compute tray GB200. Pastikan sebelum reset tray, arsip diagnostik .tar.gz sudah diunggah ke tab Analisa Diagnosa agar terekam riwayatnya.",
                    now,
                ),
            )
            tid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
            conn.execute(
                """
                INSERT INTO forum_replies (thread_id, author, role_tag, body, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    tid,
                    "L1 On-Site Engineer",
                    "L1 On-Site",
                    "Siap, untuk kasus kemarin setelah re-seat cartridge dan cek telemetry NVSwitch port 12, link kembali up dan stabil.",
                    now,
                ),
            )


def save_diagnosis(report_dict: dict[str, Any], rack_node: str = "") -> int:
    init_db()
    now = datetime.now(timezone.utc).isoformat()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO diagnoses (
                archive_name, diagnostic_artifacts_json, rack_node, severity, primary_subsystem,
                executive_summary, root_cause_hypothesis,
                affected_components_json, evidences_json, l1_steps_json,
                l2_notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                report_dict["archive_name"],
                json.dumps(report_dict.get("diagnostic_artifacts", {}), ensure_ascii=False),
                rack_node,
                report_dict["severity"],
                report_dict["primary_subsystem"],
                report_dict["executive_summary"],
                report_dict["root_cause_hypothesis"],
                json.dumps(report_dict.get("affected_components", []), ensure_ascii=False),
                json.dumps(report_dict.get("evidences", []), ensure_ascii=False),
                json.dumps(report_dict.get("l1_verification_steps", []), ensure_ascii=False),
                report_dict.get("l2_escalation_notes", ""),
                now,
            ),
        )
        return int(cur.lastrowid)


def list_diagnoses(limit: int = 50) -> list[dict[str, Any]]:
    init_db()
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM diagnoses ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    result = []
    for r in rows:
        item = dict(r)
        item["affected_components"] = json.loads(item.pop("affected_components_json"))
        item["diagnostic_artifacts"] = json.loads(item.pop("diagnostic_artifacts_json", "{}"))
        item["evidences"] = json.loads(item.pop("evidences_json"))
        item["l1_verification_steps"] = json.loads(item.pop("l1_steps_json"))
        result.append(item)
    return result


def get_diagnosis(diag_id: int) -> dict[str, Any] | None:
    init_db()
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM diagnoses WHERE id = ?", (diag_id,)).fetchone()
    if not r:
        return None
    item = dict(r)
    item["affected_components"] = json.loads(item.pop("affected_components_json"))
    item["diagnostic_artifacts"] = json.loads(item.pop("diagnostic_artifacts_json", "{}"))
    item["evidences"] = json.loads(item.pop("evidences_json"))
    item["l1_verification_steps"] = json.loads(item.pop("l1_steps_json"))
    return item


def list_threads(category: str | None = None, search: str | None = None) -> list[dict[str, Any]]:
    init_db()
    query = """
        SELECT t.*,
               d.archive_name AS linked_archive,
               d.severity AS linked_severity,
               (SELECT COUNT(*) FROM forum_replies r WHERE r.thread_id = t.id) AS reply_count
        FROM forum_threads t
        LEFT JOIN diagnoses d ON t.diagnosis_id = d.id
        WHERE 1=1
    """
    params: list[Any] = []
    if category and category != "ALL":
        query += " AND t.category = ?"
        params.append(category)
    if search:
        query += " AND (t.title LIKE ? OR t.body LIKE ? OR t.author LIKE ?)"
        like = f"%{search}%"
        params.extend([like, like, like])
    query += " ORDER BY t.id DESC"

    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(r) for r in rows]


def get_thread_detail(thread_id: int) -> dict[str, Any] | None:
    init_db()
    with get_conn() as conn:
        t = conn.execute(
            """
            SELECT t.*,
                   d.archive_name AS linked_archive,
                   d.severity AS linked_severity,
                   d.primary_subsystem AS linked_subsystem,
                   d.executive_summary AS linked_summary
            FROM forum_threads t
            LEFT JOIN diagnoses d ON t.diagnosis_id = d.id
            WHERE t.id = ?
            """,
            (thread_id,),
        ).fetchone()
        if not t:
            return None
        replies = conn.execute(
            "SELECT * FROM forum_replies WHERE thread_id = ? ORDER BY id ASC",
            (thread_id,),
        ).fetchall()
    data = dict(t)
    data["replies"] = [dict(r) for r in replies]
    return data


def create_thread(
    title: str,
    category: str,
    author: str,
    body: str,
    diagnosis_id: int | None = None,
) -> int:
    init_db()
    now = datetime.now(timezone.utc).isoformat()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO forum_threads (title, category, author, status, diagnosis_id, body, created_at)
            VALUES (?, ?, ?, 'OPEN', ?, ?, ?)
            """,
            (title, category, author or "Engineer", diagnosis_id, body, now),
        )
        return int(cur.lastrowid)


def add_reply(thread_id: int, author: str, role_tag: str, body: str) -> int:
    init_db()
    now = datetime.now(timezone.utc).isoformat()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO forum_replies (thread_id, author, role_tag, body, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (thread_id, author or "Engineer", role_tag or "Engineer", body, now),
        )
        return int(cur.lastrowid)


def update_thread_status(thread_id: int, status: str) -> None:
    init_db()
    with get_conn() as conn:
        conn.execute(
            "UPDATE forum_threads SET status = ? WHERE id = ?",
            (status, thread_id),
        )
