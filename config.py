r"""
워크펄스(WorkPulse) · 설정 저장 및 Windows DPAPI 비밀번호 보호 모듈
- 사용자 데이터는 기본적으로 %LOCALAPPDATA%\WorkPulse 에 로컬 저장
- SMTP 비밀번호는 Windows DPAPI(CryptProtectData)로 현재 사용자 계정 전용 암호화 저장
"""

from __future__ import annotations

import base64
import copy
import ctypes
import json
import os
import sys
import threading
from ctypes import wintypes
from pathlib import Path
from typing import Any, Dict

APP_NAME = "WorkPulse"
APP_DISPLAY_NAME = "워크펄스"
DEFAULT_PORT = int(os.environ.get("WORKPULSE_PORT", "8795"))


def get_data_dir() -> Path:
    custom = os.environ.get("WORKPULSE_DATA_DIR", "").strip()
    if custom:
        path = Path(custom)
    else:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        path = Path(base) / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_db_path() -> Path:
    return get_data_dir() / "workpulse.db"


def get_settings_path() -> Path:
    return get_data_dir() / "settings.json"


# --- Windows DPAPI 암호화 (외부 라이브러리 없이 Windows 기본 API 사용) ---

class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


def protect_secret(plaintext: str) -> str:
    if not plaintext:
        return ""
    raw = plaintext.encode("utf-8")
    if sys.platform != "win32":
        return "plain:" + base64.b64encode(raw).decode("ascii")
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        buf = (ctypes.c_byte * len(raw)).from_buffer_copy(raw)
        blob_in = _DATA_BLOB(len(raw), buf)
        blob_out = _DATA_BLOB()
        if not crypt32.CryptProtectData(
            ctypes.byref(blob_in),
            "WorkPulseSMTP",
            None,
            None,
            None,
            0x01,  # CRYPTPROTECT_UI_FORBIDDEN
            ctypes.byref(blob_out),
        ):
            raise OSError("CryptProtectData failed")
        try:
            encrypted = ctypes.string_at(blob_out.pbData, blob_out.cbData)
            return "dpapi:" + base64.b64encode(encrypted).decode("ascii")
        finally:
            kernel32.LocalFree(blob_out.pbData)
    except Exception:
        return "plain:" + base64.b64encode(raw).decode("ascii")


def unprotect_secret(encoded: str) -> str:
    if not encoded:
        return ""
    if encoded.startswith("plain:"):
        try:
            return base64.b64decode(encoded[6:]).decode("utf-8")
        except Exception:
            return ""
    if encoded.startswith("dpapi:") and sys.platform == "win32":
        try:
            raw = base64.b64decode(encoded[6:])
            crypt32 = ctypes.windll.crypt32
            kernel32 = ctypes.windll.kernel32
            buf = (ctypes.c_byte * len(raw)).from_buffer_copy(raw)
            blob_in = _DATA_BLOB(len(raw), buf)
            blob_out = _DATA_BLOB()
            if not crypt32.CryptUnprotectData(
                ctypes.byref(blob_in),
                None,
                None,
                None,
                None,
                0x01,
                ctypes.byref(blob_out),
            ):
                return ""
            try:
                decrypted = ctypes.string_at(blob_out.pbData, blob_out.cbData)
                return decrypted.decode("utf-8")
            finally:
                kernel32.LocalFree(blob_out.pbData)
        except Exception:
            return ""
    return encoded


DEFAULT_SETTINGS: Dict[str, Any] = {
    "profile": {
        "user_name": "",
        "department": "",
        "pc_label": os.environ.get("COMPUTERNAME", "내 업무 PC"),
    },
    "goals": {
        "daily_focus_goal_min": 240,
        "core_ratio_goal_pct": 65,
        "core_categories": [
            "문서·기안 작성",
            "표·예산·데이터",
            "행정·업무 시스템",
            "개발·자동화",
        ],
    },
    "tracking": {
        "enabled": True,
        "poll_interval_sec": 2,
        "idle_threshold_sec": 180,
        "record_window_titles": True,
        "auto_start": True,
    },
    "privacy": {
        "mask_pii_in_titles": True,
        "retention_days": 0,  # 0=영구 보관, 90/180/365일 경과 시 상세 창 제목만 익명화
        "excluded_apps": [
            "LockApp.exe",
            "LogonUI.exe",
            "ScreenClippingHost.exe",
            "1Password.exe",
            "KeePass.exe",
            "Bitwarden.exe",
        ],
        "excluded_keywords": [
            "비밀번호",
            "패스워드",
            "password",
            "공인인증",
            "공동인증",
            "금융인증",
            "계좌이체",
            "인터넷뱅킹",
            "InPrivate",
            "시크릿",
            "Incognito",
        ],
        "mask_only_keywords": [],
    },
    "nudges": {
        "morning_brief_notify": True,
        "last_work_brief_notify": True,
        "idle_return_enabled": True,
        "idle_return_min_minutes": 15,
        "pre_mail_reminder_enabled": True,
        "pre_mail_reminder_minutes": 15,
        "break_reminder_enabled": True,
        "break_interval_minutes": 75,
        "focus_distraction_enabled": True,
        "focus_distraction_seconds": 60,
    },
    "ui": {
        "theme": "light",  # light | dark | system
    },
    "ai": {
        "enabled": False,
        "provider": "ollama",
        "endpoint": "http://127.0.0.1:11434",
        "model": "",
    },
    "updates": {
        "auto_install": True,  # 설치형 EXE에서 새 릴리스 감지 시 백그라운드 자동 다운로드·무음 설치
        "check_interval_min": 10,
    },
    "mail": {
        "preset": "gmail",
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 587,
        "security": "starttls",  # starttls | ssl | none
        "username": "",
        "password_encrypted": "",
        "from_name": "워크펄스 하루 회고",
        "from_email": "",
        "to_emails": "",
        "include_window_details": True,
    },
    "schedule": {
        "enabled": False,
        "send_time": "17:50",
        "days": [0, 1, 2, 3, 4],  # 0=월 ... 6=일
        "scope": "daily",  # daily | weekly
        "catch_up_minutes": 120,
        "skip_if_no_activity": True,
    },
}


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    result = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = copy.deepcopy(v)
    return result


class SettingsManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._settings: Dict[str, Any] = copy.deepcopy(DEFAULT_SETTINGS)
        self.load()

    def load(self) -> Dict[str, Any]:
        with self._lock:
            path = get_settings_path()
            if path.exists():
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                    self._settings = _deep_merge(DEFAULT_SETTINGS, raw)
                except Exception:
                    self._settings = copy.deepcopy(DEFAULT_SETTINGS)
            else:
                self._settings = copy.deepcopy(DEFAULT_SETTINGS)
                self._save_locked()
            return copy.deepcopy(self._settings)

    def _save_locked(self) -> None:
        path = get_settings_path()
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._settings, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    def get(self) -> Dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._settings)

    def get_public(self) -> Dict[str, Any]:
        """UI 응답용 설정 (암호화된 비밀번호 문자열 대신 설정 여부만 반환)."""
        data = self.get()
        mail = data.get("mail", {})
        has_pw = bool(mail.pop("password_encrypted", ""))
        mail["has_password"] = has_pw
        return data

    def get_smtp_password(self) -> str:
        with self._lock:
            enc = self._settings.get("mail", {}).get("password_encrypted", "")
            return unprotect_secret(enc)

    def update(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            clean = copy.deepcopy(patch)
            mail_patch = clean.get("mail")
            if isinstance(mail_patch, dict):
                if "password" in mail_patch:
                    raw_pw = str(mail_patch.pop("password") or "")
                    if raw_pw != "":
                        mail_patch["password_encrypted"] = protect_secret(raw_pw)
                if mail_patch.pop("clear_password", False):
                    mail_patch["password_encrypted"] = ""
                mail_patch.pop("has_password", None)
            self._settings = _deep_merge(self._settings, clean)
            self._save_locked()
            return self.get_public()


SETTINGS = SettingsManager()
