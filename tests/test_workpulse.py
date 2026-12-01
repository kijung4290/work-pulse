"""워크펄스(WorkPulse) v1.1.0 핵심 모듈 단위·통합 테스트."""

from __future__ import annotations

import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

_TMP_DIR = Path(tempfile.mkdtemp(prefix="workpulse-test-"))
os.environ["WORKPULSE_DATA_DIR"] = str(_TMP_DIR)
os.environ["WORKPULSE_DISABLE_BG"] = "1"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

from analyzer import analyze_sessions, classify_activity
from config import SETTINGS, protect_secret, unprotect_secret
from mailer import build_context_analysis, build_report_email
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


def test_classification_and_self_check_analysis():
    disp, cat, item = classify_activity("Hwp.exe", "2026_온앤쿨_결과보고서.hwpx - 한컴오피스 한글")
    assert disp == "한컴오피스 한글"
    assert cat == "문서·기안 작성"
    assert "2026_온앤쿨_결과보고서.hwpx" in item

    disp2, cat2, _ = classify_activity("chrome.exe", "희망이음 사회복지시설정보시스템 - Google Chrome")
    assert disp2 == "Chrome"
    assert cat2 == "행정·업무 시스템"

    rules = [{"match_type": "title", "pattern": "특수프로젝트", "category": "개발·자동화"}]
    _, cat3, _ = classify_activity("Hwp.exe", "특수프로젝트 회의록.hwp", custom_rules=rules)
    assert cat3 == "개발·자동화"


def test_reflection_offline_baseline_and_email():
    day = "2026-12-01"
    prev_day = "2026-11-30"
    STORE.clear_date(day)
    STORE.clear_date(prev_day)

    # 전날 기준선 기록 (7일 평균 비교용)
    prev_ts = datetime(2026, 11, 30, 10, 0, 0).timestamp()
    STORE.record_sample(
        ts=prev_ts,
        duration_sec=1800,
        active_input_sec=1200,
        app_name="Hwp.exe",
        app_display="한컴오피스 한글",
        window_title="전날_문서.hwpx",
        work_item="전날_문서.hwpx",
        category="문서·기안 작성",
    )

    # 오늘 연속 기록 (병합 확인 + active_input_sec 누적 확인)
    base_ts = datetime(2026, 12, 1, 9, 30, 0).timestamp()
    id1 = STORE.record_sample(
        ts=base_ts,
        duration_sec=700,
        active_input_sec=600,
        app_name="Hwp.exe",
        app_display="한컴오피스 한글",
        window_title="2026_사업계획서.hwpx - 한컴오피스 한글",
        work_item="2026_사업계획서.hwpx",
        category="문서·기안 작성",
    )
    id2 = STORE.record_sample(
        ts=base_ts + 702,
        duration_sec=700,
        active_input_sec=500,
        app_name="Hwp.exe",
        app_display="한컴오피스 한글",
        window_title="2026_사업계획서.hwpx - 한컴오피스 한글",
        work_item="2026_사업계획서.hwpx",
        category="문서·기안 작성",
    )
    assert id1 == id2

    STORE.record_sample(
        ts=base_ts + 1600,
        duration_sec=1200,
        active_input_sec=800,
        app_name="EXCEL.EXE",
        app_display="Microsoft Excel",
        window_title="예산집행내역.xlsx - Excel",
        work_item="예산집행내역.xlsx",
        category="표·예산·데이터",
    )

    # 오늘의 셀프 회고 + 오프라인 업무 저장
    ref = STORE.save_reflection(
        date_str=day,
        mood=4,
        done_well="오전 골든타임에 사업계획서 핵심 초안을 마쳤다.",
        tomorrow_first="출근 직후 예산집행내역 검수 완료하기",
        offline_activities=[{"kind": "방문·대면상담", "title": "사례관리 가정방문", "minutes": 60}],
    )
    assert ref["mood"] == 4
    assert len(ref["offline_activities"]) == 1

    analysis, loaded_ref, sessions = build_context_analysis(scope="daily", target_date=day)
    assert len(sessions) == 2
    assert analysis["total_active_sec"] == 2600
    assert analysis["rhythm"]["deep_work_sec"] == 2600
    assert analysis["engagement"]["has_metric"] is True
    assert analysis["engagement"]["active_input_ratio"] > 70
    assert analysis["goal_check"]["offline_total_min"] == 60
    assert analysis["comparison"] is not None
    assert "평균 대비" in analysis["comparison"]["summary_line"]
    assert len(analysis["coaching_tips"]) >= 1

    subject, plain, html_body = build_report_email(analysis, SETTINGS.get(), scope="daily", reflection=loaded_ref)
    assert "업무 돌아보기" in subject
    assert "사례관리 가정방문" in plain
    assert "출근 직후 예산집행내역 검수 완료하기" in html_body
    assert "오전 골든타임에 사업계획서 핵심 초안을 마쳤다." in html_body


def test_scheduler_sends_once_per_slot():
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
    rel = parse_release_payload(payload, current_version="1.1.0")
    assert rel is not None
    assert rel.version == "1.2.0"
    assert parse_release_payload(payload, current_version="1.2.0") is None


def test_fastapi_self_check_endpoints():
    client = TestClient(app)

    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "오늘 돌아보기" in r_home.text
    assert "no-store" in r_home.headers.get("cache-control", "")

    r_ref = client.put(
        "/api/reflection/2026-12-01",
        json={
            "mood": 5,
            "done_well": "집중 블록을 잘 지켰다.",
            "tomorrow_first": "오전 9시 회의 준비",
            "offline_activities": [{"kind": "회의", "title": "주간 팀회의", "minutes": 45}],
        },
    )
    assert r_ref.status_code == 200
    assert r_ref.json()["reflection"]["mood"] == 5

    r_report = client.get("/api/report?date=2026-12-01&scope=daily")
    assert r_report.status_code == 200
    body = r_report.json()
    assert body["reflection"]["tomorrow_first"] == "오전 9시 회의 준비"
    assert body["analysis"]["goal_check"]["offline_total_min"] == 45

    # 개별 세션 삭제 테스트
    first_session_id = body["timeline"][0]["id"]
    r_del_item = client.delete(f"/api/sessions/item/{first_session_id}")
    assert r_del_item.status_code == 200
    assert r_del_item.json()["ok"] is True

    r_preview = client.get("/api/report/email-preview?date=2026-12-01&scope=daily")
    assert r_preview.status_code == 200
    assert "주간 팀회의" in r_preview.json()["html_body"]
