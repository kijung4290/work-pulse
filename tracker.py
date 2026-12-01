"""
워크펄스(WorkPulse) · Windows 백그라운드 활성 창 및 유휴 시간 추적기
- Windows 기본 API(user32/kernel32) + psutil로 현재 활성 창과 실행 파일명을 저부하로 수집
- 마지막 키보드/마우스 입력(GetLastInputInfo) 기준으로 자리 비움(idle) 자동 판별
- 개인정보 보호 필터(privacy.py)와 로컬 분류기(analyzer.py)를 거쳐 SQLite에 병합 저장
"""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from ctypes import wintypes
from typing import Any, Dict, Optional, Tuple

import psutil

from analyzer import CATEGORY_COLORS, classify_activity
from config import SETTINGS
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
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._paused: bool = False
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

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            cfg = SETTINGS.get()
            self._paused = not bool(cfg.get("tracking", {}).get("enabled", True))
            self._thread = threading.Thread(
                target=self._loop, daemon=True, name="workpulse-tracker"
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        with self._lock:
            self._live["status"] = "stopped"

    def set_paused(self, paused: bool) -> Dict[str, Any]:
        with self._lock:
            self._paused = bool(paused)
            if self._paused:
                self._live["status"] = "paused"
        SETTINGS.update({"tracking": {"enabled": not self._paused}})
        return self.snapshot()

    def is_paused(self) -> bool:
        with self._lock:
            return self._paused

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._live)

    def _loop(self) -> None:
        last_ts = time.time()
        while not self._stop_event.is_set():
            cfg = SETTINGS.get()
            tracking_cfg = cfg.get("tracking") or {}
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
            if paused:
                with self._lock:
                    self._live["status"] = "paused"
                    self._live["updated_at"] = time.strftime("%H:%M:%S")
                continue

            try:
                idle_sec = get_idle_seconds()
                if idle_sec >= idle_limit:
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

                raw_app, raw_title = get_foreground_window_info()
                if not raw_app:
                    continue

                is_excluded, safe_app, safe_title = sanitize_activity(raw_app, raw_title, cfg)
                if is_excluded:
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

                with self._lock:
                    self._live.update({
                        "status": "tracking",
                        "app_name": safe_app,
                        "app_display": app_display,
                        "window_title": safe_title,
                        "work_item": work_item,
                        "category": category,
                        "color": CATEGORY_COLORS.get(category, "#64748B"),
                        "idle_sec": int(idle_sec),
                        "updated_at": time.strftime("%H:%M:%S"),
                    })
            except Exception:
                # 추적 루프는 절대 중단되지 않도록 보호
                pass


TRACKER = ActivityTracker()
