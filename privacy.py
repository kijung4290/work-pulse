"""
워크펄스(WorkPulse) · 개인정보 보호 및 민감 창 필터링 모듈
- 제외 앱(비밀번호 관리자·잠금화면 등) 및 민감 키워드 포함 창 자동 제외
- 창 제목 내 주민등록번호·전화번호·계좌/카드번호·이메일 패턴 자동 마스킹
"""

from __future__ import annotations

import re
from typing import Any, Dict, Tuple

_RE_RRN = re.compile(r"\b\d{6}[-\s]?[1-4]\d{6}\b")
_RE_PHONE = re.compile(r"\b01[016789][-\s.]?\d{3,4}[-\s.]?\d{4}\b")
_RE_TEL = re.compile(r"\b0(?:2|[3-6][1-5])[-\s.]?\d{3,4}[-\s.]?\d{4}\b")
_RE_CARD = re.compile(r"\b\d{4}[-\s]\d{4}[-\s]\d{4}[-\s]\d{4}\b")
_RE_ACCOUNT = re.compile(r"\b\d{3,4}-\d{2,6}-\d{4,7}\b")
_RE_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


def mask_pii_text(text: str) -> str:
    if not text:
        return ""
    out = _RE_RRN.sub("[주민번호 보호]", text)
    out = _RE_PHONE.sub("[연락처 보호]", out)
    out = _RE_TEL.sub("[전화번호 보호]", out)
    out = _RE_CARD.sub("[카드번호 보호]", out)
    out = _RE_ACCOUNT.sub("[계좌번호 보호]", out)
    out = _RE_EMAIL.sub("[이메일 보호]", out)
    return out


def sanitize_activity(
    app_name: str,
    window_title: str,
    settings: Dict[str, Any],
) -> Tuple[bool, str, str]:
    """
    반환: (is_excluded, safe_app_name, safe_window_title)
    """
    privacy = settings.get("privacy") or {}
    tracking = settings.get("tracking") or {}

    app_clean = (app_name or "").strip()
    title_clean = (window_title or "").strip()

    excluded_apps = {
        str(a).strip().lower()
        for a in (privacy.get("excluded_apps") or [])
        if str(a).strip()
    }
    if app_clean.lower() in excluded_apps:
        return True, app_clean, ""

    excluded_keywords = [
        str(k).strip().lower()
        for k in (privacy.get("excluded_keywords") or [])
        if str(k).strip()
    ]
    title_lower = title_clean.lower()
    for kw in excluded_keywords:
        if kw and kw in title_lower:
            return True, app_clean, "[민감 창 보호됨]"

    mask_only_keywords = [
        str(k).strip().lower()
        for k in (privacy.get("mask_only_keywords") or [])
        if str(k).strip()
    ]
    for kw in mask_only_keywords:
        if kw and kw in title_lower:
            return False, app_clean, "[민감 문서 보호됨]"

    if not tracking.get("record_window_titles", True):
        return False, app_clean, ""

    if privacy.get("mask_pii_in_titles", True):
        title_clean = mask_pii_text(title_clean)

    # 창 제목 길이 제한
    if len(title_clean) > 220:
        title_clean = title_clean[:217] + "…"

    return False, app_clean, title_clean
