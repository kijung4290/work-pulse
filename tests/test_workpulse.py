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


def test_v13_morning_brief_idle_return_and_pre_mail_reminder():
    client = TestClient(app)

    # 1) 어제 회고의 '내일 먼저 할 일'이 다음 날 아침 브리핑으로 표시되고 완료 체크 가능
    STORE.save_reflection(
        date_str="2026-12-05",
        mood=4,
        done_well="문서 초안 완료",
        tomorrow_first="오전 9시 예산안 최종 검토",
    )
    r_next_day = client.get("/api/report?date=2026-12-06&scope=daily")
    assert r_next_day.status_code == 200
    brief = r_next_day.json()["morning_brief"]
    assert brief is not None
    assert brief["source_date"] == "2026-12-05"
    assert brief["text"] == "오전 9시 예산안 최종 검토"
    assert brief["done"] is False

    r_done = client.post("/api/reflection/2026-12-05/next-action-done", json={"done": True})
    assert r_done.status_code == 200
    assert r_done.json()["reflection"]["tomorrow_first_done"] is True

    # 2) 자리 비움 복귀 시 오프라인 업무 원클릭 편입
    from tracker import TRACKER
    t_start = datetime(2026, 12, 6, 14, 0, 0).timestamp()
    t_end = datetime(2026, 12, 6, 14, 35, 0).timestamp()
    prompt = TRACKER.record_idle_return_prompt(t_start, t_end)
    assert prompt is not None and prompt["minutes"] == 35

    r_conv = client.post(
        f"/api/idle-return/{prompt['id']}/convert",
        json={"kind": "회의", "title": "부서 협업 회의", "minutes": 35},
    )
    assert r_conv.status_code == 200
    assert r_conv.json()["converted"] is True
    ref_after = STORE.get_reflection("2026-12-06")
    assert any(o["title"] == "부서 협업 회의" and o["minutes"] == 35 for o in ref_after["offline_activities"])

    # 3) 예약 메일 발송 전 10초 회고 리마인더 트리거 확인
    SETTINGS.update({
        "schedule": {"enabled": True, "send_time": "17:50", "days": [0, 1, 2, 3, 4, 5, 6], "scope": "daily"},
        "nudges": {"pre_mail_reminder_enabled": True, "pre_mail_reminder_minutes": 15},
    })
    notified = []
    SCHEDULER.set_notifier(lambda title, msg: notified.append((title, msg)))
    try:
        # 2026-12-07은 회고가 비어 있음 -> 17:40 체크 시 리마인더 발동
        SCHEDULER.check_once(now=datetime(2026, 12, 7, 17, 40, 0))
        assert len(notified) >= 1
        assert "회고" in notified[0][0]
    finally:
        SCHEDULER.set_notifier(None)
        SCHEDULER.dismiss_reflection_reminder()


def test_v13_custom_categories_tags_worklog_and_monthly():
    client = TestClient(app)

    # 사용자 정의 카테고리 추가
    r_cat = client.post(
        "/api/categories",
        json={"name": "민원·사례관리", "color": "#0EA5E9", "description": "현장 상담 및 민원 응대"},
    )
    assert r_cat.status_code == 200
    assert any(c["id"] == "민원·사례관리" for c in r_cat.json()["categories"])

    # 프로젝트 #태그 추가
    r_tag = client.post(
        "/api/tags",
        json={"tag_name": "#2026예산", "match_type": "title", "pattern": "예산", "color": "#4F46E5"},
    )
    assert r_tag.status_code == 200
    tag_id = r_tag.json()["tag"]["id"]

    # 12월 여러 날짜 데이터 생성 (월간 히트맵 + 상관 인사이트 검증)
    for d_idx, (day_str, mood, dur_sec) in enumerate([
        ("2026-12-10", 5, 5400),
        ("2026-12-11", 4, 4800),
        ("2026-12-12", 2, 1800),
    ]):
        STORE.clear_date(day_str)
        ts = datetime.strptime(f"{day_str} 10:00:00", "%Y-%m-%d %H:%M:%S").timestamp()
        STORE.record_sample(
            ts=ts,
            duration_sec=dur_sec,
            active_input_sec=int(dur_sec * 0.8),
            app_name="EXCEL.EXE",
            app_display="Microsoft Excel",
            window_title=f"2026_예산집행표_{d_idx}.xlsx - Excel",
            work_item=f"2026_예산집행표_{d_idx}.xlsx",
            category="표·예산·데이터",
        )
        STORE.save_reflection(date_str=day_str, mood=mood, done_well=f"{day_str} 예산 정리 완료")

    # 리포트에서 #프로젝트 태그 집계 확인
    r_rep = client.get("/api/report?date=2026-12-10&scope=daily")
    assert r_rep.status_code == 200
    tags = r_rep.json()["analysis"]["tags"]
    assert any(t["tag"] == "2026예산" and t["seconds"] == 5400 for t in tags)

    # 업무일지 초안 (plain & markdown) 확인
    r_wl_plain = client.get("/api/export/worklog?date=2026-12-10&scope=daily&format=plain")
    assert r_wl_plain.status_code == 200
    assert "■ 1. 업무 유형별 수행 내역" in r_wl_plain.json()["content"]
    assert "#2026예산" in r_wl_plain.json()["content"]

    r_wl_md = client.get("/api/export/worklog?date=2026-12-10&scope=daily&format=markdown")
    assert r_wl_md.status_code == 200
    assert "## 1. 업무 유형별 수행 내역" in r_wl_md.json()["content"]

    # 월간 캘린더 & 달력별 일기록(작업·일기) 확인
    r_mon = client.get("/api/monthly?month=2026-12")
    assert r_mon.status_code == 200
    mon = r_mon.json()["monthly"]
    assert mon["year"] == 2026 and mon["month"] == 12
    assert mon["summary"]["active_days"] >= 3
    assert mon["summary"]["avg_mood"] is not None
    assert len(mon["insights"]) >= 1
    day10 = next(d for d in mon["days"] if d["date_str"] == "2026-12-10")
    assert day10["has_diary"] is True
    assert "예산 정리 완료" in day10["done_well"]
    assert len(day10["top_work_items"]) >= 1
    assert len(day10["top_categories"]) >= 1
    assert day10["first_active"] != "-"

    # 정리
    client.delete(f"/api/tags/{tag_id}")
    client.delete("/api/categories/민원·사례관리")


def test_v13_focus_timer_timed_pause_batch_backup_prune_and_local_ai():
    client = TestClient(app)
    from focus import FOCUS
    from tray import create_tray_icon_image

    # 1) 트레이 아이콘 상태별 생성 확인
    img_focus = create_tray_icon_image(paused=False, focusing=True)
    assert img_focus.size == (64, 64)

    # 2) 집중 세션 시작 -> 비핵심 창 방해 넛지 -> 종료 및 DB 기록 확인
    r_start = client.post("/api/focus/start", json={"minutes": 25, "label": "사업계획서 집중"})
    assert r_start.status_code == 200
    assert r_start.json()["focus"]["active"] is True

    nudges_fired = []
    cfg = SETTINGS.get()
    cfg["nudges"]["focus_distraction_enabled"] = True
    cfg["nudges"]["focus_distraction_seconds"] = 30
    msg = FOCUS.tick(
        elapsed_sec=35,
        category="소통·메일·협업",
        is_idle=False,
        cfg=cfg,
        notify_cb=lambda t, m: nudges_fired.append((t, m)),
    )
    assert msg is not None and len(nudges_fired) == 1
    assert FOCUS.snapshot()["distractions"] == 1

    r_stop = client.post("/api/focus/stop", json={"completed": True})
    assert r_stop.status_code == 200
    assert r_stop.json()["focus"]["active"] is False
    assert r_stop.json()["focus"]["today_completed_count"] >= 1

    # 3) 시간 한정 일시정지 (30분) & 재개
    r_pause = client.post("/api/tracking/toggle", json={"paused": True, "duration_min": 30})
    assert r_pause.status_code == 200
    assert r_pause.json()["paused"] is True
    assert r_pause.json()["live"]["paused_until_text"] is not None
    client.post("/api/tracking/toggle", json={"paused": False})

    # 4) 타임라인 일괄 분류 변경 & 일괄 삭제
    day = "2026-12-15"
    STORE.clear_date(day)
    t0 = datetime(2026, 12, 15, 11, 0, 0).timestamp()
    s1 = STORE.record_sample(
        ts=t0, duration_sec=300, app_name="notepad.exe", app_display="메모장",
        window_title="메모1.txt", work_item="메모1.txt", category="파일 정리·기타",
    )
    s2 = STORE.record_sample(
        ts=t0 + 400, duration_sec=300, app_name="notepad.exe", app_display="메모장",
        window_title="메모2.txt", work_item="메모2.txt", category="파일 정리·기타",
    )
    r_bcat = client.post("/api/sessions/batch-category", json={"ids": [s1, s2], "category": "문서·기안 작성"})
    assert r_bcat.status_code == 200 and r_bcat.json()["updated"] == 2
    r_bdel = client.post("/api/sessions/batch-delete", json={"ids": [s1, s2]})
    assert r_bdel.status_code == 200 and r_bdel.json()["deleted"] == 2

    # 5) 오래된 창 제목 보관 주기 정리 (시간 통계 유지 + 창 제목 익명화)
    old_day = "2024-01-10"
    old_ts = datetime(2024, 1, 10, 10, 0, 0).timestamp()
    STORE.record_sample(
        ts=old_ts, duration_sec=600, app_name="Hwp.exe", app_display="한컴오피스 한글",
        window_title="오래된_기밀_문서.hwpx", work_item="오래된_기밀_문서.hwpx", category="문서·기안 작성",
    )
    r_prune = client.post("/api/privacy/prune", json={"retention_days": 90})
    assert r_prune.status_code == 200 and r_prune.json()["pruned"] >= 1
    old_rows = STORE.get_sessions(old_day, old_day)
    assert old_rows[0]["duration_sec"] == 600
    assert old_rows[0]["window_title"] == ""
    assert old_rows[0]["work_item"] == "[보관 기간 경과 기록]"

    # 6) ZIP 백업 내보내기 및 복원 왕복 테스트
    r_exp = client.get("/api/backup/export?include_secrets=false")
    assert r_exp.status_code == 200
    assert r_exp.headers["content-type"] == "application/zip"
    zip_bytes = r_exp.content
    assert len(zip_bytes) > 100

    r_imp = client.post("/api/backup/import", content=zip_bytes, headers={"Content-Type": "application/zip"})
    assert r_imp.status_code == 200
    assert r_imp.json()["restored_db"] is True

    # 7) 선택형 로컬 Ollama AI (외부 주소 차단 + 로컬 모킹 응답 검증)
    from local_ai import _validate_local_endpoint
    try:
        _validate_local_endpoint("https://api.openai.com")
        assert False, "외부 클라우드 주소는 차단되어야 합니다."
    except ValueError:
        pass

    SETTINGS.update({"ai": {"enabled": True, "endpoint": "http://127.0.0.1:11434", "model": "llama3.2"}})
    class _FakeResp:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def read(self, *_a): return '{"response": "오늘 차분하게 집중하셨네요!"}'.encode("utf-8")

    with patch("local_ai.urlopen", return_value=_FakeResp()):
        r_ai = client.post("/api/ai/review", json={"date": "2026-12-10", "scope": "daily"})
        assert r_ai.status_code == 200
        assert "집중하셨네요" in r_ai.json()["review"]
    SETTINGS.update({"ai": {"enabled": False}})


def test_v13_background_auto_update_and_focus_deferral():
    from focus import FOCUS
    from updates import ReleaseInfo, UpdateManager

    fake_rel = ReleaseInfo(
        version="1.4.0",
        tag="v1.4.0",
        html_url="https://github.com/kijung4290/work-pulse/releases/tag/v1.4.0",
        asset_name="WorkPulse-Setup-1.4.0-x64.exe",
        download_url="https://github.com/kijung4290/work-pulse/releases/download/v1.4.0/WorkPulse-Setup-1.4.0-x64.exe",
        size=25000000,
        digest="a" * 64,
        notes="자동 업데이트 테스트",
    )

    mgr = UpdateManager()
    SETTINGS.update({"updates": {"auto_install": True}})
    with patch.dict(os.environ, {"WORKPULSE_FORCE_AUTO_UPDATE": "1"}), \
         patch("updates.fetch_latest_release", return_value=fake_rel), \
         patch.object(mgr, "start_install", return_value={"downloading": True}) as mock_install:
        # 1) 집중 세션 중에는 자동 재시작 보류
        FOCUS.start(minutes=25, label="집중 테스트")
        try:
            snap_busy = mgr.poll_once()
            assert mock_install.call_count == 0
            assert "대기 중" in snap_busy["status_text"]
        finally:
            FOCUS.stop(completed=False)

        # 2) 집중 세션 종료 후에는 자동 설치 즉시 시작
        mgr.poll_once()
        assert mock_install.call_count == 1
        assert mock_install.call_args.kwargs.get("auto") is True

        # 3) 같은 버전에 대해 무한 반복 시도하지 않음
        mgr.poll_once()
        assert mock_install.call_count == 1

    # 4) auto_install=False면 자동 설치하지 않음
    mgr2 = UpdateManager()
    SETTINGS.update({"updates": {"auto_install": False}})
    with patch.dict(os.environ, {"WORKPULSE_FORCE_AUTO_UPDATE": "1"}), \
         patch("updates.fetch_latest_release", return_value=fake_rel), \
         patch.object(mgr2, "start_install", return_value={"downloading": True}) as mock_install2:
        mgr2.poll_once()
        assert mock_install2.call_count == 0
    SETTINGS.update({"updates": {"auto_install": True}})


def test_v131_previous_day_last_work_first_boot_briefing():
    client = TestClient(app)
    from tracker import TRACKER

    prev_day = "2026-12-20"
    next_day = "2026-12-21"
    STORE.clear_date(prev_day)
    STORE.clear_date(next_day)
    STORE.set_meta("last_boot_brief_date", "")
    STORE.set_meta("dismissed_last_work_date", "")

    # 전날 17:40 예산안 작업 -> 18:05 최종 기안문 작성 -> 18:12 탐색기 3초 스침 후 PC 종료 시나리오
    STORE.record_sample(
        ts=datetime(2026, 12, 20, 17, 40, 0).timestamp(),
        duration_sec=900,
        app_name="EXCEL.EXE",
        app_display="Microsoft Excel",
        window_title="2026_예산안.xlsx - Excel",
        work_item="2026_예산안.xlsx",
        category="표·예산·데이터",
    )
    STORE.record_sample(
        ts=datetime(2026, 12, 20, 18, 0, 0).timestamp(),
        duration_sec=720,
        app_name="Hwp.exe",
        app_display="한컴오피스 한글",
        window_title="연말_결과보고서_최종.hwpx - 한컴오피스 한글",
        work_item="연말_결과보고서_최종.hwpx",
        category="문서·기안 작성",
    )
    STORE.record_sample(
        ts=datetime(2026, 12, 20, 18, 12, 5).timestamp(),
        duration_sec=3,
        app_name="explorer.exe",
        app_display="파일 탐색기",
        window_title="바탕 화면",
        work_item="바탕 화면",
        category="파일 정리·기타",
    )

    # 1) API 리포트에서 종료 시점 기준(18:12) 마지막 핵심 작업이 정확히 조회됨
    r_rep = client.get(f"/api/report?date={next_day}&scope=daily")
    assert r_rep.status_code == 200
    lw = r_rep.json()["last_work"]
    assert lw is not None
    assert lw["source_date"] == prev_day
    assert lw["ended_at"] == "18:12"
    assert lw["work_item"] == "연말_결과보고서_최종.hwpx"
    assert lw["app_display"] == "한컴오피스 한글"
    assert len(lw["recent_items"]) >= 2

    # 2) 그날 처음 PC를 켰을 때 1회만 트레이 알림이 발송되고, 같은 날 재호출 시 중복 발송되지 않음
    fired = []
    TRACKER.set_notifier(lambda t, m: fired.append((t, m)))
    try:
        res1 = TRACKER.notify_first_boot_brief(today_str=next_day)
        assert res1 is not None
        assert "18:12 종료 기준" in res1["message"]
        assert "연말_결과보고서_최종.hwpx" in res1["message"]
        assert len(fired) == 1

        # 같은 날 재실행/재부팅 시에는 중복 알림 없음
        res2 = TRACKER.notify_first_boot_brief(today_str=next_day)
        assert res2 is None
        assert len(fired) == 1
    finally:
        TRACKER.set_notifier(None)

    # 3) 대시보드 배너 닫기 API 확인
    r_dis = client.post("/api/nudges/dismiss-last-work", json={"date": next_day})
    assert r_dis.status_code == 200
    r_rep2 = client.get(f"/api/report?date={next_day}&scope=daily")
    assert r_rep2.json()["last_work_dismissed"] is True



def test_v132_reliability_security_classification_and_updates():
    client = TestClient(app)
    from focus import FOCUS
    from tracker import TRACKER
    from updates import cleanup_stale_installers, fetch_latest_release
    from urllib.error import HTTPError

    # 1) 웹메일·웹도구 서비스명 우선 분류 (제목에 '사업계획서'가 있어도 Gmail은 소통·메일·협업)
    _, cat_mail, _ = classify_activity("chrome.exe", "2026 사업계획서 검토 요청 - Gmail - Google Chrome")
    assert cat_mail == "소통·메일·협업"
    _, cat_sheets, _ = classify_activity("msedge.exe", "결과보고서 지표 - Google Sheets - Edge")
    assert cat_sheets == "표·예산·데이터"
    disp_herdr, cat_herdr, _ = classify_activity("herdr-app.exe", "Herdr")
    assert disp_herdr == "Herdr" and cat_herdr == "개발·자동화"

    # 2) 제목만 가리기(mask_only_keywords): 시간은 제외하지 않고 창 제목만 치환
    cfg_mask = SETTINGS.get()
    cfg_mask["privacy"]["mask_only_keywords"] = ["초기상담", "사례관리"]
    excluded, safe_app, safe_title = sanitize_activity("Hwp.exe", "홍길동_초기상담지.hwpx - 한컴오피스 한글", cfg_mask)
    assert excluded is False
    assert safe_app == "Hwp.exe"
    assert safe_title == "[민감 문서 보호됨]"

    # 3) 시간 한정 일시정지 시 tracking.enabled를 False로 영구 덮어쓰지 않고 paused_until_ts만 저장
    SETTINGS.update({"tracking": {"enabled": True}})
    TRACKER.set_paused(True, duration_min=30)
    assert TRACKER.is_paused() is True
    assert SETTINGS.get()["tracking"]["enabled"] is True
    assert float(STORE.get_meta("paused_until_ts", "0")) > 0
    TRACKER.set_paused(False)
    assert STORE.get_meta("paused_until_ts", "") == ""

    # 4) 상태 변경 콜백 (트레이 아이콘 동기화)
    events = []
    TRACKER.set_state_change_callback(lambda: events.append("tracker"))
    FOCUS.set_state_change_callback(lambda: events.append("focus"))
    try:
        TRACKER.set_paused(True, duration_min=15)
        TRACKER.set_paused(False)
        FOCUS.start(minutes=10, label="콜백 테스트")
        FOCUS.stop(completed=False)
        assert events.count("tracker") >= 2
        assert events.count("focus") >= 2
    finally:
        TRACKER.set_state_change_callback(None)
        FOCUS.set_state_change_callback(None)

    # 5) CSV 수식 인젝션 방어
    csv_day = "2026-12-22"
    STORE.clear_date(csv_day)
    STORE.record_sample(
        ts=datetime(2026, 12, 22, 10, 0, 0).timestamp(),
        duration_sec=120,
        app_name="EXCEL.EXE",
        app_display="Microsoft Excel",
        window_title="=CMD|' /C calc'!A0",
        work_item="+SUM(A1:A2)",
        category="표·예산·데이터",
    )
    csv_text = STORE.export_csv(csv_day, csv_day)
    assert "'=CMD" in csv_text
    assert "'+SUM(A1:A2)" in csv_text

    # 6) 로컬 API 외부 출처(CSRF) 차단 & 정상 로컬 출처 허용
    r_bad_origin = client.post(
        "/api/tracking/toggle",
        json={"paused": False},
        headers={"Origin": "https://evil.example.com"},
    )
    assert r_bad_origin.status_code == 403

    r_bad_fetch_site = client.post(
        "/api/tracking/toggle",
        json={"paused": False},
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert r_bad_fetch_site.status_code == 403

    r_ok_origin = client.post(
        "/api/tracking/toggle",
        json={"paused": False},
        headers={"Origin": "http://127.0.0.1:8795", "Sec-Fetch-Site": "same-origin"},
    )
    assert r_ok_origin.status_code == 200

    # 7) GitHub API ETag(304 Not Modified) 캐시 및 오래된 임시 설치파일 정리
    import updates as upd_mod
    payload_bytes = (
        '{"tag_name":"v1.9.0","draft":false,"prerelease":false,'
        '"html_url":"https://github.com/kijung4290/work-pulse/releases/tag/v1.9.0","assets":[]}'
    ).encode("utf-8")

    class _FakeResp200:
        headers = {"ETag": '"etag-test-1"'}
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def read(self, *_a): return payload_bytes

    upd_mod._LAST_ETAG = None
    upd_mod._LAST_RELEASE_PAYLOAD = None
    with patch.object(upd_mod._OPENER, "open", return_value=_FakeResp200()):
        rel1 = fetch_latest_release(current_version="1.3.2")
        assert rel1 is not None and rel1.version == "1.9.0"

    def _raise_304(req, timeout=12):
        assert req.get_header("If-none-match") == '"etag-test-1"'
        raise HTTPError(req.full_url, 304, "Not Modified", {}, None)

    with patch.object(upd_mod._OPENER, "open", side_effect=_raise_304):
        rel2 = fetch_latest_release(current_version="1.3.2")
        assert rel2 is not None and rel2.version == "1.9.0"

    # 오래된 임시 설치 파일 정리
    stale = Path(tempfile.gettempdir()) / "WorkPulse-0.0.1-teststale.exe"
    stale.write_bytes(b"stub")
    old_ts = datetime.now().timestamp() - 7200
    os.utime(stale, (old_ts, old_ts))
    removed = cleanup_stale_installers(max_age_sec=3600)
    assert removed >= 1 and not stale.exists()

    # 8) 무음 자동 업데이트 실행 시 AppMutex 해제 및 무인 설치 플래그 확인
    launched_args = []
    with patch("updates.release_app_mutex") as mock_rel_mutex, \
         patch("updates.subprocess.Popen", side_effect=lambda args, **kw: launched_args.append(args)):
        upd_mod.launch_silent_update(Path("C:/Temp/WorkPulse-Setup-1.3.3-x64.exe"))
        assert mock_rel_mutex.call_count == 1
        assert "/VERYSILENT" in launched_args[0]
        assert "/SUPPRESSMSGBOXES" in launched_args[0]
        assert "/CLOSEAPPLICATIONS" in launched_args[0]
        assert "/WORKPULSEUPDATE=1" in launched_args[0]


def test_v14_wave1_weekly_comparison_and_today_tasks_carryover():
    client = TestClient(app)

    # 1) 주간(최근 7일) vs 직전 7일 비교 검증
    prev_w_day = "2026-11-10"
    curr_w_day = "2026-11-17"
    STORE.clear_date(prev_w_day)
    STORE.clear_date(curr_w_day)
    STORE.record_sample(
        ts=datetime(2026, 11, 10, 10, 0, 0).timestamp(),
        duration_sec=2400,
        app_name="Hwp.exe",
        app_display="한컴오피스 한글",
        window_title="지난주_문서.hwpx",
        work_item="지난주_문서.hwpx",
        category="문서·기안 작성",
    )
    STORE.record_sample(
        ts=datetime(2026, 11, 17, 10, 0, 0).timestamp(),
        duration_sec=4800,
        app_name="Hwp.exe",
        app_display="한컴오피스 한글",
        window_title="이번주_문서.hwpx",
        work_item="이번주_문서.hwpx",
        category="문서·기안 작성",
    )
    r_wk = client.get("/api/report?date=2026-11-18&scope=weekly")
    assert r_wk.status_code == 200
    comp = r_wk.json()["analysis"]["comparison"]
    assert comp is not None
    assert comp["mode"] == "weekly_prev"
    assert "직전 7일 대비" in comp["summary_line"]

    # 2) 오늘 핵심 할 일 체크리스트 저장 + 미완료 어제 이월 + 업무일지/메일 포함 확인
    r_tasks = client.put(
        "/api/reflection/2026-11-17/tasks",
        json={
            "tasks": [
                {"id": "a1", "text": "예산 집행 검수 완료", "done": True},
                {"id": "a2", "text": "월간 실적표 발송", "done": False},
            ]
        },
    )
    assert r_tasks.status_code == 200
    assert len(r_tasks.json()["reflection"]["today_tasks"]) == 2

    # 다음 날(11-18) 조회 시 미완료 1건 이월 후보 노출
    r_next = client.get("/api/report?date=2026-11-18&scope=daily")
    assert r_next.status_code == 200
    co = r_next.json()["carryover"]
    assert co is not None and co["count"] == 1
    assert co["tasks"][0]["text"] == "월간 실적표 발송"

    # 원클릭 이월 실행
    r_do_co = client.post("/api/reflection/2026-11-18/carryover")
    assert r_do_co.status_code == 200
    assert r_do_co.json()["added"] == 1
    assert any(t["text"] == "월간 실적표 발송" for t in r_do_co.json()["reflection"]["today_tasks"])

    # 업무일지 초안 & 메일 미리보기에 할 일 체크리스트 반영 확인
    r_wl = client.get("/api/export/worklog?date=2026-11-17&scope=daily&format=markdown")
    assert r_wl.status_code == 200
    assert "[x] 예산 집행 검수 완료" in r_wl.json()["content"]
    assert "[ ] 월간 실적표 발송" in r_wl.json()["content"]

    r_mail = client.get("/api/report/email-preview?date=2026-11-17&scope=daily")
    assert r_mail.status_code == 200
    assert "예산 집행 검수 완료" in r_mail.json()["html_body"]


def test_v14_wave2_interruption_drivers_web_services_and_focus_history():
    from analyzer import extract_web_service

    client = TestClient(app)

    # 1) extract_web_service 단위 검증 (브라우저 서비스 추출 · 민감문서 보호 · 비브라우저 제외)
    assert extract_web_service("Hwp.exe", "사업계획서.hwpx") is None
    assert extract_web_service("chrome.exe", "받은편지함 (3) - Gmail - Google Chrome") == "Gmail"
    assert extract_web_service("msedge.exe", "희망이음 사회보장정보시스템 - Microsoft Edge") == "희망이음"
    assert extract_web_service("chrome.exe", "[민감 문서 보호됨]") == "보호된 웹 페이지"
    assert extract_web_service("chrome.exe", "새 탭 - Google Chrome") == "새 탭 · 기타"
    assert extract_web_service("whale.exe", "2026 복지 정책 안내 - 서울시복지재단 - Naver Whale") == "서울시복지재단"

    # 2) 컨텍스트 스위칭 방해 요인 Top 3 + 브라우저 웹 서비스 집계
    day = "2026-11-20"
    STORE.clear_date(day)
    base_ts = datetime(2026, 11, 20, 9, 0, 0).timestamp()

    seq = [
        # (offset_sec, dur, app, disp, title, item, cat)
        (0, 900, "Hwp.exe", "한컴오피스 한글", "2026_사업계획서.hwpx", "2026_사업계획서.hwpx", "문서·기안 작성"),
        (900, 120, "KakaoTalk.exe", "카카오톡", "카카오톡", "카카오톡", "소통·메일·협업"),
        (1020, 900, "Hwp.exe", "한컴오피스 한글", "2026_사업계획서.hwpx", "2026_사업계획서.hwpx", "문서·기안 작성"),
        (1920, 180, "KakaoTalk.exe", "카카오톡", "카카오톡", "카카오톡", "소통·메일·협업"),
        (2100, 600, "chrome.exe", "Chrome", "희망이음 급여정산 - Google Chrome", "희망이음 급여정산", "행정·업무 시스템"),
        (2700, 240, "chrome.exe", "Chrome", "받은편지함 - Gmail - Google Chrome", "받은편지함 - Gmail", "소통·메일·협업"),
        (2940, 600, "code.exe", "VS Code", "workpulse.py - VS Code", "workpulse.py", "개발·자동화"),
        (3540, 300, "chrome.exe", "Chrome", "로파이 음악 - YouTube - Google Chrome", "로파이 음악 - YouTube", "자료 조사·웹"),
        (3840, 600, "chrome.exe", "Chrome", "kijung4290/work-pulse - GitHub - Google Chrome", "kijung4290/work-pulse - GitHub", "개발·자동화"),
    ]
    for off, dur, app_n, disp, title, item, cat in seq:
        STORE.record_sample(
            ts=base_ts + off,
            duration_sec=dur,
            app_name=app_n,
            app_display=disp,
            window_title=title,
            work_item=item,
            category=cat,
        )

    r_rep = client.get(f"/api/report?date={day}&scope=daily")
    assert r_rep.status_code == 200
    analysis = r_rep.json()["analysis"]

    drivers = analysis["interruption_drivers"]
    assert len(drivers) == 3
    assert drivers[0]["label"] == "카카오톡"
    assert drivers[0]["count"] == 2
    assert drivers[0]["bounce_count"] == 2
    assert drivers[0]["avg_stay_sec"] == 150
    driver_labels = {d["label"] for d in drivers}
    assert {"카카오톡", "Gmail", "YouTube"} == driver_labels
    assert analysis["rhythm"]["interruption_count"] == 4
    assert any("카카오톡" in tip for tip in analysis["coaching_tips"])

    # 브라우저 웹 서비스 집계 검증
    web_svcs = analysis["web_services"]
    svc_names = [w["service"] for w in web_svcs]
    assert set(svc_names) == {"희망이음", "GitHub", "YouTube", "Gmail"}
    assert analysis["web_total_sec"] == 600 + 240 + 300 + 600

    # 메일 미리보기에 방해 요인 Top 3 포함 확인
    r_mail = client.get(f"/api/report/email-preview?date={day}&scope=daily")
    assert r_mail.status_code == 200
    assert "핵심 업무 중 주요 전환 요인 Top 3" in r_mail.json()["plain_text"]
    assert "카카오톡" in r_mail.json()["html_body"]

    # 3) 집중 세션 통계 및 개별 삭제 API 검증
    f1 = STORE.add_focus_session(
        date_str=day,
        label="사업계획서 초안 집중",
        planned_min=25,
        actual_sec=1500,
        distractions=1,
        completed=True,
        started_at=f"{day} 09:00:00",
        ended_at=f"{day} 09:25:00",
    )
    f2 = STORE.add_focus_session(
        date_str=day,
        label="예산표 검토",
        planned_min=50,
        actual_sec=900,
        distractions=3,
        completed=False,
        started_at=f"{day} 10:00:00",
        ended_at=f"{day} 10:15:00",
    )

    r_rep2 = client.get(f"/api/report?date={day}&scope=daily")
    assert r_rep2.status_code == 200
    fsum = r_rep2.json()["focus_summary"]
    assert fsum["total_count"] == 2
    assert fsum["completed_count"] == 1
    assert fsum["completion_rate_pct"] == 50.0
    assert fsum["total_actual_sec"] == 2400
    assert fsum["total_distractions"] == 4

    r_del = client.delete(f"/api/focus/{f2['id']}")
    assert r_del.status_code == 200 and r_del.json()["ok"] is True

    r_rep3 = client.get(f"/api/report?date={day}&scope=daily")
    fsum2 = r_rep3.json()["focus_summary"]
    assert fsum2["total_count"] == 1
    assert fsum2["completed_count"] == 1
    assert fsum2["completion_rate_pct"] == 100.0
    assert len(r_rep3.json()["focus_sessions"]) == 1
    assert r_rep3.json()["focus_sessions"][0]["id"] == f1["id"]


def test_v14_wave3_midnight_split_reflection_search_print_report_and_vacuum():
    client = TestClient(app)

    # 1) 자정(00:00:00) 경계를 넘는 세션 자동 날짜 분할 검증
    day_before = "2026-10-31"
    day_after = "2026-11-01"
    STORE.clear_date(day_before)
    STORE.clear_date(day_after)

    start_ts = datetime(2026, 10, 31, 23, 55, 0).timestamp()
    STORE.record_sample(
        ts=start_ts,
        duration_sec=600,  # 23:55 ~ 00:05 (전날 300초 + 다음날 300초)
        app_name="Hwp.exe",
        app_display="한컴오피스 한글",
        window_title="야간_보고서.hwpx",
        work_item="야간_보고서.hwpx",
        category="문서·기안 작성",
        active_input_sec=400,
    )
    s_before = STORE.get_sessions(day_before, day_before, include_idle=False)
    s_after = STORE.get_sessions(day_after, day_after, include_idle=False)
    assert len(s_before) == 1 and s_before[0]["duration_sec"] == 300
    assert len(s_after) == 1 and s_after[0]["duration_sec"] == 300
    assert s_before[0]["active_input_sec"] + s_after[0]["active_input_sec"] == 400

    # 2) 전체 과거 회고·일기장 키워드 검색 API 검증
    STORE.save_reflection(
        date_str=day_before,
        mood=4,
        done_well="야간 사업계획서 마감을 깔끔히 끝냈다.",
        tomorrow_first="예산 승인 결재 올리기",
        offline_activities=[{"kind": "회의", "title": "지역사회보장협의체 간담회", "minutes": 45}],
        today_tasks=[{"id": "k1", "text": "특수키워드_결산검토", "done": True}],
    )
    r_all = client.get("/api/reflections/search")
    assert r_all.status_code == 200 and r_all.json()["count"] >= 1

    r_kw1 = client.get("/api/reflections/search?q=지역사회보장협의체")
    assert r_kw1.status_code == 200
    assert any(it["date_str"] == day_before for it in r_kw1.json()["items"])

    r_kw2 = client.get("/api/reflections/search?q=특수키워드_결산검토")
    assert r_kw2.status_code == 200
    assert any(it["date_str"] == day_before for it in r_kw2.json()["items"])

    # 3) 인쇄/PDF용 독립형 HTML 리포트 내보내기 (일간 / 주간 / 월간)
    r_daily = client.get(f"/api/export/report-html?date={day_before}&scope=daily")
    assert r_daily.status_code == 200
    assert "text/html" in r_daily.headers.get("content-type", "")
    assert "야간_보고서.hwpx" in r_daily.text
    assert "특수키워드_결산검토" in r_daily.text
    assert "@media print" in r_daily.text

    r_weekly = client.get(f"/api/export/report-html?date={day_after}&scope=weekly")
    assert r_weekly.status_code == 200
    assert "주간(최근 7일) 업무 리포트" in r_weekly.text

    r_monthly = client.get("/api/export/report-html?scope=monthly&month=2026-10")
    assert r_monthly.status_code == 200
    assert "2026년 10월 월간 업무 리포트" in r_monthly.text

    # 4) DB 용량/건강 통계 및 VACUUM 최적화 API 검증
    r_stats = client.get("/api/system/db-stats")
    assert r_stats.status_code == 200
    st = r_stats.json()["stats"]
    assert st["db_bytes"] > 0
    assert st["total_sessions"] >= 2
    assert st["total_reflections"] >= 1

    r_vac = client.post("/api/system/vacuum")
    assert r_vac.status_code == 200
    vac = r_vac.json()
    assert vac["ok"] is True
    assert vac["after_bytes"] > 0
    assert vac["stats"]["total_sessions"] >= 2


def test_v14_wave4_csrf_protection_and_release_consistency():
    from updates import VERSION

    client = TestClient(app)

    # 1) 버전 정합성 확인 (updates.py == /api/status == index.html 치환)
    assert VERSION >= "1.4.0"
    r_st = client.get("/api/status")
    assert r_st.status_code == 200
    assert r_st.json()["version"] == VERSION
    r_idx = client.get("/")
    assert r_idx.status_code == 200
    assert f"v{VERSION}" in r_idx.text
    assert "__VERSION__" not in r_idx.text

    # 2) Wave 1~3 신규 변경 API들도 외부 출처(CSRF) 요청을 모두 403으로 차단
    evil = {"Origin": "https://evil.example"}
    assert client.put("/api/reflection/2026-11-20/tasks", json={"tasks": []}, headers=evil).status_code == 403
    assert client.post("/api/reflection/2026-11-20/carryover", headers=evil).status_code == 403
    assert client.delete("/api/focus/999999", headers=evil).status_code == 403
    assert client.post("/api/system/vacuum", headers=evil).status_code == 403


def test_v141_reliability_caching_date_validation_and_ai_prompt():
    import time
    from focus import FOCUS
    from local_ai import build_ai_prompt

    client = TestClient(app)

    # 1) 잘못된 날짜 형식(YYYY-MM-DD 외) 400 방어 검증
    assert client.get("/api/reflection/not-a-date").status_code == 400
    assert client.put("/api/reflection/2026-99-99/tasks", json={"tasks": []}).status_code == 400
    assert client.post("/api/reflection/bad-date/carryover").status_code == 400
    assert client.delete("/api/sessions/20261120").status_code == 400

    # 2) custom_rules / custom_categories 캐시 히트 및 변경 시 즉시 무효화 검증
    r1 = STORE.list_custom_rules()
    assert STORE._rules_cache is not None
    added = STORE.add_custom_rule("title", "캐시검증키워드_v141", "개발·자동화", "테스트")
    assert STORE._rules_cache is None
    r2 = STORE.list_custom_rules()
    assert any(x["id"] == added["id"] for x in r2)
    assert STORE.delete_custom_rule(added["id"]) is True
    assert STORE._rules_cache is None
    assert not any(x["id"] == added["id"] for x in STORE.list_custom_rules())

    c_added = STORE.add_custom_category("캐시테스트유형", "#0EA5E9", "임시")
    assert STORE._cats_cache is None
    assert any(c["name"] == "캐시테스트유형" for c in STORE.list_custom_categories())
    assert STORE.delete_custom_category(c_added["name"]) is True
    assert STORE._cats_cache is None
    assert not any(c["name"] == "캐시테스트유형" for c in STORE.list_custom_categories())

    # 3) FocusManager 락 해제 후 콜백 호출 및 snapshot 만료 시 상태 변경 콜백 발송 검증
    cb_events: list[str] = []

    def _safe_cb():
        # 콜백 내부에서 FOCUS.is_active()를 재진입 호출해도 데드락이 없어야 함
        cb_events.append(f"active={FOCUS.is_active()}")

    FOCUS.set_state_change_callback(_safe_cb)
    try:
        FOCUS.start(minutes=1, label="만료 콜백 테스트")
        FOCUS._ends_ts = time.time() - 5  # 즉시 만료 시뮬레이션
        snap = FOCUS.snapshot()
        assert snap["active"] is False
        assert any(e == "active=False" for e in cb_events)
    finally:
        FOCUS.set_state_change_callback(None)

    # 4) 월간 캘린더에 today_tasks 포함 & 로컬 AI 프롬프트에 v1.4 신호 포함 확인
    day = "2026-10-15"
    STORE.save_today_tasks(day, [{"id": "m1", "text": "캘린더 할 일 연동 테스트", "done": True}])
    r_mon = client.get("/api/monthly?month=2026-10")
    assert r_mon.status_code == 200
    d_obj = next(d for d in r_mon.json()["monthly"]["days"] if d["date_str"] == day)
    assert any(t["text"] == "캘린더 할 일 연동 테스트" for t in d_obj["today_tasks"])

    prompt = build_ai_prompt(
        {
            "start_date": day,
            "end_date": day,
            "total_active_text": "3시간",
            "goal_check": {"offline_total_text": "0분", "goal_progress_pct": 75.0},
            "rhythm": {"rhythm_grade": "안정적 흐름", "deep_work_text": "1시간", "switches_per_hour": 6.0, "golden_hour_text": "10:00 ~ 11:00"},
            "categories": [],
            "tags": [],
            "top_work_items": [],
            "interruption_drivers": [{"label": "카카오톡", "count": 3, "avg_stay_text": "1분"}],
            "web_services": [{"service": "희망이음", "duration_text": "40분"}],
        },
        {"today_tasks": [{"text": "민감 010-1234-5678 확인", "done": True}], "done_well": "", "tomorrow_first": "", "offline_activities": []},
    )
    assert "카카오톡(3회" in prompt
    assert "희망이음(40분)" in prompt
    assert "[연락처 보호]" in prompt
    assert "010-1234-5678" not in prompt



