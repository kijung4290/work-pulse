"""
워크펄스(WorkPulse) · Windows 데스크톱 설치형 실행 진입점 (PyInstaller EXE용)
- --background 플래그: 창을 열지 않고 시스템 트레이에서 백그라운드 추적 + 메일 예약 발송만 실행
- 일반 실행 시 이미 실행 중이면 기존 백그라운드 인스턴스의 대시보드 창만 열고 즉시 종료
- 최초 설치 실행 시 Windows 자동 시작(HKCU Run)이 설정과 동기화되도록 처리
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from autostart import is_autostart_enabled, set_autostart
from config import DEFAULT_PORT, SETTINGS
from focus import FOCUS
from scheduler import SCHEDULER
from server import app
from tracker import TRACKER
from tray import TrayController
from updates import UPDATER

HOST = "127.0.0.1"
PORT = int(os.environ.get("WORKPULSE_PORT", str(DEFAULT_PORT)))
URL = f"http://{HOST}:{PORT}"


def _is_server_alive() -> bool:
    try:
        with urllib.request.urlopen(f"{URL}/api/status", timeout=1.0) as resp:
            return resp.status == 200
    except Exception:
        return False


def _open_app_window(url: str) -> None:
    """Edge 또는 Chrome의 앱 모드(--app=)로 네이티브 Windows 창처럼 연다."""
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        shutil.which("msedge") or "",
        shutil.which("chrome") or "",
    ]
    for exe in candidates:
        if exe and os.path.isfile(exe):
            try:
                subprocess.Popen([exe, f"--app={url}"], close_fds=True)
                return
            except Exception:
                continue
    webbrowser.open(url)


def _acquire_windows_mutex() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.kernel32.CreateMutexW(None, False, "WorkPulseDesktopAppMutex")
    except Exception:
        pass


def main() -> None:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--no-tray", action="store_true")
    args, _ = parser.parse_known_args()

    no_open = args.background or os.environ.get("WORKPULSE_NO_OPEN", "") == "1"
    no_tray = args.no_tray or os.environ.get("WORKPULSE_NO_TRAY", "") == "1"

    # 이미 백그라운드 서버가 떠 있으면 대시보드 창만 열고 종료
    if _is_server_alive():
        if not no_open:
            _open_app_window(URL)
        return

    _acquire_windows_mutex()

    # 설치형 EXE 첫 실행 시 설정의 auto_start 기본값(True) 반영
    if getattr(sys, "frozen", False):
        want_auto = bool(SETTINGS.get().get("tracking", {}).get("auto_start", True))
        if want_auto and not is_autostart_enabled():
            set_autostart(True)

    UPDATER.start_background_polling(interval_sec=600)

    tray: TrayController | None = None
    if not no_tray:
        tray = TrayController(
            on_open_dashboard=lambda: _open_app_window(URL),
            on_quit=lambda: os._exit(0),
        )
        if tray.start():
            TRACKER.set_notifier(tray.notify)
            TRACKER.set_state_change_callback(tray.refresh_icon)
            FOCUS.set_state_change_callback(tray.refresh_icon)
            SCHEDULER.set_notifier(tray.notify)
            UPDATER.set_notifier(tray.notify)

    if not no_open:
        def open_when_ready() -> None:
            for _ in range(40):
                if _is_server_alive():
                    _open_app_window(URL)
                    return
                time.sleep(0.15)
            _open_app_window(URL)

        threading.Thread(target=open_when_ready, daemon=True).start()

    try:
        uvicorn.run(
            app,
            host=HOST,
            port=PORT,
            loop="asyncio",
            http="h11",
            ws="none",
            log_config=None,
            access_log=False,
        )
    finally:
        if tray is not None:
            tray.stop()


if __name__ == "__main__":
    main()
