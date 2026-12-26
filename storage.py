"""
워크펄스(WorkPulse) · 로컬 SQLite 저장소 (v1.3.0)
- activity_sessions: 연속 활동 세션 병합 저장 (active_input_sec 포함, 자동 마이그레이션)
- daily_reflections: 오늘의 한 줄 회고 · 내일 먼저 할 일(완료 체크 포함) · 오프라인 업무(회의/상담 등) 기록
- custom_rules: 사용자 정의 업무 카테고리 분류 규칙
- custom_categories: 사용자 추가 업무 카테고리
- project_tags: 키워드 기반 #프로젝트 태그 규칙
- focus_sessions: 집중 세션(딥워크/포모도로) 기록
- mail_logs: 예약/수동 메일 보고서 발송 이력 및 중복 발송 방지 키
"""

from __future__ import annotations

import calendar
import csv
import io
import json
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import zipfile
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from config import SETTINGS, get_db_path, get_settings_path


class ActivityStore:
    def __init__(self, db_path: Optional[Path] = None) -> None:
        self._db_path = db_path
        self._lock = threading.RLock()
        self._rules_cache: Optional[Tuple[str, List[Dict[str, Any]]]] = None
        self._cats_cache: Optional[Tuple[str, List[Dict[str, Any]]]] = None
        self._init_db()

    def _invalidate_config_caches(self) -> None:
        with self._lock:
            self._rules_cache = None
            self._cats_cache = None

    @property
    def db_path(self) -> Path:
        return self._db_path or get_db_path()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        self._invalidate_config_caches()
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS activity_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date_str TEXT NOT NULL,
                    start_ts REAL NOT NULL,
                    end_ts REAL NOT NULL,
                    duration_sec INTEGER NOT NULL,
                    active_input_sec INTEGER NOT NULL DEFAULT 0,
                    app_name TEXT NOT NULL,
                    app_display TEXT NOT NULL,
                    window_title TEXT NOT NULL,
                    work_item TEXT NOT NULL,
                    category TEXT NOT NULL,
                    is_idle INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_sessions_date ON activity_sessions(date_str);
                CREATE INDEX IF NOT EXISTS idx_sessions_start ON activity_sessions(start_ts);

                CREATE TABLE IF NOT EXISTS daily_reflections (
                    date_str TEXT PRIMARY KEY,
                    mood INTEGER NOT NULL DEFAULT 0,
                    done_well TEXT NOT NULL DEFAULT '',
                    tomorrow_first TEXT NOT NULL DEFAULT '',
                    tomorrow_first_done INTEGER NOT NULL DEFAULT 0,
                    offline_activities TEXT NOT NULL DEFAULT '[]',
                    updated_at TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS custom_rules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    match_type TEXT NOT NULL,       -- app | title
                    pattern TEXT NOT NULL,
                    category TEXT NOT NULL,
                    label TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS custom_categories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    color TEXT NOT NULL DEFAULT '#2563EB',
                    description TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS project_tags (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tag_name TEXT NOT NULL,
                    match_type TEXT NOT NULL DEFAULT 'title',  -- title | app
                    pattern TEXT NOT NULL,
                    color TEXT NOT NULL DEFAULT '#4F46E5',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS focus_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date_str TEXT NOT NULL,
                    label TEXT NOT NULL DEFAULT '',
                    planned_min INTEGER NOT NULL,
                    actual_sec INTEGER NOT NULL,
                    distractions INTEGER NOT NULL DEFAULT 0,
                    completed INTEGER NOT NULL DEFAULT 0,
                    started_at TEXT NOT NULL,
                    ended_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_focus_date ON focus_sessions(date_str);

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

                CREATE TABLE IF NOT EXISTS app_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL DEFAULT ''
                );
                """
            )
            # v1.0.0 DB 자동 마이그레이션: active_input_sec 컬럼 누락 시 추가
            cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(activity_sessions)").fetchall()
            }
            if "active_input_sec" not in cols:
                conn.execute(
                    "ALTER TABLE activity_sessions ADD COLUMN active_input_sec INTEGER NOT NULL DEFAULT 0"
                )
            # v1.3.0 DB 자동 마이그레이션: tomorrow_first_done 컬럼 누락 시 추가
            ref_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(daily_reflections)").fetchall()
            }
            if "tomorrow_first_done" not in ref_cols:
                conn.execute(
                    "ALTER TABLE daily_reflections ADD COLUMN tomorrow_first_done INTEGER NOT NULL DEFAULT 0"
                )
            # v1.4.0 DB 자동 마이그레이션: today_tasks(오늘 핵심 할 일 체크리스트) 컬럼 누락 시 추가
            if "today_tasks" not in ref_cols:
                conn.execute(
                    "ALTER TABLE daily_reflections ADD COLUMN today_tasks TEXT NOT NULL DEFAULT '[]'"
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
        active_input_sec: Optional[int] = None,
        merge_gap_sec: int = 15,
    ) -> int:
        dur = max(1, int(duration_sec))
        idle_int = 1 if is_idle else 0
        if active_input_sec is None:
            total_input_sec = 0 if is_idle else dur
        else:
            total_input_sec = 0 if is_idle else max(0, min(dur, int(active_input_sec)))

        # 자정(00:00:00) 경계를 넘는 세션은 날짜별(date_str)로 자동 분할 기록
        slices: List[Tuple[str, float, int]] = []
        cursor_ts = float(ts)
        remaining = dur
        while remaining > 0:
            cur_dt = datetime.fromtimestamp(cursor_ts)
            date_str = cur_dt.strftime("%Y-%m-%d")
            next_midnight = (cur_dt.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)).timestamp()
            sec_to_midnight = max(1, int(round(next_midnight - cursor_ts)))
            chunk_dur = min(remaining, sec_to_midnight)
            slices.append((date_str, cursor_ts, chunk_dur))
            cursor_ts += chunk_dur
            remaining -= chunk_dur

        # active_input_sec를 분할 비율에 따라 오차 없이 배분
        input_allocs: List[int] = []
        if total_input_sec <= 0:
            input_allocs = [0] * len(slices)
        elif len(slices) == 1:
            input_allocs = [total_input_sec]
        else:
            rem_in = total_input_sec
            for i, (_, _, c_dur) in enumerate(slices):
                if i == len(slices) - 1:
                    alloc = max(0, min(c_dur, rem_in))
                else:
                    alloc = max(0, min(c_dur, int(round(total_input_sec * (c_dur / dur)))))
                input_allocs.append(alloc)
                rem_in -= alloc

        last_row_id = 0
        with self._lock, self._connect() as conn:
            for (date_str, chunk_ts, chunk_dur), chunk_in in zip(slices, input_allocs):
                chunk_end = chunk_ts + chunk_dur
                last = conn.execute(
                    """
                    SELECT id, date_str, start_ts, end_ts, duration_sec, active_input_sec,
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
                    and (chunk_ts - float(last["end_ts"])) <= merge_gap_sec
                    and (chunk_ts - float(last["end_ts"])) >= -5
                ):
                    new_end = max(float(last["end_ts"]), chunk_end)
                    new_dur = int(last["duration_sec"]) + chunk_dur
                    new_input = int(last["active_input_sec"] or 0) + chunk_in
                    conn.execute(
                        """
                        UPDATE activity_sessions
                        SET end_ts = ?, duration_sec = ?, active_input_sec = ?, window_title = ?
                        WHERE id = ?
                        """,
                        (new_end, new_dur, new_input, window_title or last["window_title"], last["id"]),
                    )
                    last_row_id = int(last["id"])
                    continue

                cur = conn.execute(
                    """
                    INSERT INTO activity_sessions (
                        date_str, start_ts, end_ts, duration_sec, active_input_sec,
                        app_name, app_display, window_title, work_item, category, is_idle
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        date_str,
                        chunk_ts,
                        chunk_end,
                        chunk_dur,
                        chunk_in,
                        app_name,
                        app_display,
                        window_title,
                        work_item,
                        category,
                        idle_int,
                    ),
                )
                last_row_id = int(cur.lastrowid)
        return last_row_id

    def get_sessions(
        self,
        start_date: str,
        end_date: Optional[str] = None,
        include_idle: bool = True,
    ) -> List[Dict[str, Any]]:
        end_d = end_date or start_date
        with self._lock, self._connect() as conn:
            sql = """
                SELECT id, date_str, start_ts, end_ts, duration_sec, active_input_sec,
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

    def delete_session(self, session_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM activity_sessions WHERE id = ?", (int(session_id),))
            return cur.rowcount > 0

    def delete_sessions_batch(self, session_ids: List[int]) -> int:
        ids = [int(i) for i in (session_ids or []) if str(i).isdigit()]
        if not ids:
            return 0
        placeholders = ",".join("?" for _ in ids)
        with self._lock, self._connect() as conn:
            cur = conn.execute(f"DELETE FROM activity_sessions WHERE id IN ({placeholders})", ids)
            return cur.rowcount

    def update_sessions_category_batch(self, session_ids: List[int], category: str) -> int:
        ids = [int(i) for i in (session_ids or []) if str(i).isdigit()]
        cat = (category or "").strip()
        if not ids or not cat:
            return 0
        placeholders = ",".join("?" for _ in ids)
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                f"UPDATE activity_sessions SET category = ? WHERE id IN ({placeholders}) AND is_idle = 0",
                [cat, *ids],
            )
            return cur.rowcount

    def clear_date(self, date_str: str) -> int:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM activity_sessions WHERE date_str = ?", (date_str,))
            return cur.rowcount

    def prune_old_titles(self, retention_days: int) -> int:
        """보관 주기가 지난 기록의 상세 창 제목만 익명화하고 시간·유형 통계는 유지한다."""
        days = int(retention_days or 0)
        if days <= 0:
            return 0
        cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE activity_sessions
                SET window_title = '', work_item = '[보관 기간 경과 기록]'
                WHERE date_str < ? AND is_idle = 0
                  AND (window_title != '' OR work_item != '[보관 기간 경과 기록]')
                """,
                (cutoff,),
            )
            return cur.rowcount

    @staticmethod
    def _safe_csv_cell(val: Any) -> Any:
        if isinstance(val, str) and val and val[0] in ("=", "+", "-", "@", "\t", "\r"):
            return "'" + val
        return val

    def export_csv(self, start_date: str, end_date: Optional[str] = None) -> str:
        sessions = self.get_sessions(start_date, end_date, include_idle=True)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "날짜", "시작 시각", "종료 시각", "소요(초)", "적극편집(초)", "프로그램", "실행파일",
            "업무 분류", "주요 작업", "창 제목", "구분",
        ])
        for s in sessions:
            st = datetime.fromtimestamp(s["start_ts"]).strftime("%H:%M:%S")
            et = datetime.fromtimestamp(s["end_ts"]).strftime("%H:%M:%S")
            writer.writerow([
                s["date_str"],
                st,
                et,
                s["duration_sec"],
                s.get("active_input_sec", 0),
                self._safe_csv_cell(s["app_display"]),
                self._safe_csv_cell(s["app_name"]),
                self._safe_csv_cell(s["category"]),
                self._safe_csv_cell(s["work_item"]),
                self._safe_csv_cell(s["window_title"]),
                "휴식·오프라인" if s["is_idle"] else "PC 작업",
            ])
        return "\ufeff" + buf.getvalue()

    # --- 오늘의 셀프 회고 & 오프라인 업무 기록 & 아침 브리핑 ---

    def _clean_tasks(self, tasks: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
        cleaned: List[Dict[str, Any]] = []
        for idx, item in enumerate(tasks or []):
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").strip()[:140]
            if not text:
                continue
            tid = str(item.get("id") or f"t{idx + 1}_{int(time.time() * 1000) % 100000}")[:32]
            cleaned.append({
                "id": tid,
                "text": text,
                "done": bool(item.get("done", False)),
            })
            if len(cleaned) >= 15:
                break
        return cleaned

    def _decode_reflection(self, date_str: str, row: Optional[sqlite3.Row]) -> Dict[str, Any]:
        if row is None:
            return {
                "date_str": date_str,
                "mood": 0,
                "done_well": "",
                "tomorrow_first": "",
                "tomorrow_first_done": False,
                "offline_activities": [],
                "today_tasks": [],
                "updated_at": "",
            }
        try:
            offline = json.loads(row["offline_activities"] or "[]")
            if not isinstance(offline, list):
                offline = []
        except Exception:
            offline = []
        try:
            raw_tasks = row["today_tasks"] if "today_tasks" in row.keys() else "[]"
            tasks = json.loads(raw_tasks or "[]")
            if not isinstance(tasks, list):
                tasks = []
        except Exception:
            tasks = []
        done_val = row["tomorrow_first_done"] if "tomorrow_first_done" in row.keys() else 0
        return {
            "date_str": row["date_str"],
            "mood": int(row["mood"] or 0),
            "done_well": str(row["done_well"] or ""),
            "tomorrow_first": str(row["tomorrow_first"] or ""),
            "tomorrow_first_done": bool(done_val),
            "offline_activities": offline,
            "today_tasks": tasks,
            "updated_at": str(row["updated_at"] or ""),
        }

    def get_reflection(self, date_str: str) -> Dict[str, Any]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT date_str, mood, done_well, tomorrow_first, tomorrow_first_done,
                       offline_activities, today_tasks, updated_at
                FROM daily_reflections
                WHERE date_str = ?
                """,
                (date_str,),
            ).fetchone()
            return self._decode_reflection(date_str, row)

    def get_reflections_range(self, start_date: str, end_date: str) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT date_str, mood, done_well, tomorrow_first, tomorrow_first_done,
                       offline_activities, today_tasks, updated_at
                FROM daily_reflections
                WHERE date_str >= ? AND date_str <= ?
                ORDER BY date_str DESC
                """,
                (start_date, end_date),
            ).fetchall()
            return [self._decode_reflection(r["date_str"], r) for r in rows]

    def get_latest_morning_brief(self, target_date: str, lookback_days: int = 7) -> Optional[Dict[str, Any]]:
        """target_date 이전 최근 7일 내 적어둔 '내일 먼저 할 일' 중 가장 최신 항목을 조회."""
        try:
            dt = datetime.strptime(target_date, "%Y-%m-%d")
        except ValueError:
            return None
        min_date = (dt - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT date_str, tomorrow_first, tomorrow_first_done
                FROM daily_reflections
                WHERE date_str < ? AND date_str >= ? AND TRIM(tomorrow_first) != ''
                ORDER BY date_str DESC
                LIMIT 1
                """,
                (target_date, min_date),
            ).fetchone()
            if row is None:
                return None
            return {
                "source_date": row["date_str"],
                "text": str(row["tomorrow_first"] or "").strip(),
                "done": bool(row["tomorrow_first_done"]),
            }

    def set_tomorrow_first_done(self, source_date: str, done: bool) -> Dict[str, Any]:
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE daily_reflections
                SET tomorrow_first_done = ?, updated_at = ?
                WHERE date_str = ?
                """,
                (1 if done else 0, now, source_date),
            )
        return self.get_reflection(source_date)

    def save_reflection(
        self,
        *,
        date_str: str,
        mood: int = 0,
        done_well: str = "",
        tomorrow_first: str = "",
        offline_activities: Optional[List[Dict[str, Any]]] = None,
        tomorrow_first_done: Optional[bool] = None,
        today_tasks: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        mood_val = max(0, min(5, int(mood or 0)))
        clean_offline: List[Dict[str, Any]] = []
        for item in offline_activities or []:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()[:100]
            kind = str(item.get("kind") or "오프라인 업무").strip()[:30]
            minutes = max(1, min(720, int(item.get("minutes") or 0)))
            if title and minutes > 0:
                clean_offline.append({"kind": kind, "title": title, "minutes": minutes})

        now = time.strftime("%Y-%m-%d %H:%M:%S")
        with self._lock, self._connect() as conn:
            existing = conn.execute(
                "SELECT tomorrow_first, tomorrow_first_done, today_tasks FROM daily_reflections WHERE date_str = ?",
                (date_str,),
            ).fetchone()
            tf_clean = str(tomorrow_first or "").strip()[:800]
            if tomorrow_first_done is not None:
                done_int = 1 if tomorrow_first_done else 0
            elif existing is not None and existing["tomorrow_first"] == tf_clean:
                done_int = int(existing["tomorrow_first_done"] or 0)
            else:
                done_int = 0

            if today_tasks is not None:
                tasks_json = json.dumps(self._clean_tasks(today_tasks), ensure_ascii=False)
            elif existing is not None and existing["today_tasks"]:
                tasks_json = str(existing["today_tasks"])
            else:
                tasks_json = "[]"

            conn.execute(
                """
                INSERT INTO daily_reflections (
                    date_str, mood, done_well, tomorrow_first, tomorrow_first_done,
                    offline_activities, today_tasks, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(date_str) DO UPDATE SET
                    mood = excluded.mood,
                    done_well = excluded.done_well,
                    tomorrow_first = excluded.tomorrow_first,
                    tomorrow_first_done = excluded.tomorrow_first_done,
                    offline_activities = excluded.offline_activities,
                    today_tasks = excluded.today_tasks,
                    updated_at = excluded.updated_at
                """,
                (
                    date_str,
                    mood_val,
                    str(done_well or "").strip()[:1500],
                    tf_clean,
                    done_int,
                    json.dumps(clean_offline, ensure_ascii=False),
                    tasks_json,
                    now,
                ),
            )
        return self.get_reflection(date_str)

    def save_today_tasks(self, date_str: str, tasks: List[Dict[str, Any]]) -> Dict[str, Any]:
        """다른 회고 필드는 유지하면서 해당 날짜의 오늘 할 일 체크리스트만 즉시 저장."""
        ref = self.get_reflection(date_str)
        return self.save_reflection(
            date_str=date_str,
            mood=ref.get("mood", 0),
            done_well=ref.get("done_well", ""),
            tomorrow_first=ref.get("tomorrow_first", ""),
            offline_activities=ref.get("offline_activities", []),
            tomorrow_first_done=ref.get("tomorrow_first_done", False),
            today_tasks=tasks,
        )

    def get_pending_carryover_tasks(self, target_date: str, lookback_days: int = 7) -> Optional[Dict[str, Any]]:
        """target_date 이전 최근 7일 내 미완료(done=False) 할 일이 있는 가장 최근 날짜 항목을 조회."""
        try:
            dt = datetime.strptime(target_date, "%Y-%m-%d")
        except ValueError:
            return None
        min_date = (dt - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
        today_ref = self.get_reflection(target_date)
        existing_texts = {str(t.get("text") or "").strip() for t in (today_ref.get("today_tasks") or [])}

        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT date_str, today_tasks
                FROM daily_reflections
                WHERE date_str < ? AND date_str >= ? AND today_tasks != '[]' AND today_tasks != ''
                ORDER BY date_str DESC
                LIMIT 7
                """,
                (target_date, min_date),
            ).fetchall()
            for r in rows:
                try:
                    tlist = json.loads(r["today_tasks"] or "[]")
                except Exception:
                    continue
                pending = [
                    t for t in tlist
                    if isinstance(t, dict)
                    and not t.get("done")
                    and str(t.get("text") or "").strip()
                    and str(t.get("text") or "").strip() not in existing_texts
                ]
                if pending:
                    return {
                        "source_date": r["date_str"],
                        "count": len(pending),
                        "tasks": pending[:10],
                    }
        return None

    def carryover_tasks(self, target_date: str) -> Dict[str, Any]:
        """어제(또는 직전 작업일)의 미완료 할 일을 오늘 체크리스트로 가져온다."""
        pending_info = self.get_pending_carryover_tasks(target_date)
        if not pending_info or not pending_info.get("tasks"):
            return {"ok": True, "added": 0, "reflection": self.get_reflection(target_date)}
        ref = self.get_reflection(target_date)
        merged = list(ref.get("today_tasks") or [])
        existing_texts = {str(t.get("text") or "").strip() for t in merged}
        added = 0
        for item in pending_info["tasks"]:
            txt = str(item.get("text") or "").strip()
            if txt and txt not in existing_texts and len(merged) < 15:
                merged.append({"id": f"co_{int(time.time() * 1000) % 100000}_{added}", "text": txt, "done": False})
                existing_texts.add(txt)
                added += 1
        saved = self.save_today_tasks(target_date, merged)
        return {"ok": True, "added": added, "source_date": pending_info["source_date"], "reflection": saved}

    def append_offline_activity(
        self,
        date_str: str,
        *,
        kind: str,
        title: str,
        minutes: int,
    ) -> Dict[str, Any]:
        """기존 회고 내용을 보존하면서 오프라인 업무 항목 1건을 추가."""
        ref = self.get_reflection(date_str)
        items = list(ref.get("offline_activities") or [])
        items.append({
            "kind": (kind or "오프라인 업무").strip()[:30],
            "title": (title or "오프라인 업무").strip()[:100],
            "minutes": max(1, min(720, int(minutes or 15))),
        })
        return self.save_reflection(
            date_str=date_str,
            mood=ref.get("mood", 0),
            done_well=ref.get("done_well", ""),
            tomorrow_first=ref.get("tomorrow_first", ""),
            offline_activities=items,
            tomorrow_first_done=ref.get("tomorrow_first_done", False),
            today_tasks=ref.get("today_tasks", []),
        )

    # --- 사용자 정의 분류 규칙 ---

    def list_custom_rules(self) -> List[Dict[str, Any]]:
        db_key = str(self.db_path)
        with self._lock:
            if self._rules_cache is not None and self._rules_cache[0] == db_key:
                return [dict(r) for r in self._rules_cache[1]]
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT id, match_type, pattern, category, label, created_at FROM custom_rules ORDER BY id DESC"
                ).fetchall()
                data = [dict(r) for r in rows]
            self._rules_cache = (db_key, data)
            return [dict(r) for r in data]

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
            self._rules_cache = None
            return dict(row)

    def delete_custom_rule(self, rule_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM custom_rules WHERE id = ?", (rule_id,))
            self._rules_cache = None
            return cur.rowcount > 0

    # --- 사용자 정의 카테고리 ---

    def list_custom_categories(self) -> List[Dict[str, Any]]:
        db_key = str(self.db_path)
        with self._lock:
            if self._cats_cache is not None and self._cats_cache[0] == db_key:
                return [dict(c) for c in self._cats_cache[1]]
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT id, name, color, description, created_at FROM custom_categories ORDER BY id ASC"
                ).fetchall()
                data = [
                    {
                        "id": r["name"],
                        "db_id": r["id"],
                        "name": r["name"],
                        "color": r["color"],
                        "desc": r["description"],
                        "is_custom": True,
                        "created_at": r["created_at"],
                    }
                    for r in rows
                ]
            self._cats_cache = (db_key, data)
            return [dict(c) for c in data]

    def add_custom_category(self, name: str, color: str = "#2563EB", description: str = "") -> Dict[str, Any]:
        clean_name = (name or "").strip()[:30]
        if not clean_name:
            raise ValueError("카테고리 이름을 입력해 주세요.")
        col = (color or "#2563EB").strip()
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", col):
            col = "#2563EB"
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        with self._lock, self._connect() as conn:
            try:
                cur = conn.execute(
                    """
                    INSERT INTO custom_categories (name, color, description, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (clean_name, col, (description or "").strip()[:80], now),
                )
                db_id = int(cur.lastrowid)
            except sqlite3.IntegrityError:
                raise ValueError(f"이미 존재하는 카테고리 이름입니다: {clean_name}")
            self._cats_cache = None
            return {
                "id": clean_name,
                "db_id": db_id,
                "name": clean_name,
                "color": col,
                "desc": (description or "").strip()[:80],
                "is_custom": True,
                "created_at": now,
            }

    def delete_custom_category(self, name: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM custom_categories WHERE name = ?", ((name or "").strip(),))
            self._cats_cache = None
            return cur.rowcount > 0

    # --- 프로젝트 #태그 규칙 ---

    def list_project_tags(self) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, tag_name, match_type, pattern, color, created_at FROM project_tags ORDER BY id DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def add_project_tag(
        self,
        tag_name: str,
        pattern: str,
        match_type: str = "title",
        color: str = "#4F46E5",
    ) -> Dict[str, Any]:
        clean_tag = (tag_name or "").strip().lstrip("#")[:30]
        if not clean_tag:
            raise ValueError("프로젝트 태그 이름을 입력해 주세요 (예: 2026예산).")
        pat = (pattern or "").strip()[:80]
        if not pat:
            raise ValueError("매칭할 키워드 또는 프로그램명을 입력해 주세요.")
        mtype = "app" if match_type == "app" else "title"
        col = (color or "#4F46E5").strip()
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", col):
            col = "#4F46E5"
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO project_tags (tag_name, match_type, pattern, color, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (clean_tag, mtype, pat, col, now),
            )
            tid = int(cur.lastrowid)
            row = conn.execute(
                "SELECT id, tag_name, match_type, pattern, color, created_at FROM project_tags WHERE id = ?",
                (tid,),
            ).fetchone()
            return dict(row)

    def delete_project_tag(self, tag_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM project_tags WHERE id = ?", (int(tag_id),))
            return cur.rowcount > 0

    # --- 집중 세션(딥워크/포모도로) 기록 ---

    def add_focus_session(
        self,
        *,
        date_str: str,
        label: str,
        planned_min: int,
        actual_sec: int,
        distractions: int,
        completed: bool,
        started_at: str,
        ended_at: str,
    ) -> Dict[str, Any]:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO focus_sessions (
                    date_str, label, planned_min, actual_sec, distractions, completed, started_at, ended_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    date_str,
                    (label or "집중 세션").strip()[:100],
                    max(1, int(planned_min)),
                    max(0, int(actual_sec)),
                    max(0, int(distractions)),
                    1 if completed else 0,
                    started_at,
                    ended_at,
                ),
            )
            fid = int(cur.lastrowid)
            row = conn.execute("SELECT * FROM focus_sessions WHERE id = ?", (fid,)).fetchone()
            return dict(row)

    def list_focus_sessions(self, start_date: str, end_date: Optional[str] = None) -> List[Dict[str, Any]]:
        end_d = end_date or start_date
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, date_str, label, planned_min, actual_sec, distractions, completed, started_at, ended_at
                FROM focus_sessions
                WHERE date_str >= ? AND date_str <= ?
                ORDER BY id DESC
                """,
                (start_date, end_d),
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_focus_session(self, session_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM focus_sessions WHERE id = ?", (int(session_id),))
            return cur.rowcount > 0

    # --- 월간 조회용 데이터 번들 ---

    def get_month_bundle(self, year: int, month: int) -> Tuple[str, str, List[Dict[str, Any]], Dict[str, Dict[str, Any]], List[Dict[str, Any]]]:
        last_day = calendar.monthrange(year, month)[1]
        start_d = f"{year:04d}-{month:02d}-01"
        end_d = f"{year:04d}-{month:02d}-{last_day:02d}"
        sessions = self.get_sessions(start_d, end_d, include_idle=True)
        refs = self.get_reflections_range(start_d, end_d)
        ref_map = {r["date_str"]: r for r in refs}
        focus_list = self.list_focus_sessions(start_d, end_d)
        return start_d, end_d, sessions, ref_map, focus_list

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

    # --- 앱 메타 상태 & 전날 마지막 업무(종료 시점 기준) 조회 ---

    def get_meta(self, key: str, default: str = "") -> str:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT value FROM app_meta WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row is not None else default

    def set_meta(self, key: str, value: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO app_meta (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, str(value)),
            )

    def get_last_work_summary(self, target_date: str, lookback_days: int = 14) -> Optional[Dict[str, Any]]:
        """
        target_date 이전 가장 최근 작업일의 '종료된 시점 기준' 마지막 업무와 직전 마무리 작업 목록을 반환.
        """
        try:
            dt = datetime.strptime(target_date, "%Y-%m-%d")
        except ValueError:
            return None
        min_date = (dt - timedelta(days=lookback_days)).strftime("%Y-%m-%d")

        with self._lock, self._connect() as conn:
            day_row = conn.execute(
                """
                SELECT date_str
                FROM activity_sessions
                WHERE date_str < ? AND date_str >= ? AND is_idle = 0
                ORDER BY date_str DESC, end_ts DESC
                LIMIT 1
                """,
                (target_date, min_date),
            ).fetchone()
            if day_row is None:
                return None

            last_date = str(day_row["date_str"])
            rows = conn.execute(
                """
                SELECT id, start_ts, end_ts, duration_sec, app_name, app_display, work_item, category
                FROM activity_sessions
                WHERE date_str = ? AND is_idle = 0
                ORDER BY end_ts DESC
                LIMIT 60
                """,
                (last_date,),
            ).fetchall()
            if not rows:
                return None

            sessions = [dict(r) for r in rows]
            final_end_ts = float(sessions[0]["end_ts"])

            # 종료 직전 10분 이내에 15초 이상 집중한 마지막 작업을 우선 선택(종료 직전 2초짜리 탐색기 스침 방지)
            primary = sessions[0]
            for s in sessions:
                if (final_end_ts - float(s["end_ts"])) <= 600 and int(s["duration_sec"]) >= 15:
                    primary = s
                    break

            # 종료 직전 60분 이내의 최근 마무리 작업 최대 3개 (중복 work_item 제거)
            recent_items: List[Dict[str, Any]] = []
            seen_items: set[str] = set()
            for s in sessions:
                if (final_end_ts - float(s["end_ts"])) > 3600 and len(recent_items) >= 1:
                    break
                key = f"{s['app_display']}|{s['work_item']}"
                if key in seen_items:
                    continue
                seen_items.add(key)
                dur = int(s["duration_sec"])
                recent_items.append({
                    "work_item": s["work_item"],
                    "app_display": s["app_display"],
                    "category": s["category"],
                    "end_time": datetime.fromtimestamp(float(s["end_ts"])).strftime("%H:%M"),
                    "duration_sec": dur,
                    "duration_text": f"{dur // 60}분" if dur >= 60 else f"{dur}초",
                })
                if len(recent_items) >= 3:
                    break

            p_dur = int(primary["duration_sec"])
            p_dur_text = (
                f"{p_dur // 3600}시간 {(p_dur % 3600) // 60}분"
                if p_dur >= 3600
                else (f"{p_dur // 60}분" if p_dur >= 60 else f"{p_dur}초")
            )
            return {
                "source_date": last_date,
                "ended_at": datetime.fromtimestamp(final_end_ts).strftime("%H:%M"),
                "ended_at_full": datetime.fromtimestamp(final_end_ts).strftime("%H:%M:%S"),
                "work_item": primary["work_item"],
                "app_display": primary["app_display"],
                "category": primary["category"],
                "duration_sec": p_dur,
                "duration_text": p_dur_text,
                "recent_items": recent_items,
            }

    # --- 데이터 백업 / 복원 (ZIP) ---

    def export_backup_zip(self, include_secrets: bool = False) -> bytes:
        """SQLite 백업 API로 일관성 있게 DB + 설정을 ZIP 바이트로 내보낸다."""
        buf = io.BytesIO()
        with self._lock:
            tmp_fd, tmp_path_str = tempfile.mkstemp(prefix="wp-backup-", suffix=".db")
            tmp_path = Path(tmp_path_str)
            try:
                import os as _os
                _os.close(tmp_fd)
                with self._connect() as src:
                    dst = sqlite3.connect(str(tmp_path))
                    try:
                        src.backup(dst)
                    finally:
                        dst.close()

                settings_data = SETTINGS.get()
                if not include_secrets and isinstance(settings_data.get("mail"), dict):
                    settings_data["mail"]["password_encrypted"] = ""

                manifest = {
                    "app": "WorkPulse",
                    "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "include_secrets": bool(include_secrets),
                }

                with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                    zf.write(tmp_path, arcname="workpulse.db")
                    zf.writestr(
                        "settings.json",
                        json.dumps(settings_data, ensure_ascii=False, indent=2),
                    )
                    zf.writestr(
                        "manifest.json",
                        json.dumps(manifest, ensure_ascii=False, indent=2),
                    )
            finally:
                tmp_path.unlink(missing_ok=True)
        return buf.getvalue()

    def import_backup_zip(self, zip_bytes: bytes) -> Dict[str, Any]:
        """ZIP 백업 파일을 검증한 뒤 DB와 설정을 안전하게 복원한다."""
        if not zip_bytes or len(zip_bytes) > 100 * 1024 * 1024:
            raise ValueError("백업 파일 크기가 올바르지 않습니다 (최대 100MB).")
        try:
            zf = zipfile.ZipFile(io.BytesIO(zip_bytes), "r")
        except zipfile.BadZipFile as exc:
            raise ValueError("올바른 ZIP 백업 파일이 아닙니다.") from exc

        with zf:
            names = set(zf.namelist())
            if "workpulse.db" not in names:
                raise ValueError("백업 파일 안에 workpulse.db가 없습니다.")
            db_bytes = zf.read("workpulse.db")
            if not db_bytes.startswith(b"SQLite format 3\x00"):
                raise ValueError("유효한 SQLite 데이터베이스 파일이 아닙니다.")

            settings_raw = None
            if "settings.json" in names:
                try:
                    settings_raw = json.loads(zf.read("settings.json").decode("utf-8"))
                    if not isinstance(settings_raw, dict):
                        settings_raw = None
                except Exception as exc:
                    raise ValueError("settings.json 형식이 올바르지 않습니다.") from exc

        with self._lock:
            target_db = self.db_path
            target_db.parent.mkdir(parents=True, exist_ok=True)
            if target_db.exists():
                shutil.copy2(target_db, target_db.with_suffix(".db.bak"))

            # WAL/SHM 잔여 파일 제거 후 교체
            for suffix in ("-wal", "-shm"):
                p = Path(str(target_db) + suffix)
                p.unlink(missing_ok=True)

            tmp_db = target_db.with_suffix(".db.restore")
            tmp_db.write_bytes(db_bytes)
            # 스키마 검증 및 마이그레이션 (Windows 파일 잠금 방지를 위해 명시적 close)
            check_conn = sqlite3.connect(str(tmp_db))
            try:
                check_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            except Exception as exc:
                check_conn.close()
                tmp_db.unlink(missing_ok=True)
                raise ValueError(f"손상된 데이터베이스 백업입니다: {exc}") from exc
            finally:
                check_conn.close()

            tmp_db.replace(target_db)
            self._init_db()

            restored_settings = False
            if settings_raw is not None:
                # 백업에 암호화된 비밀번호가 비어있다면 현재 PC의 저장된 비밀번호 유지
                current_pw = SETTINGS.get().get("mail", {}).get("password_encrypted", "")
                if (
                    isinstance(settings_raw.get("mail"), dict)
                    and not settings_raw["mail"].get("password_encrypted")
                    and current_pw
                ):
                    settings_raw["mail"]["password_encrypted"] = current_pw
                spath = get_settings_path()
                tmp_s = spath.with_suffix(".json.tmp")
                tmp_s.write_text(json.dumps(settings_raw, ensure_ascii=False, indent=2), encoding="utf-8")
                tmp_s.replace(spath)
                SETTINGS.load()
                restored_settings = True

        return {
            "ok": True,
            "restored_db": True,
            "restored_settings": restored_settings,
            "available_dates_count": len(self.get_available_dates(limit=365)),
        }

    # --- 전체 회고 · 일기 모아보기 및 키워드 검색 ---

    def search_reflections(self, query: str = "", limit: int = 80) -> List[Dict[str, Any]]:
        """모든 과거 회고(잘한 점, 내일 할 일, 할 일 체크리스트, 오프라인 업무)를 최신순으로 검색/조회."""
        q = (query or "").strip().lower()
        lim = max(1, min(300, int(limit or 80)))
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT date_str, mood, done_well, tomorrow_first, tomorrow_first_done,
                       offline_activities, today_tasks, updated_at
                FROM daily_reflections
                ORDER BY date_str DESC
                """
            ).fetchall()

            matched: List[Dict[str, Any]] = []
            for r in rows:
                dec = self._decode_reflection(r["date_str"], r)
                has_content = bool(
                    dec.get("mood")
                    or dec.get("done_well")
                    or dec.get("tomorrow_first")
                    or dec.get("offline_activities")
                    or dec.get("today_tasks")
                )
                if not has_content:
                    continue
                if q:
                    tasks_txt = " ".join(str(t.get("text") or "") for t in (dec.get("today_tasks") or []))
                    off_txt = " ".join(
                        f"{o.get('kind', '')} {o.get('title', '')}" for o in (dec.get("offline_activities") or [])
                    )
                    hay = f"{dec['date_str']} {dec.get('done_well', '')} {dec.get('tomorrow_first', '')} {tasks_txt} {off_txt}".lower()
                    if q not in hay:
                        continue
                matched.append(dec)
                if len(matched) >= lim:
                    break

            if not matched:
                return []

            # 매칭된 날짜들의 PC 작업 시간도 함께 부착
            dates = [m["date_str"] for m in matched]
            placeholders = ",".join("?" for _ in dates)
            act_rows = conn.execute(
                f"""
                SELECT date_str, SUM(CASE WHEN is_idle = 0 THEN duration_sec ELSE 0 END) AS active_sec
                FROM activity_sessions
                WHERE date_str IN ({placeholders})
                GROUP BY date_str
                """,
                dates,
            ).fetchall()
            act_map = {str(ar["date_str"]): int(ar["active_sec"] or 0) for ar in act_rows}

            for m in matched:
                sec = act_map.get(m["date_str"], 0)
                off_min = sum(int(o.get("minutes") or 0) for o in (m.get("offline_activities") or []))
                total_sec = sec + off_min * 60
                h = total_sec // 3600
                mins = (total_sec % 3600) // 60
                m["active_sec"] = sec
                m["offline_min"] = off_min
                m["total_work_sec"] = total_sec
                m["total_work_text"] = (
                    (f"{h}시간 {mins}분" if mins else f"{h}시간")
                    if h > 0
                    else (f"{mins}분" if mins > 0 else ("0분" if total_sec == 0 else f"{total_sec}초"))
                )
            return matched

    # --- DB 용량 · 건강 상태 조회 및 최적화 (VACUUM) ---

    @staticmethod
    def _format_bytes(size: int) -> str:
        val = max(0, int(size))
        if val >= 1024 * 1024:
            return f"{val / (1024 * 1024):.2f} MB"
        if val >= 1024:
            return f"{val / 1024:.1f} KB"
        return f"{val} B"

    def _measure_db_bytes(self) -> Tuple[int, int]:
        main_sz = self.db_path.stat().st_size if self.db_path.exists() else 0
        wal_path = Path(str(self.db_path) + "-wal")
        wal_sz = wal_path.stat().st_size if wal_path.exists() else 0
        return main_sz, wal_sz

    def get_db_stats(self) -> Dict[str, Any]:
        with self._lock, self._connect() as conn:
            sess = conn.execute(
                """
                SELECT COUNT(*) AS cnt,
                       COUNT(DISTINCT date_str) AS days,
                       MIN(date_str) AS oldest,
                       MAX(date_str) AS newest
                FROM activity_sessions
                """
            ).fetchone()
            ref_cnt = int(conn.execute("SELECT COUNT(*) FROM daily_reflections").fetchone()[0])
            focus_cnt = int(conn.execute("SELECT COUNT(*) FROM focus_sessions").fetchone()[0])
            rule_cnt = int(conn.execute("SELECT COUNT(*) FROM custom_rules").fetchone()[0])
            tag_cnt = int(conn.execute("SELECT COUNT(*) FROM project_tags").fetchone()[0])

        main_sz, wal_sz = self._measure_db_bytes()
        total_sz = main_sz + wal_sz
        return {
            "db_path": str(self.db_path),
            "db_bytes": total_sz,
            "main_bytes": main_sz,
            "wal_bytes": wal_sz,
            "db_size_text": self._format_bytes(total_sz),
            "wal_size_text": self._format_bytes(wal_sz),
            "total_sessions": int(sess["cnt"] or 0),
            "total_days": int(sess["days"] or 0),
            "oldest_date": str(sess["oldest"] or ""),
            "newest_date": str(sess["newest"] or ""),
            "total_reflections": ref_cnt,
            "total_focus_sessions": focus_cnt,
            "total_rules": rule_cnt,
            "total_tags": tag_cnt,
        }

    def vacuum_db(self) -> Dict[str, Any]:
        """WAL 체크포인트(TRUNCATE) + SQLite VACUUM을 안전하게 실행해 DB 파일 용량을 최적화한다."""
        with self._lock:
            before_main, before_wal = self._measure_db_bytes()
            before_total = before_main + before_wal
            conn = sqlite3.connect(str(self.db_path), timeout=30, isolation_level=None)
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                conn.execute("VACUUM")
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:
                conn.close()
            after_main, after_wal = self._measure_db_bytes()
            after_total = after_main + after_wal

        saved = max(0, before_total - after_total)
        return {
            "ok": True,
            "before_bytes": before_total,
            "after_bytes": after_total,
            "saved_bytes": saved,
            "before_text": self._format_bytes(before_total),
            "after_text": self._format_bytes(after_total),
            "saved_text": self._format_bytes(saved),
            "stats": self.get_db_stats(),
        }


STORE = ActivityStore()
