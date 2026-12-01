"""워크펄스(WorkPulse) 핵심 모듈 단위·통합 테스트."""

from __future__ import annotations

import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

# 테스트 실행 전 임시 데이터 디렉터리 및 백그라운드 비활성화 설정
_TMP_DIR = Path(tempfile.mkdtemp(prefix="workpulse-test-"))
os.environ["WORKPULSE_DATA_DIR"] = str(_TMP_DIR)
os.environ["WORKPULSE_DISABLE_BG"] = "1"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

from analyzer import analyze_sessions, classify_activity
from config import SETTINGS, protect_secret, unprotect_secret
from mailer import build_report_email, send_work_report
from privacy import mask_pii_text, sanitize_activity
from scheduler import SCHEDULER, compute_next_run
from server import app
from storage import STORE
from updates import parse_release_payload


def test_dpapi_secret_roundtrip():
    secret = "abcd efgh ijkl mnop"
    enc = protect_secret(secret)
    assert enc != secret
    assert unprotect_secret(enc) == secret


def test_privacy_masking_and_exclusion():
    raw = "상담일지 홍길동 010-1234-5678 주민번호 900101-1234567 test@example.com"
    masked = mask_pii_text(raw)
    assert "010-1234-5678" not in masked
    assert "900101-1234567" not in masked
    assert "test@example.com" not in masked
    assert "[연락처 보호]" in masked
    assert "[주민번호 보호]" in masked

    cfg = SETTINGS.get()
    excluded, _, _ = sanitize_activity("LockApp.exe", "잠금 화면", cfg)
    assert excluded is True

    excluded2, _, _ = sanitize_activity("chrome.exe", "우리은행 인터넷뱅킹 - Chrome", cfg)
    assert excluded2 is True

    excluded3, _, safe_title = sanitize_activity("Hwp.exe", "보고서 010-9876-5432.hwpx", cfg)
    assert excluded3 is False
    assert "010-9876-5432" not in safe_title


def test_classification_and_analysis():
    disp, cat, item = classify_activity("Hwp.exe", "2026_온앤쿨_결과보고서.hwpx - 한컴오피스 한글")
    assert disp == "한컴오피스 한글"
    assert cat == "문서·기안 작성"
    assert "2026_온앤쿨_결과보고서.hwpx" in item

    disp2, cat2, _ = classify_activity("chrome.exe", "희망이음 사회복지시설정보시스템 - Google Chrome")
    assert disp2 == "Chrome"
    assert cat2 == "행정·업무 시스템"

    # 사용자 정의 규칙 우선 적용 확인
    rules = [{"match_type": "title", "pattern": "특수프로젝트", "category": "개발·자동화"}]
    _, cat3, _ = classify_activity("Hwp.exe", "특수프로젝트 회의록.hwp", custom_rules=rules)
    assert cat3 == "개발·자동화"


def test_store_merge_and_report_email():
    day = "2026-12-01"
    STORE.clear_date(day)
    base_ts = datetime(2026, 12, 1, 9, 30, 0).timestamp()

    # 연속된 동일 작업은 1건으로 병합되어야 함
    id1 = STORE.record_sample(
        ts=base_ts,
        duration_sec=600,
        app_name="Hwp.exe",
        app_display="한컴오피스 한글",
        window_title="2026_사업계획서.hwpx - 한컴오피스 한글",
        work_item="2026_사업계획서.hwpx",
        category="문서·기안 작성",
        is_idle=False,
    )
    id2 = STORE.record_sample(
        ts=base_ts + 602,
        duration_sec=600,
        app_name="Hwp.exe",
        app_display="한컴오피스 한글",
        window_title="2026_사업계획서.hwpx - 한컴오피스 한글",
        work_item="2026_사업계획서.hwpx",
        category="문서·기안 작성",
        is_idle=False,
    )
    assert id1 == id2

    STORE.record_sample(
        ts=base_ts + 1300,
        duration_sec=900,
        app_name="EXCEL.EXE",
        app_display="Microsoft Excel",
        window_title="예산집행내역.xlsx - Excel",
        work_item="예산집행내역.xlsx",
        category="표·예산·데이터",
        is_idle=False,
    )

    sessions = STORE.get_sessions(day, day)
    assert len(sessions) == 2
    analysis = analyze_sessions(sessions, day, day)
    assert analysis["total_active_sec"] == 2100
    assert analysis["categories"][0]["category"] == "문서·기안 작성"
    assert "문서·기안 작성" in analysis["summary_headline"]

    subject, plain, html_body = build_report_email(analysis, SETTINGS.get(), scope="daily")
    assert "2026-12-01" in subject
    assert "2026_사업계획서.hwpx" in plain
    assert "2026_사업계획서.hwpx" in html_body
    assert "예산집행내역.xlsx" in html_body


def test_scheduler_sends_once_per_slot():
    day = "2026-12-01"
    SETTINGS.update({
        "mail": {
            "smtp_host": "smtp.gmail.com",
            "smtp_port": 587,
            "security": "starttls",
            "username": "sender@example.com",
            "password": "app-password-1234",
            "to_emails": "receiver@example.com",
        },
        "schedule": {
            "enabled": True,
            "send_time": "17:50",
            "days": [0, 1, 2, 3, 4, 5, 6],
            "scope": "daily",
            "catch_up_minutes": 120,
            "skip_if_no_activity": False,
        },
    })

    now_dt = datetime(2026, 12, 1, 17, 52, 0)
    with patch("mailer.send_smtp_email") as mock_send:
        res1 = SCHEDULER.check_once(now=now_dt)
        assert res1 is not None and res1["status"] == "sent"
        assert mock_send.call_count == 1

        # 같은 날짜·시각 슬롯에서는 재발송되지 않아야 함
        res2 = SCHEDULER.check_once(now=datetime(2026, 12, 1, 17, 55, 0))
        assert res2 is None
        assert mock_send.call_count == 1

    nxt = compute_next_run(SETTINGS.get()["schedule"], now=now_dt)
    assert nxt == "2026-12-02 17:50"


def test_update_payload_parsing():
    payload = {
        "tag_name": "v1.2.0",
        "draft": False,
        "prerelease": False,
        "html_url": "https://github.com/kijung4290/work-pulse/releases/tag/v1.2.0",
        "body": "성능 개선",
        "assets": [
            {
                "name": "WorkPulse-Setup-1.2.0-x64.exe",
                "browser_download_url": "https://github.com/kijung4290/work-pulse/releases/download/v1.2.0/WorkPulse-Setup-1.2.0-x64.exe",
                "size": 24000000,
                "digest": "sha256:" + ("a" * 64),
            }
        ],
    }
    rel = parse_release_payload(payload, current_version="1.0.0")
    assert rel is not None
    assert rel.version == "1.2.0"
    assert rel.digest == "a" * 64
    assert parse_release_payload(payload, current_version="1.2.0") is None


def test_fastapi_endpoints():
    client = TestClient(app)

    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "워크펄스" in r_home.text
    assert "no-store" in r_home.headers.get("cache-control", "")

    r_status = client.get("/api/status")
    assert r_status.status_code == 200
    assert r_status.json()["ok"] is True

    r_report = client.get("/api/report?date=2026-12-01&scope=daily")
    assert r_report.status_code == 200
    assert r_report.json()["analysis"]["total_active_sec"] >= 2100

    r_preview = client.get("/api/report/email-preview?date=2026-12-01&scope=daily")
    assert r_preview.status_code == 200
    assert "WORKPULSE" in r_preview.json()["html_body"]

    r_rule = client.post(
        "/api/rules",
        json={"match_type": "title", "pattern": "예산집행내역", "category": "행정·업무 시스템"},
    )
    assert r_rule.status_code == 200
    rule_id = r_rule.json()["rule"]["id"]

    r_csv = client.get("/api/export/csv?date=2026-12-01&scope=daily")
    assert r_csv.status_code == 200
    assert "2026_사업계획서.hwpx" in r_csv.text

    r_del = client.delete(f"/api/rules/{rule_id}")
    assert r_del.status_code == 200
