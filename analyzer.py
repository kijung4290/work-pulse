"""
워크펄스(WorkPulse) · 100% 로컬 자기 점검 업무 분석 엔진 (v1.1.0)
- 외부 AI 전송 없이 실행 파일명·창 제목·사용자 정의 규칙으로 업무 유형과 흐름을 자동 분석
- 몰입·전환(컨텍스트 스위칭) 진단, 나만의 골든타임 발견, 적극 편집 vs 열람 리듬,
  하루 목표 대비 달성률, 최근 7일 평균 대비 변화 비교, 따뜻한 자기 점검 브리프 생성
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
    app_low = (app_name or "").strip().lower()
    title_low = (window_title or "").strip().lower()
    app_display = get_app_display(app_name)
    work_item = clean_work_item(app_name, window_title)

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

    is_browser = app_low in BROWSER_APPS
    if is_browser or app_low in {"explorer.exe", "acrord32.exe", "acrobat.exe", "localpdf.exe"}:
        for cat, keywords in TITLE_CATEGORY_KEYWORDS:
            if any(kw in title_low for kw in keywords):
                return app_display, cat, work_item

    if app_low in APP_DISPLAY_MAP:
        return app_display, APP_DISPLAY_MAP[app_low][1], work_item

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


def _compute_baseline_metrics(
    baseline_sessions: List[Dict[str, Any]],
    core_categories: set[str],
) -> Optional[Dict[str, Any]]:
    """직전 7일 중 활동이 기록된 날들의 일평균 지표를 계산."""
    by_day: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for s in baseline_sessions:
        if not s.get("is_idle"):
            by_day[s["date_str"]].append(s)
    if not by_day:
        return None

    day_active_secs: List[int] = []
    day_core_pcts: List[float] = []
    day_sphs: List[float] = []

    for day_list in by_day.values():
        act = sum(int(x["duration_sec"]) for x in day_list)
        if act < 300:  # 5분 미만 기록일은 평균에서 제외
            continue
        core = sum(int(x["duration_sec"]) for x in day_list if x["category"] in core_categories)
        switches = 0
        prev_key = None
        for x in day_list:
            k = (x["app_display"], x["category"])
            if prev_key is not None and k != prev_key:
                switches += 1
            prev_key = k
        day_active_secs.append(act)
        day_core_pcts.append((core / act) * 100.0)
        day_sphs.append(switches / max(0.25, act / 3600.0))

    if not day_active_secs:
        return None

    return {
        "days_count": len(day_active_secs),
        "avg_active_sec": int(round(sum(day_active_secs) / len(day_active_secs))),
        "avg_core_pct": round(sum(day_core_pcts) / len(day_core_pcts), 1),
        "avg_switches_per_hour": round(sum(day_sphs) / len(day_sphs), 1),
    }


def analyze_sessions(
    sessions: List[Dict[str, Any]],
    start_date: str,
    end_date: Optional[str] = None,
    *,
    goals: Optional[Dict[str, Any]] = None,
    reflection: Optional[Dict[str, Any]] = None,
    baseline_sessions: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    end_d = end_date or start_date
    is_single_day = start_date == end_d
    goals_cfg = goals or {}
    daily_focus_goal_min = max(30, int(goals_cfg.get("daily_focus_goal_min", 240)))
    core_ratio_goal_pct = max(10, min(100, int(goals_cfg.get("core_ratio_goal_pct", 65))))
    core_categories = set(
        goals_cfg.get("core_categories")
        or ["문서·기안 작성", "표·예산·데이터", "행정·업무 시스템", "개발·자동화"]
    )

    active_sessions = [s for s in sessions if not s.get("is_idle")]
    idle_sessions = [s for s in sessions if s.get("is_idle")]

    total_active_sec = sum(int(s["duration_sec"]) for s in active_sessions)
    total_idle_sec = sum(int(s["duration_sec"]) for s in idle_sessions)
    total_tracked_sec = total_active_sec + total_idle_sec
    focus_ratio = round((total_active_sec / total_tracked_sec) * 100, 1) if total_tracked_sec > 0 else 0.0

    # 적극 편집·입력 리듬 vs 화면 열람·조회 (키 입력 원문 수집 없음)
    total_input_sec = sum(
        min(int(s["duration_sec"]), max(0, int(s.get("active_input_sec") or 0)))
        for s in active_sessions
    )
    # 구버전(v1.0.0) 기록만 있어서 active_input_sec가 전부 0이면 추정 불가 표시
    has_input_metric = any(int(s.get("active_input_sec") or 0) > 0 for s in active_sessions)
    passive_view_sec = max(0, total_active_sec - total_input_sec) if has_input_metric else 0
    active_input_ratio = (
        round((total_input_sec / total_active_sec) * 100, 1)
        if (total_active_sec > 0 and has_input_metric)
        else None
    )

    # 오프라인 업무(회의·상담·외근 등) 합산
    offline_list = list((reflection or {}).get("offline_activities") or [])
    offline_total_min = sum(max(0, int(x.get("minutes") or 0)) for x in offline_list)
    offline_total_sec = offline_total_min * 60
    total_work_with_offline_sec = total_active_sec + offline_total_sec

    first_ts = min((float(s["start_ts"]) for s in active_sessions), default=None)
    last_ts = max((float(s["end_ts"]) for s in active_sessions), default=None)

    cat_sec: Dict[str, int] = defaultdict(int)
    cat_items: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
    app_sec: Dict[str, int] = defaultdict(int)
    app_meta: Dict[str, Dict[str, str]] = {}
    item_sec: Dict[Tuple[str, str, str], int] = defaultdict(int)

    hourly_cat: Dict[int, Dict[str, int]] = {h: defaultdict(int) for h in range(24)}
    hourly_idle: Dict[int, int] = {h: 0 for h in range(24)}
    hourly_items: Dict[int, Dict[str, int]] = {h: defaultdict(int) for h in range(24)}
    hourly_switches: Dict[int, int] = {h: 0 for h in range(24)}

    prev_switch_key: Optional[Tuple[str, str]] = None
    switches_count = 0

    for s in sessions:
        dur = int(s["duration_sec"])
        st_ts = float(s["start_ts"])

        # 정시 경계로 분할 집계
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

        switch_key = (app_display, cat)
        if prev_switch_key is not None and switch_key != prev_switch_key:
            switches_count += 1
            hourly_switches[datetime.fromtimestamp(st_ts).hour] += 1
        prev_switch_key = switch_key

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
            "is_core": cat in core_categories,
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

    # 24시간 리본 & 골든타임/전환 잦은 시간대 탐지
    hourly: List[Dict[str, Any]] = []
    peak_hour = None
    peak_hour_sec = 0
    golden_hour = None
    golden_score = -1.0
    fragmented_hour = None
    fragmented_switches = 0

    for h in range(24):
        h_active = sum(hourly_cat[h].values())
        h_sw = hourly_switches[h]
        if h_active > peak_hour_sec:
            peak_hour_sec = h_active
            peak_hour = h
        if h_active >= 600:
            # 골든타임 점수: 핵심 업무 시간 비중 + 활동량 - 과도한 전환 페널티
            h_core = sum(sec for c, sec in hourly_cat[h].items() if c in core_categories)
            score = h_active + (h_core * 0.6) - (h_sw * 90)
            if score > golden_score:
                golden_score = score
                golden_hour = h
        if h_sw >= 4 and h_sw > fragmented_switches:
            fragmented_switches = h_sw
            fragmented_hour = h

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
            "switches": h_sw,
            "duration_text": format_duration_ko(h_active) if h_active else "기록 없음",
            "dominant_category": dom_cat,
            "dominant_color": CATEGORY_COLORS.get(dom_cat or "", "#CBD5E1"),
            "top_item": top_h_item,
            "segments": segs,
        })

    if golden_hour is None:
        golden_hour = peak_hour

    # 연속 집중 블록 탐지 (같은 카테고리로 180초 이내 간격 연속 작업)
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

    # 깊은 집중(딥워크: 20분 이상 연속 블록 합계)
    deep_work_sec = sum(b["seconds"] for b in focus_blocks if b["seconds"] >= 1200)
    avg_focus_sec = (
        int(round(total_active_sec / max(1, len(focus_blocks))))
        if total_active_sec > 0
        else 0
    )
    active_hours_float = total_active_sec / 3600.0
    switches_per_hour = round(switches_count / active_hours_float, 1) if active_hours_float >= 0.1 else 0.0

    if total_active_sec <= 0:
        rhythm_grade = "기록 대기"
        rhythm_desc = "활동을 시작하면 몰입 리듬을 분석해 드려요."
    elif switches_per_hour <= 5.0 and avg_focus_sec >= 1200:
        rhythm_grade = "깊은 몰입"
        rhythm_desc = f"평균 {format_duration_ko(avg_focus_sec)}씩 차분하게 한 업무에 집중했어요."
    elif switches_per_hour <= 11.0:
        rhythm_grade = "안정적 흐름"
        rhythm_desc = f"시간당 {switches_per_hour}회 전환으로 균형 있게 업무를 오갔어요."
    else:
        rhythm_grade = "전환 잦음"
        rhythm_desc = f"시간당 {switches_per_hour}회 창을 오갔어요. 알림을 잠시 줄이면 더 편해요."

    rhythm = {
        "switches_count": switches_count,
        "switches_per_hour": switches_per_hour,
        "avg_focus_sec": avg_focus_sec,
        "avg_focus_text": format_duration_ko(avg_focus_sec) if avg_focus_sec else "-",
        "deep_work_sec": deep_work_sec,
        "deep_work_text": format_duration_ko(deep_work_sec) if deep_work_sec else "0분",
        "rhythm_grade": rhythm_grade,
        "rhythm_desc": rhythm_desc,
        "golden_hour": golden_hour,
        "golden_hour_text": f"{golden_hour:02d}:00 ~ {(golden_hour + 1) % 24:02d}:00" if golden_hour is not None else "-",
        "fragmented_hour": fragmented_hour,
        "fragmented_hour_text": f"{fragmented_hour:02d}:00 ~ {(fragmented_hour + 1) % 24:02d}:00" if fragmented_hour is not None else None,
        "fragmented_switches": fragmented_switches,
    }

    engagement = {
        "has_metric": has_input_metric,
        "active_input_sec": total_input_sec,
        "active_input_text": format_duration_ko(total_input_sec) if has_input_metric else "-",
        "passive_view_sec": passive_view_sec,
        "passive_view_text": format_duration_ko(passive_view_sec) if has_input_metric else "-",
        "active_input_ratio": active_input_ratio,
    }

    # 목표 대비 점검 (주간 조회 시 일수 보정 없이 일평균 또는 합산 기준 명확히 표시)
    core_sec = sum(sec for cat, sec in cat_sec.items() if cat in core_categories)
    core_ratio_pct = round((core_sec / total_active_sec) * 100, 1) if total_active_sec > 0 else 0.0
    comm_sec = cat_sec.get("소통·메일·협업", 0)
    comm_ratio_pct = round((comm_sec / total_active_sec) * 100, 1) if total_active_sec > 0 else 0.0

    # 하루 목표(분) 대비 달성률 (오프라인 업무도 포함해 실질 업무시간 반영)
    goal_target_sec = daily_focus_goal_min * 60 if is_single_day else daily_focus_goal_min * 60 * 5
    goal_progress_pct = round(min(150.0, (total_work_with_offline_sec / max(1, goal_target_sec)) * 100), 1)

    goal_check = {
        "daily_focus_goal_min": daily_focus_goal_min,
        "goal_target_text": format_duration_ko(goal_target_sec),
        "goal_progress_pct": goal_progress_pct,
        "core_sec": core_sec,
        "core_text": format_duration_ko(core_sec),
        "core_ratio_pct": core_ratio_pct,
        "core_ratio_goal_pct": core_ratio_goal_pct,
        "comm_ratio_pct": comm_ratio_pct,
        "offline_total_min": offline_total_min,
        "offline_total_text": format_duration_ko(offline_total_sec) if offline_total_sec else "0분",
        "total_work_with_offline_sec": total_work_with_offline_sec,
        "total_work_with_offline_text": format_duration_ko(total_work_with_offline_sec),
    }

    # 최근 7일 평균 대비 변화 비교
    comparison: Optional[Dict[str, Any]] = None
    if is_single_day and baseline_sessions is not None:
        base = _compute_baseline_metrics(baseline_sessions, core_categories)
        if base and total_active_sec > 0:
            delta_active_min = int(round((total_active_sec - base["avg_active_sec"]) / 60.0))
            delta_core_pct = round(core_ratio_pct - base["avg_core_pct"], 1)
            delta_sw_pct = (
                round(((switches_per_hour - base["avg_switches_per_hour"]) / base["avg_switches_per_hour"]) * 100, 1)
                if base["avg_switches_per_hour"] > 0
                else 0.0
            )
            parts = []
            if abs(delta_active_min) >= 5:
                parts.append(f"PC 작업 {'+' if delta_active_min > 0 else ''}{delta_active_min}분")
            if abs(delta_core_pct) >= 2.0:
                parts.append(f"핵심 업무 비중 {'+' if delta_core_pct > 0 else ''}{delta_core_pct}%p")
            if abs(delta_sw_pct) >= 8.0:
                parts.append(f"전환 빈도 {abs(delta_sw_pct):.0f}% {'증가' if delta_sw_pct > 0 else '감소'}")
            summary_line = (
                f"최근 {base['days_count']}일 평균 대비 " + (", ".join(parts) if parts else "비슷한 페이스를 유지했어요.")
            )
            comparison = {
                **base,
                "avg_active_text": format_duration_ko(base["avg_active_sec"]),
                "delta_active_min": delta_active_min,
                "delta_core_pct": delta_core_pct,
                "delta_switches_pct": delta_sw_pct,
                "summary_line": summary_line,
            }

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

    summary_headline, summary_bullets, coaching_tips = _build_self_check_narrative(
        start_date=start_date,
        end_date=end_d,
        total_active_sec=total_active_sec,
        total_idle_sec=total_idle_sec,
        first_ts=first_ts,
        last_ts=last_ts,
        categories=categories,
        programs=programs,
        top_work_items=top_work_items,
        rhythm=rhythm,
        engagement=engagement,
        goal_check=goal_check,
        comparison=comparison,
        focus_blocks=significant_blocks,
    )

    return {
        "start_date": start_date,
        "end_date": end_d,
        "is_single_day": is_single_day,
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
        "coaching_tips": coaching_tips,
        "rhythm": rhythm,
        "engagement": engagement,
        "goal_check": goal_check,
        "comparison": comparison,
        "categories": categories,
        "programs": programs,
        "top_work_items": top_work_items,
        "hourly": hourly,
        "focus_blocks": significant_blocks,
    }


def _build_self_check_narrative(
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
    rhythm: Dict[str, Any],
    engagement: Dict[str, Any],
    goal_check: Dict[str, Any],
    comparison: Optional[Dict[str, Any]],
    focus_blocks: List[Dict[str, Any]],
) -> Tuple[str, List[str], List[str]]:
    period_label = "오늘" if start_date == end_date == datetime.now().strftime("%Y-%m-%d") else (
        f"{start_date}" if start_date == end_date else f"{start_date} ~ {end_date}"
    )

    if total_active_sec <= 0:
        if goal_check["offline_total_min"] > 0:
            return (
                f"{period_label} PC 작업은 없었지만, 오프라인 업무 {goal_check['offline_total_text']}을 기록했어요.",
                ["회의·상담·외근 등 PC 밖에서 보낸 시간도 나의 하루 업무에 함께 정리됩니다."],
                ["오늘의 한 줄 회고와 내일 먼저 할 일을 남겨두면 다음 날 시작이 훨씬 가벼워져요."],
            )
        return (
            f"{period_label} 아직 기록된 업무 흐름이 없어요.",
            ["백그라운드에서 사용 중인 창 흐름을 조용히 정리해 나만의 업무 리듬을 보여드려요."],
            ["상담·회의 같은 PC 밖 업무는 아래 '오늘의 셀프 회고'에서 직접 더할 수 있어요."],
        )

    top_cat = categories[0]
    offline_add = (
        f" · 오프라인 업무 {goal_check['offline_total_text']}"
        if goal_check["offline_total_min"] > 0
        else ""
    )
    if len(categories) >= 2 and categories[1]["percent"] >= 15:
        headline = (
            f"{period_label} PC에서 {format_duration_ko(total_active_sec)}{offline_add} 동안 "
            f"「{top_cat['category']}({top_cat['percent']}%)」과 "
            f"「{categories[1]['category']}({categories[1]['percent']}%)」에 가장 많은 에너지를 썼어요."
        )
    else:
        headline = (
            f"{period_label} PC에서 {format_duration_ko(total_active_sec)}{offline_add} 동안 "
            f"「{top_cat['category']}({top_cat['percent']}%)」 중심으로 업무를 이끌었어요."
        )

    bullets: List[str] = []
    if first_ts and last_ts:
        rest_note = f" · 휴식/오프라인 {format_duration_ko(total_idle_sec)}" if total_idle_sec >= 60 else ""
        bullets.append(
            f"업무 시간대: {format_hhmm(first_ts)} ~ {format_hhmm(last_ts)} (목표 대비 {goal_check['goal_progress_pct']}%{rest_note})"
        )

    bullets.append(
        f"몰입 리듬: {rhythm['rhythm_grade']} · 깊은 집중(20분+) {rhythm['deep_work_text']} · 골든타임 {rhythm['golden_hour_text']}"
    )

    if engagement["has_metric"] and engagement["active_input_ratio"] is not None:
        bullets.append(
            f"작업 방식: 적극 편집·입력 {engagement['active_input_ratio']}% ({engagement['active_input_text']}) · 화면 열람 {engagement['passive_view_text']}"
        )

    if top_work_items:
        top_docs_str = ", ".join(
            f"「{w['work_item']}」({w['duration_text']})" for w in top_work_items[:3]
        )
        bullets.append(f"시간을 가장 많이 쏟은 작업: {top_docs_str}")

    if comparison:
        bullets.append(comparison["summary_line"])

    # 자기 점검 맞춤 코칭 팁 (최대 3개)
    tips: List[str] = []
    if goal_check["core_ratio_pct"] >= goal_check["core_ratio_goal_pct"]:
        tips.append(
            f"핵심 업무 비중이 {goal_check['core_ratio_pct']}%로 목표({goal_check['core_ratio_goal_pct']}%)를 달성했어요. 좋은 흐름이에요!"
        )
    else:
        gap = round(goal_check["core_ratio_goal_pct"] - goal_check["core_ratio_pct"], 1)
        tips.append(
            f"핵심 업무 비중이 목표보다 {gap}%p 낮았어요. 내일은 골든타임({rhythm['golden_hour_text']})에 핵심 문서부터 먼저 열어보는 건 어떨까요?"
        )

    if rhythm["fragmented_hour_text"]:
        tips.append(
            f"{rhythm['fragmented_hour_text']} 구간에 창 전환이 {rhythm['fragmented_switches']}회로 가장 잦았어요. 메신저·메일을 한 번에 묶어 확인하면 피로가 줄어들어요."
        )
    elif rhythm["deep_work_sec"] >= 3600:
        tips.append(
            f"20분 이상 끊기지 않은 깊은 집중 시간이 {rhythm['deep_work_text']}이나 쌓였어요. 오늘의 집중 패턴을 유지해 보세요."
        )

    if goal_check["comm_ratio_pct"] >= 28:
        tips.append(
            f"소통·메일·협업 비중이 {goal_check['comm_ratio_pct']}%였어요. 회의나 조율이 많은 날이었다면 오프라인 업무 메모로 함께 남겨두세요."
        )
    elif focus_blocks:
        fb = focus_blocks[0]
        tips.append(
            f"오늘 가장 몰입했던 순간은 {fb['start_time']}~{fb['end_time']} 「{fb['main_item']}」({fb['duration_text']}) 구간이었어요."
        )

    return headline, bullets, tips[:3]
