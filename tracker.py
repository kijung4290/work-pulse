"""
워크펄스(WorkPulse) · Windows 백그라운드 활성 창 및 유휴 시간 추적기 (v1.3.0)
- Windows 기본 API(user32/kernel32) + psutil로 현재 활성 창과 실행 파일명을 저부하로 수집
- 시간 한정 일시정지(30분/1시간 자동 재개), 자리 비움 복귀 오프라인 업무 감지,
  연속 작업 눈 휴식 알림, 아침 첫 할 일 알림, 집중 세션 방해 감지 연동
"""

from __future__ import annotations

import ctypes
import sys
import threading
import time
import uuid
from ctypes import wintypes
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

import psutil

from analyzer import classify_activity, get_category_color_map
from config import SETTINGS
from focus import FOCUS
from privacy import sanitize_activity
from storage import STORE


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("dwTime", wintypes.DWORD),
    ]


def get_idle_seconds() -> float:
    if sys.platform != "win32":
        return 0.0
    try:
        lii = _LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(_LASTINPUTINFO)
        if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            tick_now = ctypes.windll.kernel32.GetTickCount64()
            # dwTime is 32-bit wrap-around tick count
            elapsed_ms = (tick_now & 0xFFFFFFFF) - lii.dwTime
            if elapsed_ms < 0:
                elapsed_ms += 0x100000000
            return max(0.0, elapsed_ms / 1000.0)
    except Exception:
        pass
    return 0.0


def get_foreground_window_info() -> Tuple[str, str]:
    """
    현재 Windows 활성 창의 (실행파일명, 창제목) 반환.
    예: ("Hwp.exe", "2026_사업계획서.hwpx - 한컴오피스 한글")
    """
    if sys.platform != "win32":
        return "", ""
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return "", ""

        length = user32.GetWindowTextLengthW(hwnd)
        title = ""
        if length > 0:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()

        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        app_name = ""
        if pid.value:
            try:
                proc = psutil.Process(pid.value)
                app_name = proc.name()
                # UWP 앱(ApplicationFrameHost.exe)은 자식 프로세스 이름이나 창 제목 활용
                if app_name.lower() == "applicationframehost.exe":
                    for child in proc.children():
                        cname = child.name()
                        if cname and cname.lower() != "applicationframehost.exe":
                            app_name = cname
                            break
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                app_name = ""
        return app_name, title
    except Exception:
        return "", ""


class ActivityTracker:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._paused: bool = False
        self._paused_until_ts: Optional[float] = None
        self._notifier: Optional[Callable[[str, str], None]] = None
        self._on_state_change: Optional[Callable[[], None]] = None
        self._idle_started_ts: Optional[float] = None
        self._pending_idle_returns: List[Dict[str, Any]] = []
        self._continuous_active_sec: int = 0
        self._last_break_notify_ts: float = 0.0
        self._break_alert: Optional[Dict[str, Any]] = None
        self._morning_notified_date: str = ""
        self._last_prune_date: str = ""
        self._live: Dict[str, Any] = {
            "status": "stopped",  # tracking | paused | idle | excluded | stopped
            "app_name": "",
            "app_display": "",
            "window_title": "",
            "work_item": "",
            "category": "",
            "color": "#64748B",
            "idle_sec": 0,
            "updated_at": None,
        }

    def set_notifier(self, cb: Optional[Callable[[str, str], None]]) -> None:
        with self._lock:
            self._notifier = cb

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

    def _notify(self, title: str, msg: str) -> None:
        cb = None
        with self._lock:
            cb = self._notifier
        if cb:
            try:
                cb(title, msg)
            except Exception:
                pass

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            cfg = SETTINGS.get()
            self._paused = not bool(cfg.get("tracking", {}).get("enabled", True))
            self._paused_until_ts = None
            raw_until = STORE.get_meta("paused_until_ts", "")
            if raw_until:
                try:
                    until_ts = float(raw_until)
                    if until_ts > time.time():
                        self._paused = True
                        self._paused_until_ts = until_ts
                    else:
                        STORE.set_meta("paused_until_ts", "")
                except ValueError:
                    STORE.set_meta("paused_until_ts", "")
            self._thread = threading.Thread(
                target=self._loop, daemon=True, name="workpulse-tracker"
            )
            self._thread.start()

            def _boot_brief_worker() -> None:
                if self._stop_event.wait(6.0):
                    return
                try:
                    self.notify_first_boot_brief()
                except Exception:
                    pass

            threading.Thread(
                target=_boot_brief_worker, daemon=True, name="workpulse-boot-brief"
            ).start()

    def stop(self) -> None:
        self._stop_event.set()
        with self._lock:
            self._live["status"] = "stopped"

    def set_paused(self, paused: bool, duration_min: Optional[int] = None) -> Dict[str, Any]:
        is_timed = bool(paused and duration_min and int(duration_min) > 0)
        with self._lock:
            self._paused = bool(paused)
            if self._paused:
                self._live["status"] = "paused"
                self._continuous_active_sec = 0
                self._break_alert = None
                if is_timed:
                    mins = max(1, min(480, int(duration_min)))
                    self._paused_until_ts = time.time() + mins * 60
                else:
                    self._paused_until_ts = None
            else:
                self._paused_until_ts = None
            until_val = self._paused_until_ts

        # 시간 한정 일시정지는 재부팅 후 영구 멈춤이 되지 않도록 tracking.enabled를 건드리지 않고 만료 시각만 보관
        if is_timed and until_val is not None:
            STORE.set_meta("paused_until_ts", str(until_val))
        else:
            STORE.set_meta("paused_until_ts", "")
            SETTINGS.update({"tracking": {"enabled": not self._paused}})
        self._emit_state_change()
        return self.snapshot()

    def is_paused(self) -> bool:
        with self._lock:
            return self._paused

    def record_idle_return_prompt(self, start_ts: float, end_ts: float) -> Optional[Dict[str, Any]]:
        dur_sec = int(round(end_ts - start_ts))
        if dur_sec < 60:
            return None
        minutes = max(1, int(round(dur_sec / 60.0)))
        start_dt = datetime.fromtimestamp(start_ts)
        end_dt = datetime.fromtimestamp(end_ts)
        prompt = {
            "id": uuid.uuid4().hex[:10],
            "date_str": end_dt.strftime("%Y-%m-%d"),
            "start_ts": start_ts,
            "end_ts": end_ts,
            "start_time": start_dt.strftime("%H:%M"),
            "end_time": end_dt.strftime("%H:%M"),
            "minutes": minutes,
        }
        with self._lock:
            self._pending_idle_returns.insert(0, prompt)
            self._pending_idle_returns = self._pending_idle_returns[:5]
        self._notify(
            "자리 비움 복귀 · 오프라인 업무 확인",
            f"{prompt['start_time']}~{prompt['end_time']} ({minutes}분) 회의나 상담이었나요? 대시보드에서 클릭 한 번으로 추가할 수 있어요.",
        )
        return prompt

    def list_idle_returns(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(p) for p in self._pending_idle_returns]

    def resolve_idle_return(
        self,
        prompt_id: str,
        *,
        convert: bool = False,
        kind: str = "회의",
        title: str = "",
        minutes: Optional[int] = None,
    ) -> Dict[str, Any]:
        found = None
        with self._lock:
            for idx, p in enumerate(self._pending_idle_returns):
                if p["id"] == prompt_id:
                    found = self._pending_idle_returns.pop(idx)
                    break
        if found is None:
            return {"ok": False, "message": "이미 처리되었거나 존재하지 않는 알림입니다."}

        if convert:
            mins = max(1, int(minutes or found["minutes"]))
            clean_title = (title or f"{found['start_time']}~{found['end_time']} {kind}").strip()
            ref = STORE.append_offline_activity(
                found["date_str"],
                kind=kind,
                title=clean_title,
                minutes=mins,
            )
            return {"ok": True, "converted": True, "reflection": ref}
        return {"ok": True, "converted": False}

    def ack_break(self) -> Dict[str, Any]:
        with self._lock:
            self._continuous_active_sec = 0
            self._break_alert = None
            self._last_break_notify_ts = time.time()
        return {"ok": True}

    def nudges_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "idle_returns": [dict(p) for p in self._pending_idle_returns],
                "break_alert": dict(self._break_alert) if self._break_alert else None,
                "continuous_active_min": int(self._continuous_active_sec // 60),
            }

    def snapshot(self) -> Dict[str, Any]:
        now = time.time()
        with self._lock:
            snap = dict(self._live)
            if self._paused and self._paused_until_ts:
                rem = max(0, int(round(self._paused_until_ts - now)))
                snap["paused_until_ts"] = self._paused_until_ts
                snap["paused_until_text"] = datetime.fromtimestamp(self._paused_until_ts).strftime("%H:%M")
                snap["paused_remaining_sec"] = rem
            else:
                snap["paused_until_ts"] = None
                snap["paused_until_text"] = None
                snap["paused_remaining_sec"] = 0
            snap["continuous_active_min"] = int(self._continuous_active_sec // 60)
            return snap

    def dismiss_last_work(self, date_str: Optional[str] = None) -> None:
        target = date_str or datetime.now().strftime("%Y-%m-%d")
        STORE.set_meta("dismissed_last_work_date", target)

    def is_last_work_dismissed(self, date_str: Optional[str] = None) -> bool:
        target = date_str or datetime.now().strftime("%Y-%m-%d")
        return STORE.get_meta("dismissed_last_work_date") == target

    def notify_first_boot_brief(
        self,
        *,
        today_str: Optional[str] = None,
        cfg: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, str]]:
        """
        그날 처음 PC를 켜거나(부팅/자동실행) 새 날의 첫 활동이 시작될 때 1회만
        '전날 종료 시점 기준 마지막 업무'와 '어제 남겨둔 오늘 첫 할 일'을 알림으로 전달한다.
        """
        today = today_str or datetime.now().strftime("%Y-%m-%d")
        with self._lock:
            if STORE.get_meta("last_boot_brief_date") == today:
                return None

        settings = cfg or SETTINGS.get()
        nudges = settings.get("nudges") or {}
        want_last_work = bool(nudges.get("last_work_brief_notify", True))
        want_morning = bool(nudges.get("morning_brief_notify", True))
        if not want_last_work and not want_morning:
            return None

        last_work = STORE.get_last_work_summary(today) if want_last_work else None
        brief = STORE.get_latest_morning_brief(today) if want_morning else None
        if brief and (brief.get("done") or not brief.get("text")):
            brief = None

        if not last_work and not brief:
            return None

        if last_work:
            title = "어제 마지막 업무 이어하기"
            msg = (
                f"{last_work['source_date']} {last_work['ended_at']} 종료 기준 · "
                f"「{last_work['work_item']}」 ({last_work['app_display']}) 작업으로 마무리했어요."
            )
            if brief:
                msg += f"\n오늘 첫 할 일: {brief['text']}"
        else:
            title = "오늘 가장 먼저 할 일"
            msg = f"어제 남겨둔 메모: {brief['text']}"

        STORE.set_meta("last_boot_brief_date", today)
        with self._lock:
            self._morning_notified_date = today
        self._notify(title, msg)
        return {"title": title, "message": msg, "date": today}

    def _maybe_run_daily_maintenance(self, cfg: Dict[str, Any]) -> None:
        today = datetime.now().strftime("%Y-%m-%d")
        if self._last_prune_date != today:
            self._last_prune_date = today
            ret_days = int((cfg.get("privacy") or {}).get("retention_days") or 0)
            if ret_days > 0:
                try:
                    STORE.prune_old_titles(ret_days)
                except Exception:
                    pass

        if self._morning_notified_date != today:
            try:
                self.notify_first_boot_brief(today_str=today, cfg=cfg)
            except Exception:
                pass
            with self._lock:
                self._morning_notified_date = today

    def _loop(self) -> None:
        last_ts = time.time()
        while not self._stop_event.is_set():
            cfg = SETTINGS.get()
            tracking_cfg = cfg.get("tracking") or {}
            nudges_cfg = cfg.get("nudges") or {}
            interval = max(1, min(10, int(tracking_cfg.get("poll_interval_sec", 2))))
            idle_limit = max(30, int(tracking_cfg.get("idle_threshold_sec", 180)))

            self._stop_event.wait(interval)
            if self._stop_event.is_set():
                break

            now = time.time()
            # 절전 모드 복귀 등으로 간격이 비정상적으로 크면 interval로 캡핑
            elapsed = int(round(now - last_ts))
            if elapsed <= 0 or elapsed > max(30, interval * 5):
                elapsed = interval
            last_ts = now

            with self._lock:
                paused = self._paused
                paused_until = self._paused_until_ts
            if paused:
                if paused_until and now >= paused_until:
                    self.set_paused(False)
                    self._notify("워크펄스 기록 재개", "일시정지 시간이 끝나 업무 흐름 기록을 다시 시작했어요.")
                else:
                    with self._lock:
                        self._live["status"] = "paused"
                        self._live["updated_at"] = time.strftime("%H:%M:%S")
                    continue

            try:
                idle_sec = get_idle_seconds()
                if idle_sec >= idle_limit:
                    with self._lock:
                        if self._idle_started_ts is None:
                            self._idle_started_ts = now - idle_sec
                        self._continuous_active_sec = 0
                        self._break_alert = None

                    STORE.record_sample(
                        ts=now - elapsed,
                        duration_sec=elapsed,
                        app_name="idle",
                        app_display="휴식 · 오프라인",
                        window_title="",
                        work_item="휴식 · 오프라인 시간",
                        category="휴식 · 오프라인",
                        is_idle=True,
                        active_input_sec=0,
                        merge_gap_sec=max(15, interval * 4),
                    )
                    FOCUS.tick(
                        elapsed_sec=elapsed,
                        category="",
                        is_idle=True,
                        cfg=cfg,
                        notify_cb=self._notify,
                        now=now,
                    )
                    with self._lock:
                        self._live.update({
                            "status": "idle",
                            "app_name": "idle",
                            "app_display": "휴식 · 오프라인",
                            "window_title": "",
                            "work_item": f"PC 미사용 ({int(idle_sec)}초)",
                            "category": "휴식 · 오프라인",
                            "color": "#94A3B8",
                            "idle_sec": int(idle_sec),
                            "updated_at": time.strftime("%H:%M:%S"),
                        })
                    continue

                # 유휴 상태에서 활동으로 복귀 시 오프라인 업무 제안 체크
                idle_start = None
                with self._lock:
                    if self._idle_started_ts is not None:
                        idle_start = self._idle_started_ts
                        self._idle_started_ts = None
                if idle_start is not None and nudges_cfg.get("idle_return_enabled", True):
                    idle_dur = now - idle_start
                    min_sec = max(60, int(nudges_cfg.get("idle_return_min_minutes", 15)) * 60)
                    if min_sec <= idle_dur <= 8 * 3600:
                        self.record_idle_return_prompt(idle_start, now)

                self._maybe_run_daily_maintenance(cfg)

                # 연속 집중 시간 누적 및 눈 휴식 알림
                with self._lock:
                    self._continuous_active_sec += elapsed
                    cont_sec = self._continuous_active_sec
                if nudges_cfg.get("break_reminder_enabled", True):
                    break_sec = max(15, int(nudges_cfg.get("break_interval_minutes", 75))) * 60
                    if cont_sec >= break_sec:
                        mins = int(cont_sec // 60)
                        msg = f"{mins}분째 쉬지 않고 PC 작업 중이에요. 5분 정도 먼 곳을 보며 스트레칭해 보세요."
                        with self._lock:
                            self._break_alert = {
                                "active": True,
                                "minutes": mins,
                                "message": msg,
                            }
                            should_notify = (now - self._last_break_notify_ts) >= 1800
                            if should_notify:
                                self._last_break_notify_ts = now
                        if should_notify:
                            self._notify("잠깐 눈을 쉬어주세요", msg)

                raw_app, raw_title = get_foreground_window_info()
                if not raw_app:
                    FOCUS.tick(
                        elapsed_sec=elapsed,
                        category="",
                        is_idle=False,
                        cfg=cfg,
                        notify_cb=self._notify,
                        now=now,
                    )
                    continue

                is_excluded, safe_app, safe_title = sanitize_activity(raw_app, raw_title, cfg)
                if is_excluded:
                    FOCUS.tick(
                        elapsed_sec=elapsed,
                        category="보호 제외",
                        is_idle=False,
                        cfg=cfg,
                        notify_cb=self._notify,
                        now=now,
                    )
                    with self._lock:
                        self._live.update({
                            "status": "excluded",
                            "app_name": safe_app,
                            "app_display": "보호 대상 창",
                            "window_title": "",
                            "work_item": "개인정보 보호 설정으로 기록 제외됨",
                            "category": "보호 제외",
                            "color": "#94A3B8",
                            "idle_sec": int(idle_sec),
                            "updated_at": time.strftime("%H:%M:%S"),
                        })
                    continue

                rules = STORE.list_custom_rules()
                app_display, category, work_item = classify_activity(safe_app, safe_title, rules)
                cat_colors = get_category_color_map(STORE.list_custom_categories())
                # 키보드 입력 원문은 절대 수집하지 않고, 최근 10초 내 입력 여부만으로 적극 편집 vs 열람 리듬 구분
                input_sec = elapsed if idle_sec <= 10.0 else 0

                STORE.record_sample(
                    ts=now - elapsed,
                    duration_sec=elapsed,
                    app_name=safe_app,
                    app_display=app_display,
                    window_title=safe_title,
                    work_item=work_item,
                    category=category,
                    is_idle=False,
                    active_input_sec=input_sec,
                    merge_gap_sec=max(15, interval * 4),
                )

                FOCUS.tick(
                    elapsed_sec=elapsed,
                    category=category,
                    is_idle=False,
                    cfg=cfg,
                    notify_cb=self._notify,
                    now=now,
                )

                with self._lock:
                    self._live.update({
                        "status": "tracking",
                        "app_name": safe_app,
                        "app_display": app_display,
                        "window_title": safe_title,
                        "work_item": work_item,
                        "category": category,
                        "color": cat_colors.get(category, "#64748B"),
                        "idle_sec": int(idle_sec),
                        "updated_at": time.strftime("%H:%M:%S"),
                    })
            except Exception:
                # 추적 루프는 절대 중단되지 않도록 보호
                pass


TRACKER = ActivityTracker()
