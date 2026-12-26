"""
워크펄스(WorkPulse) · 로컬 FastAPI 웹 서버 및 REST API (v1.4.0)
- 127.0.0.1 로컬 전용 바인딩 (외부 노출 없음) + 로컬 출처 CSRF 검증 미들웨어
- 대시보드 UI 서빙 (Cache-Control: no-store + 버전 쿼리로 업데이트 직후 캐시 무효화)
- v1.4.0: 주간 전기 대비 비교, 오늘의 핵심 할 일 체크리스트(어제 이월), Ctrl+K 빠른 명령 팔레트,
  컨텍스트 스위칭 방해 요인 Top 3, 브라우저 웹 서비스별 집계, 집중 세션 기록·통계,
  인쇄/PDF 정식 리포트(일간·주간·월간), 일기장 모아보기·전체 회고 검색, 자정 넘김 분할 & DB VACUUM
"""

from __future__ import annotations

import os
import sys
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from analyzer import (
    analyze_month,
    build_printable_report_html,
    build_worklog_draft,
    get_all_categories,
    summarize_focus_sessions,
)
from autostart import is_autostart_enabled, set_autostart
from config import SETTINGS, get_data_dir
from focus import FOCUS
from local_ai import generate_local_ai_review, list_ollama_models
from mailer import (
    SMTP_PRESETS,
    build_context_analysis,
    build_report_email,
    resolve_report_range,
    send_test_email,
    send_work_report,
)
from scheduler import SCHEDULER
from storage import STORE
from tracker import TRACKER
from updates import UPDATER, VERSION


def _resource_root() -> Path:
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        return Path(bundle)
    return Path(__file__).resolve().parent


PUBLIC_DIR = _resource_root() / "public"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if os.environ.get("WORKPULSE_DISABLE_BG", "") != "1":
        TRACKER.start()
        SCHEDULER.start()
    yield
    if os.environ.get("WORKPULSE_DISABLE_BG", "") != "1":
        TRACKER.stop()
        SCHEDULER.stop()


app = FastAPI(title="WorkPulse Local Server", version=VERSION, lifespan=lifespan)


_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "testserver"}


def _extract_hostname(raw: str) -> str:
    val = (raw or "").strip()
    if not val:
        return ""
    if "://" in val:
        return (urlsplit(val).hostname or "").lower()
    return (urlsplit(f"http://{val}").hostname or "").lower()


@app.middleware("http")
async def _protect_local_origin(request: Request, call_next):
    host = _extract_hostname(request.headers.get("host", ""))
    if host and host not in _LOCAL_HOSTS:
        return JSONResponse(
            {"detail": "로컬 주소(127.0.0.1/localhost)에서만 접근할 수 있습니다."},
            status_code=403,
        )

    if request.method in {"POST", "PUT", "DELETE", "PATCH"}:
        sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
        if sec_fetch_site and sec_fetch_site not in {"same-origin", "same-site", "none"}:
            return JSONResponse(
                {"detail": "외부 출처에서의 요청은 보안상 차단되었습니다."},
                status_code=403,
            )
        origin = request.headers.get("origin")
        referer = request.headers.get("referer")
        if origin:
            if _extract_hostname(origin) not in _LOCAL_HOSTS:
                return JSONResponse(
                    {"detail": "외부 출처(Origin)에서의 변경 요청은 보안상 차단되었습니다."},
                    status_code=403,
                )
        elif referer:
            if _extract_hostname(referer) not in _LOCAL_HOSTS:
                return JSONResponse(
                    {"detail": "외부 출처(Referer)에서의 변경 요청은 보안상 차단되었습니다."},
                    status_code=403,
                )

    resp = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/") or request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        resp.headers["Pragma"] = "no-cache"
    return resp


if PUBLIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(PUBLIC_DIR)), name="static")


def _all_categories() -> List[Dict[str, Any]]:
    return get_all_categories(STORE.list_custom_categories())


@app.get("/", response_class=HTMLResponse)
def index_page() -> HTMLResponse:
    index_file = PUBLIC_DIR / "index.html"
    if not index_file.exists():
        return HTMLResponse("<h1>WorkPulse UI 파일을 찾을 수 없습니다.</h1>", status_code=500)
    html_text = index_file.read_text(encoding="utf-8").replace("__VERSION__", VERSION)
    return HTMLResponse(html_text)


@app.get("/favicon.ico")
def favicon() -> Response:
    ico = _resource_root() / "assets" / "app.ico"
    if ico.exists():
        return Response(content=ico.read_bytes(), media_type="image/x-icon")
    return Response(status_code=204)


@app.get("/api/status")
def api_status() -> Dict[str, Any]:
    today = datetime.now().strftime("%Y-%m-%d")
    sched_st = SCHEDULER.status()
    nudges = TRACKER.nudges_snapshot()
    nudges["reflection_reminder"] = sched_st.get("reflection_reminder")
    return {
        "ok": True,
        "version": VERSION,
        "data_dir": str(get_data_dir()),
        "live": TRACKER.snapshot(),
        "paused": TRACKER.is_paused(),
        "focus": FOCUS.snapshot(),
        "nudges": nudges,
        "morning_brief": STORE.get_latest_morning_brief(today),
        "last_work": STORE.get_last_work_summary(today),
        "last_work_dismissed": TRACKER.is_last_work_dismissed(today),
        "scheduler": sched_st,
        "autostart": is_autostart_enabled(),
        "updater": UPDATER.snapshot(),
        "categories": _all_categories(),
        "tags": STORE.list_project_tags(),
        "smtp_presets": SMTP_PRESETS,
        "today": today,
    }


class ToggleTrackingReq(BaseModel):
    paused: bool
    duration_min: Optional[int] = None


@app.post("/api/tracking/toggle")
def api_toggle_tracking(body: ToggleTrackingReq) -> Dict[str, Any]:
    snap = TRACKER.set_paused(body.paused, duration_min=body.duration_min)
    return {"ok": True, "paused": TRACKER.is_paused(), "live": snap}


@app.get("/api/report")
def api_report(
    date: Optional[str] = Query(default=None),
    scope: str = Query(default="daily"),
) -> Dict[str, Any]:
    target = date or datetime.now().strftime("%Y-%m-%d")
    try:
        analysis, reflection, sessions = build_context_analysis(scope=scope, target_date=target)
    except ValueError:
        raise HTTPException(status_code=400, detail="날짜 형식이 올바르지 않습니다 (YYYY-MM-DD).")

    timeline = []
    for s in reversed(sessions[-400:]):
        timeline.append({
            **s,
            "start_time": datetime.fromtimestamp(float(s["start_ts"])).strftime("%H:%M:%S"),
            "end_time": datetime.fromtimestamp(float(s["end_ts"])).strftime("%H:%M:%S"),
        })

    morning_brief = STORE.get_latest_morning_brief(target) if scope == "daily" else None
    last_work = STORE.get_last_work_summary(target) if scope == "daily" else None
    last_work_dismissed = TRACKER.is_last_work_dismissed(target) if scope == "daily" else False
    carryover = STORE.get_pending_carryover_tasks(target) if scope == "daily" else None
    focus_sessions = STORE.list_focus_sessions(analysis["start_date"], analysis["end_date"])
    focus_summary = summarize_focus_sessions(focus_sessions)

    return {
        "ok": True,
        "scope": scope,
        "analysis": analysis,
        "reflection": reflection,
        "morning_brief": morning_brief,
        "last_work": last_work,
        "last_work_dismissed": last_work_dismissed,
        "carryover": carryover,
        "focus_sessions": focus_sessions,
        "focus_summary": focus_summary,
        "timeline": timeline,
        "available_dates": STORE.get_available_dates(limit=90),
    }


@app.get("/api/monthly")
def api_monthly(month: Optional[str] = Query(default=None)) -> Dict[str, Any]:
    now = datetime.now()
    if month:
        try:
            parts = month.strip().split("-")
            year, mon = int(parts[0]), int(parts[1])
            if not (2000 <= year <= 2100 and 1 <= mon <= 12):
                raise ValueError
        except Exception:
            raise HTTPException(status_code=400, detail="월 형식이 올바르지 않습니다 (YYYY-MM).")
    else:
        year, mon = now.year, now.month

    _, _, sessions, ref_map, focus_list = STORE.get_month_bundle(year, mon)
    monthly = analyze_month(
        year,
        mon,
        sessions,
        ref_map,
        focus_list,
        goals=SETTINGS.get().get("goals"),
        custom_categories=STORE.list_custom_categories(),
    )
    return {"ok": True, "monthly": monthly}


@app.get("/api/export/worklog")
def api_export_worklog(
    date: Optional[str] = Query(default=None),
    scope: str = Query(default="daily"),
    format: str = Query(default="plain"),
) -> Dict[str, Any]:
    target = date or datetime.now().strftime("%Y-%m-%d")
    fmt = "markdown" if format == "markdown" else "plain"
    cfg = SETTINGS.get()
    try:
        analysis, reflection, _ = build_context_analysis(scope=scope, target_date=target, cfg=cfg)
    except ValueError:
        raise HTTPException(status_code=400, detail="날짜 형식이 올바르지 않습니다 (YYYY-MM-DD).")
    draft = build_worklog_draft(analysis, reflection, cfg, scope=scope, fmt=fmt)
    return {"ok": True, **draft}


@app.get("/api/export/report-html", response_class=HTMLResponse)
def api_export_report_html(
    date: Optional[str] = Query(default=None),
    scope: str = Query(default="daily"),
    month: Optional[str] = Query(default=None),
) -> HTMLResponse:
    cfg = SETTINGS.get()
    sc = (scope or "daily").strip().lower()
    if sc == "monthly":
        now = datetime.now()
        raw_m = (month or (date[:7] if date and len(date) >= 7 else "")).strip()
        if raw_m:
            try:
                parts = raw_m.split("-")
                year, mon = int(parts[0]), int(parts[1])
                if not (2000 <= year <= 2100 and 1 <= mon <= 12):
                    raise ValueError
            except Exception:
                raise HTTPException(status_code=400, detail="월 형식이 올바르지 않습니다 (YYYY-MM).")
        else:
            year, mon = now.year, now.month
        _, _, sessions, ref_map, focus_list = STORE.get_month_bundle(year, mon)
        monthly = analyze_month(
            year,
            mon,
            sessions,
            ref_map,
            focus_list,
            goals=cfg.get("goals"),
            custom_categories=STORE.list_custom_categories(),
        )
        html_doc = build_printable_report_html(monthly, None, cfg, scope="monthly")
        return HTMLResponse(content=html_doc)

    target = date or datetime.now().strftime("%Y-%m-%d")
    use_scope = "weekly" if sc == "weekly" else "daily"
    try:
        analysis, reflection, _ = build_context_analysis(scope=use_scope, target_date=target, cfg=cfg)
    except ValueError:
        raise HTTPException(status_code=400, detail="날짜 형식이 올바르지 않습니다 (YYYY-MM-DD).")
    focus_list = STORE.list_focus_sessions(analysis["start_date"], analysis["end_date"])
    html_doc = build_printable_report_html(
        analysis,
        reflection,
        cfg,
        scope=use_scope,
        focus_summary=summarize_focus_sessions(focus_list),
    )
    return HTMLResponse(content=html_doc)


@app.get("/api/report/email-preview")
def api_email_preview(
    date: Optional[str] = Query(default=None),
    scope: str = Query(default="daily"),
) -> Dict[str, Any]:
    target = date or datetime.now().strftime("%Y-%m-%d")
    cfg = SETTINGS.get()
    analysis, reflection, _ = build_context_analysis(scope=scope, target_date=target, cfg=cfg)
    subject, plain_text, html_body = build_report_email(analysis, cfg, scope=scope, reflection=reflection)
    date_range = (
        analysis["start_date"]
        if analysis["start_date"] == analysis["end_date"]
        else f"{analysis['start_date']} ~ {analysis['end_date']}"
    )
    return {
        "ok": True,
        "subject": subject,
        "plain_text": plain_text,
        "html_body": html_body,
        "date_range": date_range,
    }


class ReflectionReq(BaseModel):
    mood: int = 0
    done_well: str = ""
    tomorrow_first: str = ""
    offline_activities: list[Dict[str, Any]] = []
    today_tasks: Optional[list[Dict[str, Any]]] = None


class TodayTasksReq(BaseModel):
    tasks: list[Dict[str, Any]] = []


class NextActionDoneReq(BaseModel):
    done: bool


@app.get("/api/reflections/search")
def api_search_reflections(
    q: str = Query(default=""),
    limit: int = Query(default=80, ge=1, le=300),
) -> Dict[str, Any]:
    items = STORE.search_reflections(query=q, limit=limit)
    return {"ok": True, "query": q, "count": len(items), "items": items}


def _validate_date_str(date_str: str) -> str:
    clean = (date_str or "").strip()
    try:
        datetime.strptime(clean, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=400, detail="날짜 형식이 올바르지 않습니다 (YYYY-MM-DD).")
    return clean


@app.get("/api/reflection/{date_str}")
def api_get_reflection(date_str: str) -> Dict[str, Any]:
    return {"ok": True, "reflection": STORE.get_reflection(_validate_date_str(date_str))}


@app.put("/api/reflection/{date_str}")
def api_save_reflection(date_str: str, body: ReflectionReq) -> Dict[str, Any]:
    valid_date = _validate_date_str(date_str)
    saved = STORE.save_reflection(
        date_str=valid_date,
        mood=body.mood,
        done_well=body.done_well,
        tomorrow_first=body.tomorrow_first,
        offline_activities=body.offline_activities,
        today_tasks=body.today_tasks,
    )
    if body.done_well or body.mood > 0:
        SCHEDULER.dismiss_reflection_reminder()
    return {"ok": True, "reflection": saved}


@app.put("/api/reflection/{date_str}/tasks")
def api_save_today_tasks(date_str: str, body: TodayTasksReq) -> Dict[str, Any]:
    saved = STORE.save_today_tasks(_validate_date_str(date_str), body.tasks)
    return {"ok": True, "reflection": saved}


@app.post("/api/reflection/{date_str}/carryover")
def api_carryover_tasks(date_str: str) -> Dict[str, Any]:
    return STORE.carryover_tasks(_validate_date_str(date_str))


@app.post("/api/reflection/{source_date}/next-action-done")
def api_toggle_next_action_done(source_date: str, body: NextActionDoneReq) -> Dict[str, Any]:
    saved = STORE.set_tomorrow_first_done(_validate_date_str(source_date), body.done)
    return {"ok": True, "reflection": saved}


@app.get("/api/export/csv")
def api_export_csv(
    date: Optional[str] = Query(default=None),
    scope: str = Query(default="daily"),
) -> Response:
    target = date or datetime.now().strftime("%Y-%m-%d")
    start_d, end_d = resolve_report_range(scope, target)
    csv_text = STORE.export_csv(start_d, end_d)
    filename = f"workpulse_{start_d}.csv" if start_d == end_d else f"workpulse_{start_d}_{end_d}.csv"
    return PlainTextResponse(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


class BatchIdsReq(BaseModel):
    ids: List[int]


class BatchCategoryReq(BaseModel):
    ids: List[int]
    category: str


@app.delete("/api/sessions/item/{session_id}")
def api_delete_session_item(session_id: int) -> Dict[str, Any]:
    ok = STORE.delete_session(session_id)
    return {"ok": ok}


@app.post("/api/sessions/batch-delete")
def api_batch_delete_sessions(body: BatchIdsReq) -> Dict[str, Any]:
    deleted = STORE.delete_sessions_batch(body.ids)
    return {"ok": True, "deleted": deleted}


@app.post("/api/sessions/batch-category")
def api_batch_category_sessions(body: BatchCategoryReq) -> Dict[str, Any]:
    updated = STORE.update_sessions_category_batch(body.ids, body.category)
    return {"ok": True, "updated": updated}


@app.delete("/api/sessions/{date_str}")
def api_clear_date(date_str: str) -> Dict[str, Any]:
    deleted = STORE.clear_date(_validate_date_str(date_str))
    return {"ok": True, "deleted": deleted}


# --- 집중 세션(딥워크/포모도로) ---

class FocusStartReq(BaseModel):
    minutes: int = 25
    label: str = ""


class FocusStopReq(BaseModel):
    completed: bool = False


@app.get("/api/focus")
def api_focus_status() -> Dict[str, Any]:
    return {"ok": True, "focus": FOCUS.snapshot()}


@app.post("/api/focus/start")
def api_focus_start(body: FocusStartReq) -> Dict[str, Any]:
    snap = FOCUS.start(minutes=body.minutes, label=body.label)
    return {"ok": True, "focus": snap}


@app.post("/api/focus/stop")
def api_focus_stop(body: Optional[FocusStopReq] = None) -> Dict[str, Any]:
    snap = FOCUS.stop(completed=bool(body.completed) if body else False)
    return {"ok": True, "focus": snap}


@app.delete("/api/focus/{session_id}")
def api_focus_delete(session_id: int) -> Dict[str, Any]:
    ok = STORE.delete_focus_session(session_id)
    return {"ok": ok}


# --- 자리 비움 복귀 & 웰빙 휴식 알림 ---

class IdleConvertReq(BaseModel):
    kind: str = "회의"
    title: str = ""
    minutes: Optional[int] = None


@app.post("/api/idle-return/{prompt_id}/convert")
def api_idle_return_convert(prompt_id: str, body: IdleConvertReq) -> Dict[str, Any]:
    res = TRACKER.resolve_idle_return(
        prompt_id,
        convert=True,
        kind=body.kind,
        title=body.title,
        minutes=body.minutes,
    )
    if not res.get("ok"):
        raise HTTPException(status_code=404, detail=res.get("message", "알림을 찾을 수 없습니다."))
    return res


@app.post("/api/idle-return/{prompt_id}/dismiss")
def api_idle_return_dismiss(prompt_id: str) -> Dict[str, Any]:
    return TRACKER.resolve_idle_return(prompt_id, convert=False)


@app.post("/api/wellness/ack-break")
def api_wellness_ack_break() -> Dict[str, Any]:
    return TRACKER.ack_break()


@app.post("/api/nudges/dismiss-reminder")
def api_dismiss_reminder() -> Dict[str, Any]:
    SCHEDULER.dismiss_reflection_reminder()
    return {"ok": True}


class DismissLastWorkReq(BaseModel):
    date: Optional[str] = None


@app.post("/api/nudges/dismiss-last-work")
def api_dismiss_last_work(body: Optional[DismissLastWorkReq] = None) -> Dict[str, Any]:
    TRACKER.dismiss_last_work(body.date if body else None)
    return {"ok": True}


# --- 사용자 정의 카테고리 & #프로젝트 태그 ---

class CustomCategoryReq(BaseModel):
    name: str
    color: str = "#2563EB"
    description: str = ""


@app.get("/api/categories")
def api_list_categories() -> Dict[str, Any]:
    return {"ok": True, "categories": _all_categories()}


@app.post("/api/categories")
def api_add_category(body: CustomCategoryReq) -> Dict[str, Any]:
    existing_names = {c["id"] for c in _all_categories()}
    if body.name.strip() in existing_names:
        raise HTTPException(status_code=400, detail="이미 존재하는 업무 유형 이름입니다.")
    try:
        cat = STORE.add_custom_category(body.name, body.color, body.description)
        return {"ok": True, "category": cat, "categories": _all_categories()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/categories/{name}")
def api_delete_category(name: str) -> Dict[str, Any]:
    ok = STORE.delete_custom_category(name)
    return {"ok": ok, "categories": _all_categories()}


class ProjectTagReq(BaseModel):
    tag_name: str
    pattern: str
    match_type: str = "title"
    color: str = "#4F46E5"


@app.get("/api/tags")
def api_list_tags() -> Dict[str, Any]:
    return {"ok": True, "tags": STORE.list_project_tags()}


@app.post("/api/tags")
def api_add_tag(body: ProjectTagReq) -> Dict[str, Any]:
    try:
        tag = STORE.add_project_tag(body.tag_name, body.pattern, body.match_type, body.color)
        return {"ok": True, "tag": tag}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/tags/{tag_id}")
def api_delete_tag(tag_id: int) -> Dict[str, Any]:
    ok = STORE.delete_project_tag(tag_id)
    return {"ok": ok}


# --- 설정 / 분류 규칙 / 보관 주기 ---

@app.get("/api/settings")
def api_get_settings() -> Dict[str, Any]:
    pub = SETTINGS.get_public()
    pub["tracking"]["auto_start"] = is_autostart_enabled()
    return {"ok": True, "settings": pub}


@app.put("/api/settings")
def api_update_settings(patch: Dict[str, Any]) -> Dict[str, Any]:
    autostart_msg = None
    tracking_patch = patch.get("tracking")
    if isinstance(tracking_patch, dict) and "auto_start" in tracking_patch:
        ok, msg = set_autostart(bool(tracking_patch["auto_start"]))
        autostart_msg = msg
        if not ok:
            tracking_patch["auto_start"] = is_autostart_enabled()
    if isinstance(tracking_patch, dict) and "enabled" in tracking_patch:
        TRACKER.set_paused(not bool(tracking_patch["enabled"]))

    updated = SETTINGS.update(patch)
    updated["tracking"]["auto_start"] = is_autostart_enabled()
    return {
        "ok": True,
        "settings": updated,
        "scheduler": SCHEDULER.status(),
        "autostart_message": autostart_msg,
    }


class CustomRuleReq(BaseModel):
    match_type: str = "app"
    pattern: str
    category: str
    label: str = ""


@app.get("/api/rules")
def api_list_rules() -> Dict[str, Any]:
    return {"ok": True, "rules": STORE.list_custom_rules()}


@app.post("/api/rules")
def api_add_rule(body: CustomRuleReq) -> Dict[str, Any]:
    try:
        rule = STORE.add_custom_rule(body.match_type, body.pattern, body.category, body.label)
        return {"ok": True, "rule": rule}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/rules/{rule_id}")
def api_delete_rule(rule_id: int) -> Dict[str, Any]:
    ok = STORE.delete_custom_rule(rule_id)
    return {"ok": ok}


class PruneReq(BaseModel):
    retention_days: Optional[int] = None


@app.post("/api/privacy/prune")
def api_prune_titles(body: Optional[PruneReq] = None) -> Dict[str, Any]:
    days = (
        int(body.retention_days)
        if (body is not None and body.retention_days is not None)
        else int((SETTINGS.get().get("privacy") or {}).get("retention_days") or 0)
    )
    if days <= 0:
        raise HTTPException(status_code=400, detail="보관 주기(일)를 1일 이상으로 설정해 주세요.")
    pruned = STORE.prune_old_titles(days)
    return {"ok": True, "pruned": pruned, "retention_days": days}


# --- 데이터 백업 / 복원 (ZIP) ---

@app.get("/api/backup/export")
def api_backup_export(include_secrets: bool = Query(default=False)) -> Response:
    zip_bytes = STORE.export_backup_zip(include_secrets=include_secrets)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    filename = f"workpulse_backup_{stamp}.zip"
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/backup/import")
async def api_backup_import(request: Request) -> Dict[str, Any]:
    raw = await request.body()
    try:
        return STORE.import_backup_zip(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# --- 선택형 로컬 AI (Ollama) ---

class AiReviewReq(BaseModel):
    date: Optional[str] = None
    scope: str = "daily"


@app.get("/api/ai/models")
def api_ai_models(endpoint: Optional[str] = Query(default=None)) -> Dict[str, Any]:
    ep = endpoint or str((SETTINGS.get().get("ai") or {}).get("endpoint") or "http://127.0.0.1:11434")
    try:
        models = list_ollama_models(ep)
        return {"ok": True, "endpoint": ep, "models": models}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/ai/review")
def api_ai_review(body: AiReviewReq) -> Dict[str, Any]:
    target = body.date or datetime.now().strftime("%Y-%m-%d")
    cfg = SETTINGS.get()
    try:
        analysis, reflection, _ = build_context_analysis(scope=body.scope, target_date=target, cfg=cfg)
        return generate_local_ai_review(analysis, reflection, cfg, scope=body.scope)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# --- 메일 & 업데이트 & 종료 ---

class SendReportReq(BaseModel):
    scope: str = "daily"
    date: Optional[str] = None


@app.post("/api/mail/test")
def api_mail_test() -> Dict[str, Any]:
    try:
        return send_test_email()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/mail/send-now")
def api_mail_send_now(body: SendReportReq) -> Dict[str, Any]:
    try:
        return send_work_report(scope=body.scope, target_date=body.date, skip_if_empty=False)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/mail/logs")
def api_mail_logs() -> Dict[str, Any]:
    return {"ok": True, "logs": STORE.list_mail_logs(limit=40)}


@app.get("/api/updates")
def api_updates_status() -> Dict[str, Any]:
    return {"ok": True, "updater": UPDATER.snapshot()}


@app.post("/api/updates/check")
def api_updates_check() -> Dict[str, Any]:
    return {"ok": True, "updater": UPDATER.check_now(silent=False)}


@app.post("/api/updates/install")
def api_updates_install() -> Dict[str, Any]:
    try:
        return {"ok": True, "updater": UPDATER.start_install()}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/system/db-stats")
def api_system_db_stats() -> Dict[str, Any]:
    return {"ok": True, "stats": STORE.get_db_stats()}


@app.post("/api/system/vacuum")
def api_system_vacuum() -> Dict[str, Any]:
    try:
        return STORE.vacuum_db()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"DB 최적화 중 오류가 발생했습니다: {exc}")


@app.post("/api/app/quit")
def api_app_quit() -> Dict[str, Any]:
    def _exit_soon() -> None:
        time.sleep(0.4)
        os._exit(0)

    threading.Thread(target=_exit_soon, daemon=True).start()
    return {"ok": True, "message": "워크펄스를 종료합니다."}
