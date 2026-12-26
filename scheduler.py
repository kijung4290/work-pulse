"""
워크펄스(WorkPulse) · 예약 메일 보고서 스케줄러 (v1.3.0)
- 20초마다 현재 시각과 예약 설정(요일·시각·보정 시간)을 확인
- 예약 발송 전(기본 15분 전) 오늘 회고가 비어 있으면 '10초 회고 리마인더' 알림 제공
- 동일 슬롯(YYYY-MM-DD@HH:MM) 중복 발송 방지 (SQLite mail_logs 기반)
- 절전 모드 등으로 예약 시각을 살짝 지나쳐도 catch_up_minutes 이내면 자동 보정 발송
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, Optional

from config import SETTINGS
from mailer import send_work_report
from storage import STORE


def compute_next_run(schedule_cfg: Dict[str, Any], now: Optional[datetime] = None) -> Optional[str]:
    if not schedule_cfg.get("enabled"):
        return None
    days = set(int(d) for d in (schedule_cfg.get("days") or []))
    if not days:
        return None
    time_str = str(schedule_cfg.get("send_time") or "17:50").strip()
    try:
        hh, mm = map(int, time_str.split(":"))
    except Exception:
        return None

    ref = now or datetime.now()
    for offset in range(0, 8):
        cand_date = ref + timedelta(days=offset)
        if cand_date.weekday() not in days:
            continue
        cand = cand_date.replace(hour=hh, minute=mm, second=0, microsecond=0)
        slot_key = f"{cand.strftime('%Y-%m-%d')}@{hh:02d}:{mm:02d}"
        if cand >= ref and not STORE.has_sent_slot(slot_key):
            return cand.strftime("%Y-%m-%d %H:%M")
    return None


class ReportScheduler:
    def __init__(self) -> None:
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._last_error: Optional[str] = None
        self._last_check: Optional[str] = None
        self._notifier: Optional[Callable[[str, str], None]] = None
        self._reminded_slot: str = ""
        self._reflection_reminder: Optional[Dict[str, Any]] = None

    def set_notifier(self, cb: Optional[Callable[[str, str], None]]) -> None:
        with self._lock:
            self._notifier = cb

    def _notify(self, title: str, msg: str) -> None:
        cb = None
        with self._lock:
            cb = self._notifier
        if cb:
            try:
                cb(title, msg)
            except Exception:
                pass

    def dismiss_reflection_reminder(self) -> None:
        with self._lock:
            self._reflection_reminder = None

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._loop, daemon=True, name="workpulse-scheduler"
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()

    def status(self) -> Dict[str, Any]:
        cfg = SETTINGS.get().get("schedule") or {}
        with self._lock:
            reminder = dict(self._reflection_reminder) if self._reflection_reminder else None
            # 오늘 회고가 이미 저장되었다면 리마인더 자동 숨김
            if reminder:
                ref = STORE.get_reflection(reminder.get("date_str", ""))
                if ref.get("done_well") or ref.get("mood", 0) > 0:
                    self._reflection_reminder = None
                    reminder = None
            return {
                "enabled": bool(cfg.get("enabled")),
                "send_time": cfg.get("send_time", "17:50"),
                "days": cfg.get("days", [0, 1, 2, 3, 4]),
                "scope": cfg.get("scope", "daily"),
                "next_run": compute_next_run(cfg),
                "last_check": self._last_check,
                "last_error": self._last_error,
                "reflection_reminder": reminder,
            }

    def check_once(self, now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
        ref = now or datetime.now()
        with self._lock:
            self._last_check = ref.strftime("%Y-%m-%d %H:%M:%S")

        cfg = SETTINGS.get()
        sched = cfg.get("schedule") or {}
        nudges = cfg.get("nudges") or {}
        if not sched.get("enabled"):
            return None

        days = set(int(d) for d in (sched.get("days") or []))
        if ref.weekday() not in days:
            return None

        time_str = str(sched.get("send_time") or "17:50").strip()
        try:
            hh, mm = map(int, time_str.split(":"))
        except Exception:
            return None

        scheduled_dt = ref.replace(hour=hh, minute=mm, second=0, microsecond=0)
        slot_key = f"{ref.strftime('%Y-%m-%d')}@{hh:02d}:{mm:02d}"
        today_str = ref.strftime("%Y-%m-%d")

        # 발송 전 '10초 회고 리마인더' 체크
        if nudges.get("pre_mail_reminder_enabled", True) and not STORE.has_sent_slot(slot_key):
            lead_min = max(5, min(60, int(nudges.get("pre_mail_reminder_minutes", 15))))
            until_sec = (scheduled_dt - ref).total_seconds()
            if 0 < until_sec <= lead_min * 60:
                with self._lock:
                    already_reminded = self._reminded_slot == slot_key
                if not already_reminded:
                    today_ref = STORE.get_reflection(today_str)
                    if not (today_ref.get("done_well") or today_ref.get("mood", 0) > 0):
                        mins_left = max(1, int(round(until_sec / 60.0)))
                        msg = f"약 {mins_left}분 뒤 하루 회고 메일이 발송돼요. 메일에 담길 10초 회고를 남겨보실래요?"
                        with self._lock:
                            self._reminded_slot = slot_key
                            self._reflection_reminder = {
                                "date_str": today_str,
                                "send_time": time_str,
                                "minutes_left": mins_left,
                                "message": msg,
                            }
                        self._notify("퇴근 전 10초 회고 알림", msg)

        catch_up = max(5, int(sched.get("catch_up_minutes", 120)))
        diff_sec = (ref - scheduled_dt).total_seconds()
        if diff_sec < 0 or diff_sec > catch_up * 60:
            return None

        if STORE.has_sent_slot(slot_key):
            return None

        scope = str(sched.get("scope") or "daily")
        skip_empty = bool(sched.get("skip_if_no_activity", True))
        try:
            res = send_work_report(
                scope=scope,
                target_date=today_str,
                slot_key=slot_key,
                skip_if_empty=skip_empty,
            )
            with self._lock:
                self._last_error = None
                self._reflection_reminder = None
            return res
        except Exception as exc:
            with self._lock:
                self._last_error = str(exc)
            return {"ok": False, "error": str(exc)}

    def _loop(self) -> None:
        # 시작 직후 5초 대기 후 루프 진입
        self._stop_event.wait(5.0)
        while not self._stop_event.is_set():
            try:
                self.check_once()
            except Exception:
                pass
            self._stop_event.wait(20.0)


SCHEDULER = ReportScheduler()
