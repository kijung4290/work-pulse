"""
워크펄스(WorkPulse) · 로컬 SQLite 저장소
- activity_sessions: 연속 활동 세션 병합 저장 (일별·기간별 빠른 조회)
- custom_rules: 사용자 정의 업무 카테고리 분류 규칙
- mail_logs: 예약/수동 메일 보고서 발송 이력 및 중복 발송 방지 키
"""

from __future__ import annotations

import csv
import io
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import get_db_path


class ActivityStore:
    def __init__(self, db_path: Optional[Path] = None) -> None:
        self._db_path = db_path
        self._lock = threading.RLock()
        self._init_db()

    @property
    def db_path(self) -> Path:
        return self._db_path or get_db_path()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS activity_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date_str TEXT NOT NULL,
                    start_ts REAL NOT NULL,
                    end_ts REAL NOT NULL,
                    duration_sec INTEGER NOT NULL,
                    app_name TEXT NOT NULL,
                    app_display TEXT NOT NULL,
                    window_title TEXT NOT NULL,
                    work_item TEXT NOT NULL,
                    category TEXT NOT NULL,
                    is_idle INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_sessions_date ON activity_sessions(date_str);
                CREATE INDEX IF NOT EXISTS idx_sessions_start ON activity_sessions(start_ts);

                CREATE TABLE IF NOT EXISTS custom_rules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    match_type TEXT NOT NULL,       -- app | title
                    pattern TEXT NOT NULL,
                    category TEXT NOT NULL,
                    label TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS mail_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    sent_at TEXT NOT NULL,
                    slot_key TEXT NOT NULL DEFAULT '',
                    scope TEXT NOT NULL,
                    date_range TEXT NOT NULL,
                    recipients TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    status TEXT NOT NULL,           -- sent | failed | skipped
                    error_message TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_mail_slot ON mail_logs(slot_key);
                """
            )

    def record_sample(
        self,
        *,
        ts: float,
        duration_sec: int,
        app_name: str,
        app_display: str,
        window_title: str,
        work_item: str,
        category: str,
        is_idle: bool = False,
        merge_gap_sec: int = 15,
    ) -> int:
        """
        직전 세션과 동일한 날짜·앱·작업 항목·유휴 상태이고 시간 간격이 merge_gap_sec 이내면 병합,
        아니면 새 세션으로 저장한다.
        """
        dt = datetime.fromtimestamp(ts)
        date_str = dt.strftime("%Y-%m-%d")
        end_ts = ts + max(1, int(duration_sec))
        idle_int = 1 if is_idle else 0

        with self._lock, self._connect() as conn:
            last = conn.execute(
                """
                SELECT id, date_str, start_ts, end_ts, duration_sec,
                       app_name, window_title, work_item, category, is_idle
                FROM activity_sessions
                ORDER BY id DESC
                LIMIT 1
                """
            ).fetchone()

            if (
                last is not None
                and last["date_str"] == date_str
                and last["app_name"] == app_name
                and last["work_item"] == work_item
                and last["category"] == category
                and last["is_idle"] == idle_int
                and (ts - float(last["end_ts"])) <= merge_gap_sec
                and (ts - float(last["end_ts"])) >= -5
            ):
                new_end = max(float(last["end_ts"]), end_ts)
                new_dur = int(last["duration_sec"]) + max(1, int(duration_sec))
                conn.execute(
                    """
                    UPDATE activity_sessions
                    SET end_ts = ?, duration_sec = ?, window_title = ?
                    WHERE id = ?
                    """,
                    (new_end, new_dur, window_title or last["window_title"], last["id"]),
                )
                return int(last["id"])

            cur = conn.execute(
                """
                INSERT INTO activity_sessions (
                    date_str, start_ts, end_ts, duration_sec,
                    app_name, app_display, window_title, work_item, category, is_idle
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    date_str,
                    ts,
                    end_ts,
                    max(1, int(duration_sec)),
                    app_name,
                    app_display,
                    window_title,
                    work_item,
                    category,
                    idle_int,
                ),
            )
            return int(cur.lastrowid)

    def get_sessions(
        self,
        start_date: str,
        end_date: Optional[str] = None,
        include_idle: bool = True,
    ) -> List[Dict[str, Any]]:
        end_d = end_date or start_date
        with self._lock, self._connect() as conn:
            sql = """
                SELECT id, date_str, start_ts, end_ts, duration_sec,
                       app_name, app_display, window_title, work_item, category, is_idle
                FROM activity_sessions
                WHERE date_str >= ? AND date_str <= ?
            """
            params: List[Any] = [start_date, end_d]
            if not include_idle:
                sql += " AND is_idle = 0"
            sql += " ORDER BY start_ts ASC"
            rows = conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def get_available_dates(self, limit: int = 90) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT date_str,
                       SUM(CASE WHEN is_idle = 0 THEN duration_sec ELSE 0 END) AS active_sec,
                       SUM(CASE WHEN is_idle = 1 THEN duration_sec ELSE 0 END) AS idle_sec,
                       COUNT(*) AS session_count
                FROM activity_sessions
                GROUP BY date_str
                ORDER BY date_str DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def clear_date(self, date_str: str) -> int:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM activity_sessions WHERE date_str = ?", (date_str,))
            return cur.rowcount

    def export_csv(self, start_date: str, end_date: Optional[str] = None) -> str:
        sessions = self.get_sessions(start_date, end_date, include_idle=True)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "날짜", "시작 시각", "종료 시각", "소요(초)", "프로그램", "실행파일",
            "업무 분류", "주요 작업", "창 제목", "상태",
        ])
        for s in sessions:
            st = datetime.fromtimestamp(s["start_ts"]).strftime("%H:%M:%S")
            et = datetime.fromtimestamp(s["end_ts"]).strftime("%H:%M:%S")
            writer.writerow([
                s["date_str"],
                st,
                et,
                s["duration_sec"],
                s["app_display"],
                s["app_name"],
                s["category"],
                s["work_item"],
                s["window_title"],
                "자리 비움" if s["is_idle"] else "작업",
            ])
        return "\ufeff" + buf.getvalue()

    # --- 사용자 정의 분류 규칙 ---

    def list_custom_rules(self) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, match_type, pattern, category, label, created_at FROM custom_rules ORDER BY id DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def add_custom_rule(self, match_type: str, pattern: str, category: str, label: str = "") -> Dict[str, Any]:
        mtype = "app" if match_type == "app" else "title"
        pat = pattern.strip()
        if not pat:
            raise ValueError("매칭할 프로그램명 또는 키워드를 입력해 주세요.")
        cat = category.strip()
        if not cat:
            raise ValueError("업무 카테고리를 선택해 주세요.")
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO custom_rules (match_type, pattern, category, label, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (mtype, pat, cat, label.strip(), now),
            )
            rule_id = int(cur.lastrowid)
            # 기존 기록도 즉시 재분류 반영
            if mtype == "app":
                conn.execute(
                    "UPDATE activity_sessions SET category = ? WHERE LOWER(app_name) = LOWER(?) AND is_idle = 0",
                    (cat, pat),
                )
            else:
                conn.execute(
                    "UPDATE activity_sessions SET category = ? WHERE LOWER(window_title) LIKE ? AND is_idle = 0",
                    (cat, f"%{pat.lower()}%"),
                )
            row = conn.execute(
                "SELECT id, match_type, pattern, category, label, created_at FROM custom_rules WHERE id = ?",
                (rule_id,),
            ).fetchone()
            return dict(row)

    def delete_custom_rule(self, rule_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM custom_rules WHERE id = ?", (rule_id,))
            return cur.rowcount > 0

    # --- 메일 발송 이력 ---

    def add_mail_log(
        self,
        *,
        slot_key: str,
        scope: str,
        date_range: str,
        recipients: str,
        subject: str,
        status: str,
        error_message: str = "",
    ) -> int:
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO mail_logs (sent_at, slot_key, scope, date_range, recipients, subject, status, error_message)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (now, slot_key, scope, date_range, recipients, subject, status, error_message),
            )
            return int(cur.lastrowid)

    def has_sent_slot(self, slot_key: str) -> bool:
        if not slot_key:
            return False
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM mail_logs WHERE slot_key = ? AND status IN ('sent', 'skipped') LIMIT 1",
                (slot_key,),
            ).fetchone()
            return row is not None

    def list_mail_logs(self, limit: int = 30) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, sent_at, slot_key, scope, date_range, recipients, subject, status, error_message
                FROM mail_logs
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]


STORE = ActivityStore()
