"""
워크펄스(WorkPulse) · 집중 세션(딥워크/포모도로 타이머) & 방해 감지 넛지 모듈
- 25분/50분 또는 원하는 시간으로 집중 세션을 시작·종료하고 SQLite에 기록
- 집중 중 비핵심 업무 창에 설정 시간 이상 머물면 부드러운 집중 복귀 넛지를 제공
"""

from __future__ import annotations

import threading
import time
from datetime import datetime
from typing import Any, Callable, Dict, Optional

from storage import STORE


class FocusManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._active: bool = False
        self._label: str = ""
        self._planned_min: int = 25
        self._started_ts: float = 0.0
        self._ends_ts: float = 0.0
        self._started_at: str = ""
        self._distractions: int = 0
        self._non_core_streak_sec: int = 0
        self._last_nudge_ts: float = 0.0
        self._last_nudge_msg: str = ""
        self._last_completed_msg: str = ""
        self._on_state_change: Optional[Callable[[], None]] = None

    def set_state_change_callback(self, cb: Optional[Callable[[], None]]) -> None:
        with self._lock:
            self._on_state_change = cb

    def _emit_state_change(self) -> None:
        cb = None
        with self._lock:
            cb = self._on_state_change
        if cb:
            try:
                cb()
            except Exception:
                pass

    def start(self, minutes: int = 25, label: str = "") -> Dict[str, Any]:
        mins = max(1, min(180, int(minutes or 25)))
        now = time.time()
        with self._lock:
            if self._active:
                self._stop_locked(completed=False, now=now)
            self._active = True
            self._label = (label or f"{mins}분 집중 타임").strip()[:100]
            self._planned_min = mins
            self._started_ts = now
            self._ends_ts = now + mins * 60
            self._started_at = datetime.fromtimestamp(now).strftime("%H:%M:%S")
            self._distractions = 0
            self._non_core_streak_sec = 0
            self._last_nudge_ts = 0.0
            self._last_nudge_msg = ""
            self._last_completed_msg = ""
            snap = self.snapshot()
        self._emit_state_change()
        return snap

    def _stop_locked(self, *, completed: bool, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
        if not self._active:
            return None
        end_ts = now or time.time()
        actual_sec = max(0, int(round(end_ts - self._started_ts)))
        saved = None
        if completed or actual_sec >= 10:
            saved = STORE.add_focus_session(
                date_str=datetime.fromtimestamp(self._started_ts).strftime("%Y-%m-%d"),
                label=self._label,
                planned_min=self._planned_min,
                actual_sec=actual_sec,
                distractions=self._distractions,
                completed=completed,
                started_at=self._started_at,
                ended_at=datetime.fromtimestamp(end_ts).strftime("%H:%M:%S"),
            )
        self._active = False
        self._non_core_streak_sec = 0
        if completed:
            self._last_completed_msg = f"「{self._label}」 {self._planned_min}분 집중을 완료했어요! 잠깐 눈을 쉬어주세요."
        return saved

    def stop(self, completed: bool = False) -> Dict[str, Any]:
        with self._lock:
            saved = self._stop_locked(completed=completed)
            snap = self.snapshot()
            snap["saved_session"] = saved
        self._emit_state_change()
        return snap

    def is_active(self) -> bool:
        with self._lock:
            return self._active

    def tick(
        self,
        *,
        elapsed_sec: int,
        category: str,
        is_idle: bool,
        cfg: Dict[str, Any],
        notify_cb: Optional[Callable[[str, str], None]] = None,
        now: Optional[float] = None,
    ) -> Optional[str]:
        """트래커 루프에서 주기적으로 호출되어 완료 및 비핵심 창 방해 감지를 수행한다."""
        cur = now or time.time()
        notify_payload: Optional[tuple[str, str]] = None
        emit_change = False
        result_msg: Optional[str] = None

        with self._lock:
            if not self._active:
                return None

            # 1) 타이머 만료 확인
            if cur >= self._ends_ts:
                label = self._label
                planned = self._planned_min
                self._stop_locked(completed=True, now=cur)
                result_msg = f"「{label}」 {planned}분 집중 세션을 마쳤어요! 수고하셨습니다."
                notify_payload = ("워크펄스 집중 완료", result_msg)
                emit_change = True
            else:
                # 2) 방해 감지 (핵심 카테고리가 아닌 창에 설정 시간 이상 머물 때)
                nudges = cfg.get("nudges") or {}
                if not nudges.get("focus_distraction_enabled", True) or is_idle:
                    self._non_core_streak_sec = 0
                else:
                    core_cats = set(
                        (cfg.get("goals") or {}).get("core_categories")
                        or ["문서·기안 작성", "표·예산·데이터", "행정·업무 시스템", "개발·자동화"]
                    )
                    if category in core_cats or category in ("보호 제외", ""):
                        self._non_core_streak_sec = 0
                    else:
                        threshold = max(15, int(nudges.get("focus_distraction_seconds", 60)))
                        self._non_core_streak_sec += max(1, int(elapsed_sec))
                        if self._non_core_streak_sec >= threshold and (cur - self._last_nudge_ts) >= 300:
                            self._distractions += 1
                            self._non_core_streak_sec = 0
                            self._last_nudge_ts = cur
                            rem_min = max(1, int(round((self._ends_ts - cur) / 60.0)))
                            result_msg = (
                                f"집중 세션 진행 중이에요(남은 시간 약 {rem_min}분). "
                                f"「{self._label}」 흐름으로 돌아가 볼까요?"
                            )
                            self._last_nudge_msg = result_msg
                            notify_payload = ("워크펄스 집중 넛지", result_msg)

        # 외부 콜백(알림·트레이 갱신)은 락 해제 후 호출해 데드락을 방지
        if notify_payload and notify_cb:
            notify_cb(notify_payload[0], notify_payload[1])
        if emit_change:
            self._emit_state_change()
        return result_msg

    def clear_messages(self) -> None:
        with self._lock:
            self._last_nudge_msg = ""
            self._last_completed_msg = ""

    def snapshot(self) -> Dict[str, Any]:
        now = time.time()
        today = datetime.now().strftime("%Y-%m-%d")
        expired_now = False
        with self._lock:
            if self._active and now >= self._ends_ts:
                self._stop_locked(completed=True, now=now)
                expired_now = True

            if self._active:
                total_sec = max(1, self._planned_min * 60)
                elapsed_sec = max(0, int(round(now - self._started_ts)))
                remaining_sec = max(0, int(round(self._ends_ts - now)))
                progress_pct = round(min(100.0, (elapsed_sec / total_sec) * 100.0), 1)
            else:
                elapsed_sec = 0
                remaining_sec = 0
                progress_pct = 0.0

            sessions_today = STORE.list_focus_sessions(today, today)
            completed_count = sum(1 for s in sessions_today if s.get("completed"))
            today_sec = sum(int(s.get("actual_sec") or 0) for s in sessions_today)

            snap = {
                "active": self._active,
                "label": self._label,
                "planned_min": self._planned_min,
                "started_at": self._started_at,
                "elapsed_sec": elapsed_sec,
                "remaining_sec": remaining_sec,
                "progress_pct": progress_pct,
                "distractions": self._distractions,
                "last_nudge_msg": self._last_nudge_msg,
                "last_completed_msg": self._last_completed_msg,
                "today_completed_count": completed_count,
                "today_focus_min": int(round(today_sec / 60.0)),
                "today_sessions": sessions_today[:10],
            }
        if expired_now:
            self._emit_state_change()
        return snap


FOCUS = FocusManager()
