"""
워크펄스(WorkPulse) · 100% 로컬 업무 분류 및 리포트 분석 엔진
- 외부 AI 전송 없이 실행 파일명·창 제목·사용자 정의 규칙으로 업무 유형과 주요 작업을 자동 분류
- 시간대별 업무 리본(24시간), 집중 블록, 프로그램/카테고리/문서별 통계, 한국어 자연어 요약 생성
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

CATEGORY_META: List[Dict[str, str]] = [
    {"id": "문서·기안 작성", "color": "#1D4ED8", "desc": "한글·워드·보고서·문서 작성"},
    {"id": "표·예산·데이터", "color": "#0D9488", "desc": "엑셀·스프레드시트·예산·통계"},
    {"id": "행정·업무 시스템", "color": "#0369A1", "desc": "희망이음·전자결재·ERP·행정포털"},
    {"id": "소통·메일·협업", "color": "#7C3AED", "desc": "이메일·카카오톡·화상회의·메신저"},
    {"id": "프레젠테이션·디자인", "color": "#D97706", "desc": "PPT·포스터·카드뉴스·영상·디자인"},
    {"id": "개발·자동화", "color": "#059669", "desc": "코딩·스크립트·자동화·터미널"},
    {"id": "자료 조사·웹", "color": "#4F46E5", "desc": "웹 검색·자료 열람·학습·브라우징"},
    {"id": "파일 정리·기타", "color": "#64748B", "desc": "탐색기·PDF 열람·시스템·기타"},
]

CATEGORY_COLORS: Dict[str, str] = {c["id"]: c["color"] for c in CATEGORY_META}

APP_DISPLAY_MAP: Dict[str, Tuple[str, str]] = {
    # 문서·기안
    "hwp.exe": ("한컴오피스 한글", "문서·기안 작성"),
    "hwp2024.exe": ("한컴오피스 한글", "문서·기안 작성"),
    "hword.exe": ("한워드", "문서·기안 작성"),
    "winword.exe": ("Microsoft Word", "문서·기안 작성"),
    "notepad.exe": ("메모장", "문서·기안 작성"),
    "notepad++.exe": ("Notepad++", "문서·기안 작성"),
    "notion.exe": ("Notion", "문서·기안 작성"),
    "obsidian.exe": ("Obsidian", "문서·기안 작성"),
    "typora.exe": ("Typora", "문서·기안 작성"),
    # 표·예산·데이터
    "excel.exe": ("Microsoft Excel", "표·예산·데이터"),
    "hcell.exe": ("한컴오피스 한셀", "표·예산·데이터"),
    "soffice.bin": ("LibreOffice", "표·예산·데이터"),
    # 프레젠테이션·디자인
    "powerpnt.exe": ("PowerPoint", "프레젠테이션·디자인"),
    "hshow.exe": ("한컴오피스 한쇼", "프레젠테이션·디자인"),
    "photoshop.exe": ("Photoshop", "프레젠테이션·디자인"),
    "illustrator.exe": ("Illustrator", "프레젠테이션·디자인"),
    "premiere pro.exe": ("Premiere Pro", "프레젠테이션·디자인"),
    "figma.exe": ("Figma", "프레젠테이션·디자인"),
    "canva.exe": ("Canva", "프레젠테이션·디자인"),
    "capcut.exe": ("CapCut", "프레젠테이션·디자인"),
    "vrew.exe": ("Vrew", "프레젠테이션·디자인"),
    # 소통·메일·협업
    "kakaotalk.exe": ("카카오톡", "소통·메일·협업"),
    "outlook.exe": ("Outlook", "소통·메일·협업"),
    "olk.exe": ("Outlook", "소통·메일·협업"),
    "thunderbird.exe": ("Thunderbird", "소통·메일·협업"),
    "slack.exe": ("Slack", "소통·메일·협업"),
    "teams.exe": ("Microsoft Teams", "소통·메일·협업"),
    "ms-teams.exe": ("Microsoft Teams", "소통·메일·협업"),
    "zoom.exe": ("Zoom", "소통·메일·협업"),
    "discord.exe": ("Discord", "소통·메일·협업"),
    "jandi.exe": ("잔디(JANDI)", "소통·메일·협업"),
    "naverworks.exe": ("네이버웍스", "소통·메일·협업"),
    "line.exe": ("LINE", "소통·메일·협업"),
    # 개발·자동화
    "code.exe": ("VS Code", "개발·자동화"),
    "cursor.exe": ("Cursor", "개발·자동화"),
    "antigravity.exe": ("Antigravity", "개발·자동화"),
    "pycharm64.exe": ("PyCharm", "개발·자동화"),
    "idea64.exe": ("IntelliJ IDEA", "개발·자동화"),
    "wt.exe": ("Windows 터미널", "개발·자동화"),
    "powershell.exe": ("PowerShell", "개발·자동화"),
    "pwsh.exe": ("PowerShell", "개발·자동화"),
    "cmd.exe": ("명령 프롬프트", "개발·자동화"),
    "githubdesktop.exe": ("GitHub Desktop", "개발·자동화"),
    "postman.exe": ("Postman", "개발·자동화"),
    # 브라우저
    "chrome.exe": ("Chrome", "자료 조사·웹"),
    "msedge.exe": ("Microsoft Edge", "자료 조사·웹"),
    "whale.exe": ("네이버 웨일", "자료 조사·웹"),
    "firefox.exe": ("Firefox", "자료 조사·웹"),
    "brave.exe": ("Brave", "자료 조사·웹"),
    "arc.exe": ("Arc", "자료 조사·웹"),
    # 파일 정리·PDF·기타
    "explorer.exe": ("파일 탐색기", "파일 정리·기타"),
    "acrobat.exe": ("Adobe Acrobat", "파일 정리·기타"),
    "acrord32.exe": ("Acrobat Reader", "파일 정리·기타"),
    "localpdf.exe": ("로컬 PDF", "파일 정리·기타"),
    "sumatrapdf.exe": ("SumatraPDF", "파일 정리·기타"),
    "alpdf.exe": ("알PDF", "파일 정리·기타"),
    "bandizip.exe": ("반디집", "파일 정리·기타"),
    "piishield.exe": ("PII 쉴드", "행정·업무 시스템"),
    "workpulse.exe": ("워크펄스", "파일 정리·기타"),
}

BROWSER_APPS = {"chrome.exe", "msedge.exe", "whale.exe", "firefox.exe", "brave.exe", "arc.exe"}

TITLE_CATEGORY_KEYWORDS: List[Tuple[str, Tuple[str, ...]]] = [
    ("행정·업무 시스템", (
        "희망이음", "사회보장정보", "행복e음", "전자결재", "그룹웨어", "기안", "결재",
        "정부24", "복지로", "홈택스", "4대보험", "나라장터", "보탬e", "e나라도움",
        "공문", "출근부", "근태", "복무", "erp", "vms", "1365", "사회복지시설정보",
    )),
    ("표·예산·데이터", (
        "google sheets", "google 스프레드시트", "스프레드시트", "예산", "회계", "정산",
        "지출결의", "급여", "엑셀", ".xlsx", ".xls", ".csv", "대장", "통계", "실적",
    )),
    ("문서·기안 작성", (
        "google docs", "google 문서", "notion", "계획서", "결과보고서", "보고서",
        "회의록", "공고문", "안내문", "상담일지", "사례관리", "기안문", "제안서",
        ".hwpx", ".hwp", ".docx", ".doc", ".md", "블로그", "티스토리", "네이버 블로그",
    )),
    ("소통·메일·협업", (
        "gmail", "네이버 메일", "다음 메일", "메일", "outlook", "받은편지함", "편지쓰기",
        "slack", "teams", "zoom", "google meet", "화상회의", "카카오톡", "잔디", "일정", "google calendar",
    )),
    ("프레젠테이션·디자인", (
        "canva", "미리캔버스", "figma", "망고보드", "google slides", "google 프레젠테이션",
        "포스터", "카드뉴스", "현수막", "배너", "썸네일", ".pptx", "유튜브 스튜디오", "capcut",
    )),
    ("개발·자동화", (
        "github", "apps script", "visual studio", "localhost", "127.0.0.1", "chatgpt",
        "claude", "gemini", "stack overflow", "cloudflare", "vercel", "supabase", "python",
        "powershell", "terminal",
    )),
]

_BROWSER_SUFFIX_RE = re.compile(
    r"\s*[-–—]\s*(?:Google Chrome|Chrome|Microsoft\u200b?\s*Edge|Edge|Naver Whale|Whale|Mozilla Firefox|Brave|프로필\s*\d+|Profile\s*\d+).*$",
    re.IGNORECASE,
)
_APP_SUFFIX_RE = re.compile(
    r"\s*[-–—]\s*(?:한컴오피스\s*한글|한글|Microsoft\s*Excel|Excel|Microsoft\s*Word|Word|PowerPoint|Visual Studio Code|Notepad\+\+|메모장|Adobe Acrobat.*|Windows\s*탐색기)$",
    re.IGNORECASE,
)
_LEADING_COUNT_RE = re.compile(r"^\(\d+\+?\)\s*")


def get_app_display(app_name: str) -> str:
    low = (app_name or "").strip().lower()
    if low in APP_DISPLAY_MAP:
        return APP_DISPLAY_MAP[low][0]
    stem = re.sub(r"\.exe$", "", (app_name or "알 수 없는 앱").strip(), flags=re.IGNORECASE)
    return stem or "알 수 없는 앱"


def clean_work_item(app_name: str, window_title: str) -> str:
    title = (window_title or "").strip()
    if not title:
        return get_app_display(app_name)
    cleaned = _LEADING_COUNT_RE.sub("", title)
    cleaned = _BROWSER_SUFFIX_RE.sub("", cleaned)
    cleaned = _APP_SUFFIX_RE.sub("", cleaned)
    cleaned = cleaned.strip(" -–—*|•\u200b")
    if not cleaned:
        return get_app_display(app_name)
    if len(cleaned) > 90:
        cleaned = cleaned[:87] + "…"
    return cleaned


def classify_activity(
    app_name: str,
    window_title: str,
    custom_rules: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[str, str, str]:
    """
    반환: (app_display, category, work_item)
    """
    app_low = (app_name or "").strip().lower()
    title_low = (window_title or "").strip().lower()
    app_display = get_app_display(app_name)
    work_item = clean_work_item(app_name, window_title)

    # 1. 사용자 정의 규칙 최우선
    for rule in custom_rules or []:
        mtype = rule.get("match_type")
        pat = str(rule.get("pattern") or "").strip().lower()
        cat = str(rule.get("category") or "").strip()
        if not pat or not cat:
            continue
        if mtype == "app" and app_low == pat:
            return app_display, cat, work_item
        if mtype == "title" and pat in title_low:
            return app_display, cat, work_item

    # 2. 브라우저이거나 창 제목에 명확한 업무 키워드가 있는 경우 창 제목 키워드 우선 분류
    is_browser = app_low in BROWSER_APPS
    if is_browser or app_low in {"explorer.exe", "acrord32.exe", "acrobat.exe", "localpdf.exe"}:
        for cat, keywords in TITLE_CATEGORY_KEYWORDS:
            if any(kw in title_low for kw in keywords):
                return app_display, cat, work_item

    # 3. 기본 앱 매핑
    if app_low in APP_DISPLAY_MAP:
        default_cat = APP_DISPLAY_MAP[app_low][1]
        # 한글/엑셀 등에서 행정 시스템 키워드가 뚜렷해도 원래 도구 카테고리를 존중하되,
        # 탐색기/브라우저 외에는 기본 카테고리 유지
        return app_display, default_cat, work_item

    # 4. 알 수 없는 앱은 제목 키워드 기반 추정
    for cat, keywords in TITLE_CATEGORY_KEYWORDS:
        if any(kw in title_low for kw in keywords):
            return app_display, cat, work_item

    return app_display, "파일 정리·기타", work_item


def format_duration_ko(seconds: int) -> str:
    sec = max(0, int(seconds))
    h = sec // 3600
    m = (sec % 3600) // 60
    s = sec % 60
    if h > 0:
        return f"{h}시간 {m}분" if m > 0 else f"{h}시간"
    if m > 0:
        return f"{m}분"
    return f"{s}초"


def format_hhmm(ts: Optional[float]) -> str:
    if not ts:
        return "-"
    return datetime.fromtimestamp(ts).strftime("%H:%M")


def analyze_sessions(
    sessions: List[Dict[str, Any]],
    start_date: str,
    end_date: Optional[str] = None,
) -> Dict[str, Any]:
    end_d = end_date or start_date
    active_sessions = [s for s in sessions if not s.get("is_idle")]
    idle_sessions = [s for s in sessions if s.get("is_idle")]

    total_active_sec = sum(int(s["duration_sec"]) for s in active_sessions)
    total_idle_sec = sum(int(s["duration_sec"]) for s in idle_sessions)
    total_tracked_sec = total_active_sec + total_idle_sec
    focus_ratio = round((total_active_sec / total_tracked_sec) * 100, 1) if total_tracked_sec > 0 else 0.0

    first_ts = min((float(s["start_ts"]) for s in active_sessions), default=None)
    last_ts = max((float(s["end_ts"]) for s in active_sessions), default=None)

    # 카테고리 집계
    cat_sec: Dict[str, int] = defaultdict(int)
    cat_items: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))

    # 프로그램 집계
    app_sec: Dict[str, int] = defaultdict(int)
    app_meta: Dict[str, Dict[str, str]] = {}

    # 주요 작업(문서/웹페이지) 집계
    item_sec: Dict[Tuple[str, str, str], int] = defaultdict(int)

    # 시간대별(0~23시) 집계
    hourly_cat: Dict[int, Dict[str, int]] = {h: defaultdict(int) for h in range(24)}
    hourly_idle: Dict[int, int] = {h: 0 for h in range(24)}
    hourly_items: Dict[int, Dict[str, int]] = {h: defaultdict(int) for h in range(24)}

    for s in sessions:
        dur = int(s["duration_sec"])
        st_ts = float(s["start_ts"])
        et_ts = max(st_ts + dur, float(s["end_ts"]))

        # 세션을 정시(시간) 경계로 정확히 분할해 한 시간당 최대 60분을 넘지 않도록 집계
        hour_slices: List[Tuple[int, int]] = []
        cursor = st_ts
        remaining = dur
        while remaining > 0:
            cur_dt = datetime.fromtimestamp(cursor)
            next_hour_dt = cur_dt.replace(minute=0, second=0, microsecond=0)
            next_hour_ts = next_hour_dt.timestamp() + 3600.0
            chunk = min(remaining, max(1, int(round(next_hour_ts - cursor))))
            hour_slices.append((cur_dt.hour, chunk))
            cursor += chunk
            remaining -= chunk

        if s.get("is_idle"):
            for h, chunk in hour_slices:
                hourly_idle[h] += chunk
            continue

        cat = s["category"] or "파일 정리·기타"
        app_name = s["app_name"]
        app_display = s["app_display"] or get_app_display(app_name)
        work_item = s["work_item"] or app_display

        cat_sec[cat] += dur
        cat_items[cat][work_item] += dur

        app_key = app_display
        app_sec[app_key] += dur
        if app_key not in app_meta:
            app_meta[app_key] = {"app_name": app_name, "category": cat}

        item_sec[(work_item, app_display, cat)] += dur

        for h, chunk in hour_slices:
            hourly_cat[h][cat] += chunk
            hourly_items[h][work_item] += chunk

    # 카테고리 리스트
    categories: List[Dict[str, Any]] = []
    for cat, sec in sorted(cat_sec.items(), key=lambda x: x[1], reverse=True):
        pct = round((sec / total_active_sec) * 100, 1) if total_active_sec > 0 else 0.0
        top_sub = sorted(cat_items[cat].items(), key=lambda x: x[1], reverse=True)[:3]
        categories.append({
            "category": cat,
            "seconds": sec,
            "duration_text": format_duration_ko(sec),
            "percent": pct,
            "color": CATEGORY_COLORS.get(cat, "#64748B"),
            "top_items": [
                {"title": t, "seconds": d, "duration_text": format_duration_ko(d)}
                for t, d in top_sub
            ],
        })

    # 프로그램 리스트
    programs: List[Dict[str, Any]] = []
    for app_disp, sec in sorted(app_sec.items(), key=lambda x: x[1], reverse=True)[:15]:
        pct = round((sec / total_active_sec) * 100, 1) if total_active_sec > 0 else 0.0
        meta = app_meta.get(app_disp, {})
        cat = meta.get("category", "파일 정리·기타")
        programs.append({
            "app_display": app_disp,
            "app_name": meta.get("app_name", ""),
            "category": cat,
            "color": CATEGORY_COLORS.get(cat, "#64748B"),
            "seconds": sec,
            "duration_text": format_duration_ko(sec),
            "percent": pct,
        })

    # 주요 작업 문서/화면 Top 12
    top_work_items: List[Dict[str, Any]] = []
    for (witem, app_disp, cat), sec in sorted(item_sec.items(), key=lambda x: x[1], reverse=True)[:12]:
        pct = round((sec / total_active_sec) * 100, 1) if total_active_sec > 0 else 0.0
        top_work_items.append({
            "work_item": witem,
            "app_display": app_disp,
            "category": cat,
            "color": CATEGORY_COLORS.get(cat, "#64748B"),
            "seconds": sec,
            "duration_text": format_duration_ko(sec),
            "percent": pct,
        })

    # 24시간 리본 데이터
    hourly: List[Dict[str, Any]] = []
    peak_hour = None
    peak_hour_sec = 0
    for h in range(24):
        h_active = sum(hourly_cat[h].values())
        if h_active > peak_hour_sec:
            peak_hour_sec = h_active
            peak_hour = h
        segs = [
            {
                "category": c,
                "seconds": sec,
                "color": CATEGORY_COLORS.get(c, "#64748B"),
                "percent_of_hour": round(min(100.0, (sec / 3600.0) * 100.0), 1),
            }
            for c, sec in sorted(hourly_cat[h].items(), key=lambda x: x[1], reverse=True)
        ]
        dom_cat = segs[0]["category"] if segs else None
        top_h_item = max(hourly_items[h].items(), key=lambda x: x[1])[0] if hourly_items[h] else ""
        hourly.append({
            "hour": h,
            "label": f"{h:02d}시",
            "active_sec": h_active,
            "idle_sec": hourly_idle[h],
            "duration_text": format_duration_ko(h_active) if h_active else "기록 없음",
            "dominant_category": dom_cat,
            "dominant_color": CATEGORY_COLORS.get(dom_cat or "", "#CBD5E1"),
            "top_item": top_h_item,
            "segments": segs,
        })

    # 연속 집중 블록 탐지 (같은 카테고리로 120초 이내 간격 연속 작업)
    focus_blocks: List[Dict[str, Any]] = []
    cur_block: Optional[Dict[str, Any]] = None
    for s in active_sessions:
        st = float(s["start_ts"])
        et = float(s["end_ts"])
        dur = int(s["duration_sec"])
        cat = s["category"]
        if (
            cur_block is not None
            and cur_block["category"] == cat
            and (st - cur_block["end_ts"]) <= 180
        ):
            cur_block["end_ts"] = max(cur_block["end_ts"], et)
            cur_block["seconds"] += dur
            cur_block["items"][s["work_item"]] += dur
        else:
            if cur_block is not None:
                focus_blocks.append(cur_block)
            items_d: Dict[str, int] = defaultdict(int)
            items_d[s["work_item"]] += dur
            cur_block = {
                "category": cat,
                "color": CATEGORY_COLORS.get(cat, "#64748B"),
                "start_ts": st,
                "end_ts": et,
                "seconds": dur,
                "items": items_d,
            }
    if cur_block is not None:
        focus_blocks.append(cur_block)

    min_block_sec = 900 if total_active_sec >= 3600 else 180
    significant_blocks = []
    for b in sorted(focus_blocks, key=lambda x: x["seconds"], reverse=True):
        if b["seconds"] < min_block_sec:
            continue
        main_item = max(b["items"].items(), key=lambda x: x[1])[0]
        significant_blocks.append({
            "category": b["category"],
            "color": b["color"],
            "start_time": format_hhmm(b["start_ts"]),
            "end_time": format_hhmm(b["end_ts"]),
            "seconds": b["seconds"],
            "duration_text": format_duration_ko(b["seconds"]),
            "main_item": main_item,
        })
        if len(significant_blocks) >= 6:
            break

    # 한국어 자연어 핵심 업무 요약
    summary_headline, summary_bullets = _build_korean_narrative(
        start_date=start_date,
        end_date=end_d,
        total_active_sec=total_active_sec,
        total_idle_sec=total_idle_sec,
        first_ts=first_ts,
        last_ts=last_ts,
        categories=categories,
        programs=programs,
        top_work_items=top_work_items,
        peak_hour=peak_hour,
        peak_hour_sec=peak_hour_sec,
        focus_blocks=significant_blocks,
    )

    return {
        "start_date": start_date,
        "end_date": end_d,
        "is_single_day": start_date == end_d,
        "total_active_sec": total_active_sec,
        "total_active_text": format_duration_ko(total_active_sec),
        "total_idle_sec": total_idle_sec,
        "total_idle_text": format_duration_ko(total_idle_sec),
        "focus_ratio": focus_ratio,
        "first_active": format_hhmm(first_ts),
        "last_active": format_hhmm(last_ts),
        "session_count": len(active_sessions),
        "summary_headline": summary_headline,
        "summary_bullets": summary_bullets,
        "categories": categories,
        "programs": programs,
        "top_work_items": top_work_items,
        "hourly": hourly,
        "focus_blocks": significant_blocks,
    }


def _build_korean_narrative(
    *,
    start_date: str,
    end_date: str,
    total_active_sec: int,
    total_idle_sec: int,
    first_ts: Optional[float],
    last_ts: Optional[float],
    categories: List[Dict[str, Any]],
    programs: List[Dict[str, Any]],
    top_work_items: List[Dict[str, Any]],
    peak_hour: Optional[int],
    peak_hour_sec: int,
    focus_blocks: List[Dict[str, Any]],
) -> Tuple[str, List[str]]:
    period_label = "오늘" if start_date == end_date == datetime.now().strftime("%Y-%m-%d") else (
        f"{start_date}" if start_date == end_date else f"{start_date} ~ {end_date}"
    )

    if total_active_sec <= 0:
        return (
            f"{period_label} 기록된 PC 업무 활동이 아직 없습니다.",
            ["백그라운드 기록이 활성화되어 있으면 사용 중인 프로그램과 작업 시간이 자동으로 집계됩니다."],
        )

    top_cat = categories[0]
    if len(categories) >= 2 and categories[1]["percent"] >= 15:
        headline = (
            f"{period_label} 총 {format_duration_ko(total_active_sec)} 활동했으며, "
            f"주로 「{top_cat['category']}({top_cat['percent']}%)」과 "
            f"「{categories[1]['category']}({categories[1]['percent']}%)」 업무를 진행했습니다."
        )
    else:
        headline = (
            f"{period_label} 총 {format_duration_ko(total_active_sec)} 활동했으며, "
            f"「{top_cat['category']}({top_cat['percent']}%)」 중심으로 업무를 진행했습니다."
        )

    bullets: List[str] = []
    if first_ts and last_ts:
        idle_note = f" (자리 비움 {format_duration_ko(total_idle_sec)})" if total_idle_sec >= 60 else ""
        bullets.append(
            f"활동 시간대: {format_hhmm(first_ts)} ~ {format_hhmm(last_ts)}, 순수 PC 작업 {format_duration_ko(total_active_sec)}{idle_note}"
        )

    if programs:
        top_apps_str = ", ".join(
            f"{p['app_display']}({p['duration_text']})" for p in programs[:3]
        )
        bullets.append(f"가장 많이 사용한 프로그램: {top_apps_str}")

    if top_work_items:
        top_docs_str = ", ".join(
            f"「{w['work_item']}」({w['duration_text']})" for w in top_work_items[:3]
        )
        bullets.append(f"주요 작업 내용: {top_docs_str}")

    if peak_hour is not None and peak_hour_sec >= 60:
        bullets.append(
            f"가장 활발한 시간대: {peak_hour:02d}:00 ~ {(peak_hour + 1) % 24:02d}:00 ({format_duration_ko(peak_hour_sec)} 작업)"
        )

    if focus_blocks:
        fb = focus_blocks[0]
        bullets.append(
            f"최장 집중 구간: {fb['start_time']}~{fb['end_time']} · {fb['category']} 「{fb['main_item']}」 ({fb['duration_text']})"
        )

    return headline, bullets
