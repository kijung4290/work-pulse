"""
워크펄스(WorkPulse) · 로컬 FastAPI 웹 서버 및 REST API
- 127.0.0.1 로컬 전용 바인딩 (외부 노출 없음)
- 대시보드 UI 서빙 (Cache-Control: no-store + 버전 쿼리로 업데이트 직후 캐시 무효화)
"""

from __future__ import annotations

import os
import sys
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from analyzer import CATEGORY_META
from autostart import is_autostart_enabled, set_autostart
from config import SETTINGS, get_data_dir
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


@app.middleware("http")
async def _no_store_cache(request: Request, call_next):
    resp = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/") or request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        resp.headers["Pragma"] = "no-cache"
    return resp


if PUBLIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(PUBLIC_DIR)), name="static")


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
    return {
        "ok": True,
        "version": VERSION,
        "data_dir": str(get_data_dir()),
        "live": TRACKER.snapshot(),
        "paused": TRACKER.is_paused(),
        "scheduler": SCHEDULER.status(),
        "autostart": is_autostart_enabled(),
        "updater": UPDATER.snapshot(),
        "categories": CATEGORY_META,
        "smtp_presets": SMTP_PRESETS,
        "today": datetime.now().strftime("%Y-%m-%d"),
    }


class ToggleTrackingReq(BaseModel):
    paused: bool


@app.post("/api/tracking/toggle")
def api_toggle_tracking(body: ToggleTrackingReq) -> Dict[str, Any]:
    snap = TRACKER.set_paused(body.paused)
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

    return {
        "ok": True,
        "scope": scope,
        "analysis": analysis,
        "reflection": reflection,
        "timeline": timeline,
        "available_dates": STORE.get_available_dates(limit=90),
    }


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


@app.get("/api/reflection/{date_str}")
def api_get_reflection(date_str: str) -> Dict[str, Any]:
    return {"ok": True, "reflection": STORE.get_reflection(date_str)}


@app.put("/api/reflection/{date_str}")
def api_save_reflection(date_str: str, body: ReflectionReq) -> Dict[str, Any]:
    saved = STORE.save_reflection(
        date_str=date_str,
        mood=body.mood,
        done_well=body.done_well,
        tomorrow_first=body.tomorrow_first,
        offline_activities=body.offline_activities,
    )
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


@app.delete("/api/sessions/item/{session_id}")
def api_delete_session_item(session_id: int) -> Dict[str, Any]:
    ok = STORE.delete_session(session_id)
    return {"ok": ok}


@app.delete("/api/sessions/{date_str}")
def api_clear_date(date_str: str) -> Dict[str, Any]:
    deleted = STORE.clear_date(date_str)
    return {"ok": True, "deleted": deleted}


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


@app.post("/api/app/quit")
def api_app_quit() -> Dict[str, Any]:
    def _exit_soon() -> None:
        time.sleep(0.4)
        os._exit(0)

    threading.Thread(target=_exit_soon, daemon=True).start()
    return {"ok": True, "message": "워크펄스를 종료합니다."}
