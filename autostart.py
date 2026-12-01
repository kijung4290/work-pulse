r"""
워크펄스(WorkPulse) · Windows 시작 시 자동 백그라운드 실행 등록 모듈
- 관리자 권한 없이 현재 사용자(HKCU\Software\Microsoft\Windows\CurrentVersion\Run)에 등록
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Tuple

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "WorkPulse"


def _build_launch_command() -> str:
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        return f'"{exe}" --background'
    script = Path(__file__).resolve().parent / "launcher.py"
    pyw = Path(sys.executable).resolve().with_name("pythonw.exe")
    py_exe = pyw if pyw.exists() else Path(sys.executable).resolve()
    return f'"{py_exe}" "{script}" --background'


def is_autostart_enabled() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, VALUE_NAME)
            return bool(str(val).strip())
    except Exception:
        return False


def set_autostart(enabled: bool) -> Tuple[bool, str]:
    if sys.platform != "win32":
        return False, "Windows 환경에서만 자동 시작을 지원합니다."
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                cmd = _build_launch_command()
                winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, cmd)
                return True, "Windows 시작 시 백그라운드 자동 실행을 켰습니다."
            try:
                winreg.DeleteValue(key, VALUE_NAME)
            except FileNotFoundError:
                pass
            return True, "Windows 시작 시 자동 실행을 껐습니다."
    except Exception as exc:
        return False, f"자동 시작 설정 변경 실패: {exc}"
