"""
워크펄스(WorkPulse) · 100% 로컬 자기 점검 업무 분석 엔진 (v1.1.0)
- 외부 AI 전송 없이 실행 파일명·창 제목·사용자 정의 규칙으로 업무 유형과 흐름을 자동 분석
- 몰입·전환(컨텍스트 스위칭) 진단, 나만의 골든타임 발견, 적극 편집 vs 열람 리듬,
  하루 목표 대비 달성률, 최근 7일 평균 대비 변화 비교, 따뜻한 자기 점검 브리프 생성
"""

from __future__ import annotations

import calendar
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


def get_all_categories(custom_categories: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    merged: List[Dict[str, Any]] = [{**c, "is_custom": False} for c in CATEGORY_META]
    seen = {c["id"] for c in CATEGORY_META}
    for cc in custom_categories or []:
        cid = str(cc.get("id") or cc.get("name") or "").strip()
        if not cid or cid in seen:
            continue
        seen.add(cid)
        merged.append({
            "id": cid,
            "color": str(cc.get("color") or "#2563EB"),
            "desc": str(cc.get("desc") or cc.get("description") or ""),
            "is_custom": True,
        })
    return merged


def get_category_color_map(custom_categories: Optional[List[Dict[str, Any]]] = None) -> Dict[str, str]:
    cmap = dict(CATEGORY_COLORS)
    for cc in custom_categories or []:
        cid = str(cc.get("id") or cc.get("name") or "").strip()
        if cid:
            cmap[cid] = str(cc.get("color") or "#2563EB")
    return cmap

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
    "herdr-app.exe": ("Herdr", "개발·자동화"),
    "claude.exe": ("Claude", "개발·자동화"),
    # 브라우저
    "chrome.exe": ("Chrome", "자료 조사·웹"),
    "msedge.exe": ("Microsoft Edge", "자료 조사·웹"),
    "whale.exe": ("네이버 웨일", "자료 조사·웹"),
    "firefox.exe": ("Firefox", "자료 조사·웹"),
    "brave.exe": ("Brave", "자료 조사·웹"),
    "arc.exe": ("Arc", "자료 조사·웹"),
    # 파일 정리·PDF·로컬 업무 도구
    "explorer.exe": ("파일 탐색기", "파일 정리·기타"),
    "acrobat.exe": ("Adobe Acrobat", "파일 정리·기타"),
    "acrord32.exe": ("Acrobat Reader", "파일 정리·기타"),
    "localpdf.exe": ("로컬 PDF", "파일 정리·기타"),
    "sumatrapdf.exe": ("SumatraPDF", "파일 정리·기타"),
    "alpdf.exe": ("알PDF", "파일 정리·기타"),
    "bandizip.exe": ("반디집", "파일 정리·기타"),
    "fileconverter.exe": ("파일 변환기", "파일 정리·기타"),
    "piishield.exe": ("PII 쉴드", "행정·업무 시스템"),
    "local-approval.exe": ("전자결재", "행정·업무 시스템"),
    "case-assistant.exe": ("사례관리 비서실", "행정·업무 시스템"),
    "사례관리 비서실.exe": ("사례관리 비서실", "행정·업무 시스템"),
    "local-document-editor.exe": ("일잘랩오피스", "문서·기안 작성"),
    "일잘랩오피스.exe": ("일잘랩오피스", "문서·기안 작성"),
    "jamovi.exe": ("jamovi", "표·예산·데이터"),
    "parkcapture.exe": ("박주임 캡쳐", "프레젠테이션·디자인"),
    "workpulse.exe": ("워크펄스", "파일 정리·기타"),
}

BROWSER_APPS = {"chrome.exe", "msedge.exe", "whale.exe", "firefox.exe", "brave.exe", "arc.exe"}

# 서비스·플랫폼 식별자 우선 매칭 (예: "2026 사업계획서 - Gmail"이 문서가 아닌 소통·메일로 정확히 분류되도록)
TITLE_SERVICE_KEYWORDS: List[Tuple[str, Tuple[str, ...]]] = [
    ("행정·업무 시스템", (
        "희망이음", "사회보장정보", "행복e음", "정부24", "복지로", "홈택스",
        "4대보험", "나라장터", "보탬e", "e나라도움", "사회복지시설정보",
    )),
    ("소통·메일·협업", (
        "gmail", "네이버 메일", "다음 메일", "한메일", "outlook", "받은편지함", "편지쓰기",
        "google meet", "google calendar", "slack", "microsoft teams", "zoom", "카카오톡", "잔디",
    )),
    ("표·예산·데이터", (
        "google sheets", "google 스프레드시트", ".xlsx", ".xls", ".csv",
    )),
    ("문서·기안 작성", (
        "google docs", "google 문서", "notion", ".hwpx", ".hwp", ".docx", ".doc", ".md",
        "티스토리", "네이버 블로그",
    )),
    ("프레젠테이션·디자인", (
        "canva", "미리캔버스", "figma", "망고보드", "google slides", "google 프레젠테이션",
        ".pptx", "유튜브 스튜디오", "capcut",
    )),
    ("개발·자동화", (
        "github", "apps script", "visual studio", "localhost", "127.0.0.1",
        "chatgpt", "claude", "gemini", "stack overflow", "cloudflare", "vercel", "supabase",
    )),
]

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


WEB_SERVICE_PATTERNS: List[Tuple[str, Tuple[str, ...]]] = [
    ("희망이음", ("희망이음", "사회보장정보", "사회복지시설정보")),
    ("행복e음", ("행복e음",)),
    ("정부24", ("정부24", "gov.kr")),
    ("복지로", ("복지로", "bokjiro")),
    ("홈택스", ("홈택스", "hometax")),
    ("나라장터", ("나라장터", "g2b")),
    ("보탬e", ("보탬e",)),
    ("e나라도움", ("e나라도움",)),
    ("4대보험", ("4대보험", "4insure")),
    ("VMS · 1365", ("vms", "1365")),
    ("Gmail", ("gmail", "받은편지함", "편지쓰기")),
    ("Google Sheets", ("google sheets", "google 스프레드시트")),
    ("Google Docs", ("google docs", "google 문서")),
    ("Google Slides", ("google slides", "google 프레젠테이션")),
    ("Google Drive", ("google drive", "google 드라이브")),
    ("Google Calendar", ("google calendar", "google 캘린더")),
    ("Google Meet", ("google meet",)),
    ("Outlook · M365", ("outlook", "office.com", "sharepoint", "onedrive")),
    ("Notion", ("notion",)),
    ("Slack", ("slack",)),
    ("잔디(JANDI)", ("잔디", "jandi")),
    ("Microsoft Teams", ("microsoft teams", "teams")),
    ("Zoom", ("zoom",)),
    ("네이버 메일", ("네이버 메일", "naver mail")),
    ("네이버 웍스", ("네이버웍스", "naver works")),
    ("네이버 블로그", ("네이버 블로그", "naver blog")),
    ("다음 메일", ("다음 메일", "한메일")),
    ("Canva", ("canva",)),
    ("미리캔버스", ("미리캔버스", "miricanvas")),
    ("Figma", ("figma",)),
    ("망고보드", ("망고보드",)),
    ("티스토리", ("티스토리", "tistory")),
    ("GitHub", ("github",)),
    ("ChatGPT", ("chatgpt", "openai")),
    ("Claude", ("claude",)),
    ("Gemini", ("gemini",)),
    ("Perplexity", ("perplexity",)),
    ("Stack Overflow", ("stack overflow",)),
    ("YouTube", ("youtube", "유튜브")),
    ("로컬 웹앱", ("localhost", "127.0.0.1")),
    ("Google 검색", ("google 검색", "google search")),
    ("네이버", ("naver", "네이버")),
]


def extract_web_service(app_name: str, window_title: str) -> Optional[str]:
    """브라우저 창 제목에서 웹 서비스 이름을 깔끔하게 추출한다 (비브라우저 앱은 None)."""
    app_low = (app_name or "").strip().lower()
    if app_low not in BROWSER_APPS:
        return None
    raw = (window_title or "").strip()
    if not raw:
        return "새 탭 · 기타"
    if "[민감" in raw or "보호됨" in raw:
        return "보호된 웹 페이지"

    # 브라우저 접미사("- Google Chrome", "- Naver Whale" 등)를 먼저 제거해 오탐 방지
    cleaned = clean_work_item(app_name, raw)
    cleaned_low = cleaned.lower()
    if cleaned_low in {"새 탭", "new tab", "chrome", "microsoft edge", "edge", "네이버 웨일", "firefox", "brave", "arc"}:
        return "새 탭 · 기타"

    for svc_name, keywords in WEB_SERVICE_PATTERNS:
        if any(kw in cleaned_low for kw in keywords):
            return svc_name

    # "페이지 제목 - 사이트명" 또는 "페이지 제목 | 사이트명" 패턴에서 짧은 서비스명 추출
    parts = re.split(r"\s+[-–—|·]\s+", cleaned)
    if len(parts) >= 2:
        tail = parts[-1].strip()
        if 2 <= len(tail) <= 24 and not re.search(r"\.(?:hwp|hwpx|docx?|xlsx?|pptx?|pdf)$", tail, re.IGNORECASE):
            return tail
    return "기타 웹 페이지"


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
        for cat, keywords in TITLE_SERVICE_KEYWORDS:
            if any(kw in title_low for kw in keywords):
                return app_display, cat, work_item
        for cat, keywords in TITLE_CATEGORY_KEYWORDS:
            if any(kw in title_low for kw in keywords):
                return app_display, cat, work_item

    if app_low in APP_DISPLAY_MAP:
        return app_display, APP_DISPLAY_MAP[app_low][1], work_item

    for cat, keywords in TITLE_SERVICE_KEYWORDS:
        if any(kw in title_low for kw in keywords):
            return app_display, cat, work_item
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
    custom_categories: Optional[List[Dict[str, Any]]] = None,
    project_tags: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    end_d = end_date or start_date
    is_single_day = start_date == end_d
    cat_color_map = get_category_color_map(custom_categories)
    tag_rules = project_tags or []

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
    tag_sec: Dict[str, int] = defaultdict(int)
    tag_items: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
    tag_colors: Dict[str, str] = {}
    web_sec: Dict[str, int] = defaultdict(int)
    web_cat_sec: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
    web_items: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))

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
        title_hay = f"{s.get('window_title', '')} {work_item}".lower()
        app_low = (app_name or "").strip().lower()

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

        # 브라우저 웹 서비스별 분류 집계
        web_svc = extract_web_service(app_name, s.get("window_title") or work_item)
        if web_svc:
            web_sec[web_svc] += dur
            web_cat_sec[web_svc][cat] += dur
            web_items[web_svc][work_item] += dur

        # 프로젝트 #태그 매칭 (동일 태그 중복 합산 방지)
        if tag_rules:
            matched_tags: set[str] = set()
            for tr in tag_rules:
                tname = str(tr.get("tag_name") or "").strip().lstrip("#")
                pat = str(tr.get("pattern") or "").strip().lower()
                if not tname or not pat or tname in matched_tags:
                    continue
                mtype = tr.get("match_type", "title")
                hit = (app_low == pat) if mtype == "app" else (pat in title_hay)
                if hit:
                    matched_tags.add(tname)
                    tag_sec[tname] += dur
                    tag_items[tname][work_item] += dur
                    if tname not in tag_colors:
                        tag_colors[tname] = str(tr.get("color") or "#4F46E5")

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
            "color": cat_color_map.get(cat, "#64748B"),
            "top_items": [
                {"title": t, "seconds": d, "duration_text": format_duration_ko(d)}
                for t, d in top_sub
            ],
        })

    # 프로젝트 #태그 리스트
    tags: List[Dict[str, Any]] = []
    for tname, sec in sorted(tag_sec.items(), key=lambda x: x[1], reverse=True):
        pct = round((sec / total_active_sec) * 100, 1) if total_active_sec > 0 else 0.0
        top_sub = sorted(tag_items[tname].items(), key=lambda x: x[1], reverse=True)[:3]
        tags.append({
            "tag": tname,
            "color": tag_colors.get(tname, "#4F46E5"),
            "seconds": sec,
            "duration_text": format_duration_ko(sec),
            "percent": pct,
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
            "color": cat_color_map.get(cat, "#64748B"),
            "seconds": sec,
            "duration_text": format_duration_ko(sec),
            "percent": pct,
        })

    # 브라우저 웹 서비스 리스트 (Top 10)
    web_total_sec = sum(web_sec.values())
    web_services: List[Dict[str, Any]] = []
    for svc_name, sec in sorted(web_sec.items(), key=lambda x: x[1], reverse=True)[:10]:
        dom_cat = max(web_cat_sec[svc_name].items(), key=lambda x: x[1])[0] if web_cat_sec[svc_name] else "자료 조사·웹"
        pct_web = round((sec / web_total_sec) * 100, 1) if web_total_sec > 0 else 0.0
        pct_total = round((sec / total_active_sec) * 100, 1) if total_active_sec > 0 else 0.0
        top_pages = sorted(web_items[svc_name].items(), key=lambda x: x[1], reverse=True)[:2]
        web_services.append({
            "service": svc_name,
            "category": dom_cat,
            "color": cat_color_map.get(dom_cat, "#4F46E5"),
            "seconds": sec,
            "duration_text": format_duration_ko(sec),
            "percent_of_web": pct_web,
            "percent": pct_total,
            "top_items": [
                {"title": t, "seconds": d, "duration_text": format_duration_ko(d)}
                for t, d in top_pages
            ],
        })

    # 주요 작업 문서/화면 Top 12
    top_work_items: List[Dict[str, Any]] = []
    for (witem, app_disp, cat), sec in sorted(item_sec.items(), key=lambda x: x[1], reverse=True)[:12]:
        pct = round((sec / total_active_sec) * 100, 1) if total_active_sec > 0 else 0.0
        top_work_items.append({
            "work_item": witem,
            "app_display": app_disp,
            "category": cat,
            "color": cat_color_map.get(cat, "#64748B"),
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
                "color": cat_color_map.get(c, "#64748B"),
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
            "dominant_color": cat_color_map.get(dom_cat or "", "#CBD5E1"),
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
                "color": cat_color_map.get(cat, "#64748B"),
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

    # 일간(최근 7일 평균 대비) & 주간(직전 7일 합산 대비) 변화 비교
    comparison: Optional[Dict[str, Any]] = None
    if baseline_sessions is not None and total_active_sec > 0:
        if is_single_day:
            base = _compute_baseline_metrics(baseline_sessions, core_categories)
            if base:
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
                    "mode": "daily_avg",
                    "avg_active_text": format_duration_ko(base["avg_active_sec"]),
                    "delta_active_min": delta_active_min,
                    "delta_core_pct": delta_core_pct,
                    "delta_switches_pct": delta_sw_pct,
                    "summary_line": summary_line,
                }
        else:
            prev_active = [s for s in baseline_sessions if not s.get("is_idle")]
            prev_total_sec = sum(int(s["duration_sec"]) for s in prev_active)
            if prev_total_sec >= 600:
                prev_core_sec = sum(int(s["duration_sec"]) for s in prev_active if s["category"] in core_categories)
                prev_core_pct = round((prev_core_sec / prev_total_sec) * 100.0, 1)
                prev_sw = 0
                prev_k = None
                for x in prev_active:
                    k = (x["app_display"], x["category"])
                    if prev_k is not None and k != prev_k:
                        prev_sw += 1
                    prev_k = k
                prev_sph = round(prev_sw / max(0.25, prev_total_sec / 3600.0), 1)
                delta_active_min = int(round((total_active_sec - prev_total_sec) / 60.0))
                delta_core_pct = round(core_ratio_pct - prev_core_pct, 1)
                delta_sw_pct = (
                    round(((switches_per_hour - prev_sph) / prev_sph) * 100.0, 1)
                    if prev_sph > 0
                    else 0.0
                )
                parts = []
                if abs(delta_active_min) >= 15:
                    sign = "+" if delta_active_min > 0 else "-"
                    parts.append(f"PC 작업 {sign}{format_duration_ko(abs(delta_active_min) * 60)}")
                if abs(delta_core_pct) >= 2.0:
                    parts.append(f"핵심 비중 {'+' if delta_core_pct > 0 else ''}{delta_core_pct}%p")
                if abs(delta_sw_pct) >= 8.0:
                    parts.append(f"전환 빈도 {abs(delta_sw_pct):.0f}% {'증가' if delta_sw_pct > 0 else '감소'}")
                summary_line = (
                    "직전 7일 대비 " + (", ".join(parts) if parts else "비슷한 주간 페이스를 유지했어요.")
                )
                comparison = {
                    "mode": "weekly_prev",
                    "prev_active_sec": prev_total_sec,
                    "prev_active_text": format_duration_ko(prev_total_sec),
                    "prev_core_pct": prev_core_pct,
                    "prev_switches_per_hour": prev_sph,
                    "delta_active_min": delta_active_min,
                    "delta_core_pct": delta_core_pct,
                    "delta_switches_pct": delta_sw_pct,
                    "summary_line": summary_line,
                }

    # 컨텍스트 스위칭 방해 요인 Top 3 분석 (핵심 업무 중 비핵심 앱/웹서비스로 5분 이내 전환)
    driver_stats: Dict[Tuple[str, str], Dict[str, Any]] = {}
    total_interruptions = 0
    for idx in range(1, len(active_sessions)):
        prev_s = active_sessions[idx - 1]
        cur_s = active_sessions[idx]
        if prev_s.get("date_str") != cur_s.get("date_str"):
            continue
        gap = float(cur_s["start_ts"]) - float(prev_s["end_ts"])
        if gap > 300.0:
            continue
        prev_cat = prev_s.get("category") or "파일 정리·기타"
        cur_cat = cur_s.get("category") or "파일 정리·기타"
        if prev_cat not in core_categories or cur_cat in core_categories:
            continue

        cur_app = cur_s.get("app_name") or ""
        cur_disp = cur_s.get("app_display") or get_app_display(cur_app)
        cur_svc = extract_web_service(cur_app, cur_s.get("window_title") or cur_s.get("work_item") or "")
        if cur_svc and cur_svc not in {"기타 웹 페이지", "새 탭 · 기타", "보호된 웹 페이지"}:
            drv_label = cur_svc
        else:
            drv_label = cur_disp

        dkey = (drv_label, cur_cat)
        entry = driver_stats.get(dkey)
        if entry is None:
            entry = {
                "label": drv_label,
                "app_display": cur_disp,
                "category": cur_cat,
                "color": cat_color_map.get(cur_cat, "#64748B"),
                "count": 0,
                "bounce_count": 0,
                "total_sec": 0,
            }
            driver_stats[dkey] = entry

        entry["count"] += 1
        entry["total_sec"] += int(cur_s["duration_sec"])
        total_interruptions += 1

        if idx + 1 < len(active_sessions):
            nxt_s = active_sessions[idx + 1]
            if (
                nxt_s.get("date_str") == cur_s.get("date_str")
                and (float(nxt_s["start_ts"]) - float(cur_s["end_ts"])) <= 300.0
                and (nxt_s.get("category") or "") in core_categories
            ):
                entry["bounce_count"] += 1

    interruption_drivers: List[Dict[str, Any]] = []
    for drv in sorted(driver_stats.values(), key=lambda x: (x["count"], x["total_sec"]), reverse=True)[:3]:
        avg_stay = int(round(drv["total_sec"] / max(1, drv["count"])))
        interruption_drivers.append({
            **drv,
            "avg_stay_sec": avg_stay,
            "avg_stay_text": format_duration_ko(avg_stay),
            "total_text": format_duration_ko(drv["total_sec"]),
        })
    rhythm["interruption_count"] = total_interruptions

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
        interruption_drivers=interruption_drivers,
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
        "tags": tags,
        "programs": programs,
        "web_services": web_services,
        "web_total_sec": web_total_sec,
        "web_total_text": format_duration_ko(web_total_sec) if web_total_sec else "0분",
        "interruption_drivers": interruption_drivers,
        "top_work_items": top_work_items,
        "hourly": hourly,
        "focus_blocks": significant_blocks,
    }


def summarize_focus_sessions(focus_sessions: List[Dict[str, Any]]) -> Dict[str, Any]:
    """집중 세션(딥워크/포모도로) 목록의 완료율·총 집중 시간·방해 통계를 집계."""
    items = focus_sessions or []
    total_count = len(items)
    completed_count = sum(1 for x in items if int(x.get("completed") or 0) == 1)
    total_actual_sec = sum(max(0, int(x.get("actual_sec") or 0)) for x in items)
    total_distractions = sum(max(0, int(x.get("distractions") or 0)) for x in items)
    completion_rate_pct = round((completed_count / total_count) * 100.0, 1) if total_count > 0 else 0.0
    avg_distractions = round(total_distractions / total_count, 1) if total_count > 0 else 0.0
    return {
        "total_count": total_count,
        "completed_count": completed_count,
        "completion_rate_pct": completion_rate_pct,
        "total_actual_sec": total_actual_sec,
        "total_actual_text": format_duration_ko(total_actual_sec) if total_actual_sec else "0분",
        "total_distractions": total_distractions,
        "avg_distractions": avg_distractions,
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
    interruption_drivers: Optional[List[Dict[str, Any]]] = None,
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

    top_drv = (interruption_drivers or [None])[0]
    if top_drv and top_drv["count"] >= 2:
        tips.append(
            f"핵심 업무 중 「{top_drv['label']}」 쪽으로 {top_drv['count']}회(평균 {top_drv['avg_stay_text']}) 전환했어요. 집중할 때 알림을 잠시 줄이면 흐름이 덜 끊겨요."
        )
    elif rhythm["fragmented_hour_text"]:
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


def build_worklog_draft(
    analysis: Dict[str, Any],
    reflection: Optional[Dict[str, Any]],
    settings: Dict[str, Any],
    *,
    scope: str = "daily",
    fmt: str = "plain",
) -> Dict[str, Any]:
    """한글·워드·그룹웨어 붙여넣기용(plain) 또는 Notion/Obsidian용(markdown) 업무일지 초안 생성."""
    ref = reflection or {}
    profile = settings.get("profile") or {}
    who = " · ".join(
        x for x in [str(profile.get("department") or "").strip(), str(profile.get("user_name") or "").strip()] if x
    )
    date_label = (
        analysis["start_date"]
        if analysis["start_date"] == analysis["end_date"]
        else f"{analysis['start_date']} ~ {analysis['end_date']}"
    )
    scope_ko = "주간 업무 보고 초안" if scope == "weekly" else "일일 업무일지 초안"
    gc = analysis.get("goal_check") or {}
    rhythm = analysis.get("rhythm") or {}
    is_md = fmt == "markdown"

    lines: List[str] = []
    if is_md:
        lines.append(f"# {scope_ko} ({date_label})")
        if who:
            lines.append(f"- **작성자**: {who}")
        lines.append(
            f"- **총 업무 시간**: {gc.get('total_work_with_offline_text', analysis['total_active_text'])} "
            f"(PC {analysis['total_active_text']} / 오프라인 {gc.get('offline_total_text', '0분')})"
        )
        lines.append(
            f"- **몰입 리듬**: {rhythm.get('rhythm_grade', '-')} · 깊은 집중 {rhythm.get('deep_work_text', '0분')} · 핵심 업무 비중 {gc.get('core_ratio_pct', 0)}%"
        )
    else:
        lines.append(f"[{scope_ko}] {date_label}")
        if who:
            lines.append(f"작성자: {who}")
        lines.append(
            f"총 업무 시간: {gc.get('total_work_with_offline_text', analysis['total_active_text'])} "
            f"(PC {analysis['total_active_text']}, 오프라인 {gc.get('offline_total_text', '0분')})"
        )
        lines.append(
            f"몰입 리듬: {rhythm.get('rhythm_grade', '-')} / 깊은 집중 {rhythm.get('deep_work_text', '0분')} / 핵심 업무 비중 {gc.get('core_ratio_pct', 0)}%"
        )

    # 1. 업무 유형별 수행 내역
    lines.append("")
    lines.append("## 1. 업무 유형별 수행 내역" if is_md else "■ 1. 업무 유형별 수행 내역")
    if analysis.get("categories"):
        for c in analysis["categories"]:
            sub_items = [it["title"] for it in (c.get("top_items") or [])[:3]]
            if is_md:
                lines.append(f"- **{c['category']}** — {c['duration_text']} ({c['percent']}%)")
                for st in sub_items:
                    lines.append(f"  - {st}")
            else:
                lines.append(f"• {c['category']}: {c['duration_text']} ({c['percent']}%)")
                if sub_items:
                    lines.append(f"  - 주요 작업: {', '.join(sub_items)}")
    else:
        lines.append("- 기록된 PC 업무가 없습니다.")

    # 2. 프로젝트 태그별 요약 (있을 경우)
    if analysis.get("tags"):
        lines.append("")
        lines.append("## 2. 프로젝트별 투입 시간" if is_md else "■ 2. 프로젝트별 투입 시간")
        for t in analysis["tags"]:
            bullet = "-" if is_md else "•"
            sub = ", ".join(it["title"] for it in (t.get("top_items") or [])[:2])
            tail = f" ({sub})" if sub else ""
            lines.append(f"{bullet} #{t['tag']}: {t['duration_text']} ({t['percent']}%){tail}")

    # 3. 주요 작업 문서 Top 8
    sec_idx = 3 if analysis.get("tags") else 2
    if analysis.get("top_work_items"):
        lines.append("")
        lines.append(f"## {sec_idx}. 주요 작업·문서 목록" if is_md else f"■ {sec_idx}. 주요 작업·문서 목록")
        for idx, w in enumerate(analysis["top_work_items"][:8], 1):
            if is_md:
                lines.append(f"{idx}. **{w['work_item']}** (`{w['app_display']}` · {w['category']}) — {w['duration_text']}")
            else:
                lines.append(f"  {idx}) {w['work_item']} [{w['app_display']} / {w['duration_text']}]")
        sec_idx += 1

    # 4. 회의·상담 등 오프라인 업무
    offline_list = list(ref.get("offline_activities") or [])
    if offline_list:
        lines.append("")
        lines.append(f"## {sec_idx}. 회의·상담·외근 (오프라인 업무)" if is_md else f"■ {sec_idx}. 회의·상담·외근 (오프라인 업무)")
        for off in offline_list:
            bullet = "-" if is_md else "•"
            lines.append(f"{bullet} [{off.get('kind', '업무')}] {off.get('title', '')} ({int(off.get('minutes', 0))}분)")
        sec_idx += 1

    # 5. 오늘의 핵심 할 일 체크리스트 (있을 경우)
    tasks_list = list(ref.get("today_tasks") or [])
    if tasks_list:
        lines.append("")
        lines.append(f"## {sec_idx}. 핵심 할 일 체크리스트" if is_md else f"■ {sec_idx}. 핵심 할 일 체크리스트")
        for tk in tasks_list:
            mark = "[x]" if tk.get("done") else "[ ]"
            if is_md:
                lines.append(f"- {mark} {tk.get('text', '')}")
            else:
                sym = "✓" if tk.get("done") else "□"
                lines.append(f"  {sym} {tk.get('text', '')}")
        sec_idx += 1

    # 6. 회고 및 차기 계획
    if ref.get("done_well") or ref.get("tomorrow_first"):
        lines.append("")
        lines.append(f"## {sec_idx}. 회고 및 다음 업무 계획" if is_md else f"■ {sec_idx}. 회고 및 다음 업무 계획")
        if ref.get("done_well"):
            lines.append(f"- **주요 성과 / 돌아보기**: {ref['done_well']}" if is_md else f"• 주요 성과 / 돌아보기: {ref['done_well']}")
        if ref.get("tomorrow_first"):
            lines.append(f"- **다음 우선 추진 사항**: {ref['tomorrow_first']}" if is_md else f"• 다음 우선 추진 사항: {ref['tomorrow_first']}")

    ext = "md" if is_md else "txt"
    safe_date = date_label.replace(" ~ ", "_")
    return {
        "title": f"{scope_ko} ({date_label})",
        "format": fmt,
        "filename": f"workpulse_worklog_{safe_date}.{ext}",
        "content": "\n".join(lines),
    }


def analyze_month(
    year: int,
    month: int,
    sessions: List[Dict[str, Any]],
    ref_map: Dict[str, Dict[str, Any]],
    focus_sessions: List[Dict[str, Any]],
    *,
    goals: Optional[Dict[str, Any]] = None,
    custom_categories: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """월간 캘린더 히트맵, 날짜별 일기록(주요 작업·카테고리·회고/일기), 주차별 트렌드, 컨디션-몰입 상관 분석을 생성한다."""
    goals_cfg = goals or {}
    cat_color_map = get_category_color_map(custom_categories)
    daily_goal_min = max(30, int(goals_cfg.get("daily_focus_goal_min", 240)))
    daily_goal_sec = daily_goal_min * 60
    core_categories = set(
        goals_cfg.get("core_categories")
        or ["문서·기안 작성", "표·예산·데이터", "행정·업무 시스템", "개발·자동화"]
    )

    first_weekday, days_in_month = calendar.monthrange(year, month)  # 0=Mon .. 6=Sun
    by_day: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for s in sessions:
        if not s.get("is_idle"):
            by_day[s["date_str"]].append(s)

    focus_by_day: Dict[str, int] = defaultdict(int)
    for fs in focus_sessions:
        if fs.get("completed"):
            focus_by_day[fs["date_str"]] += 1

    days: List[Dict[str, Any]] = []
    weekly_buckets: Dict[int, Dict[str, Any]] = {}
    weekday_totals: Dict[int, List[int]] = defaultdict(list)

    total_month_work_sec = 0
    total_month_deep_sec = 0
    active_days_count = 0
    goal_met_days = 0
    reflection_days = 0
    mood_values: List[int] = []
    mood_low_sw: List[int] = []
    mood_high_sw: List[int] = []
    deep_high_mood: List[int] = []
    deep_low_mood: List[int] = []
    current_streak = 0
    best_streak = 0

    for day_num in range(1, days_in_month + 1):
        dstr = f"{year:04d}-{month:02d}-{day_num:02d}"
        dt = datetime(year, month, day_num)
        wd = dt.weekday()
        week_idx = (first_weekday + day_num - 1) // 7 + 1

        day_sessions = by_day.get(dstr, [])
        active_sec = sum(int(s["duration_sec"]) for s in day_sessions)
        core_sec = sum(int(s["duration_sec"]) for s in day_sessions if s["category"] in core_categories)

        first_ts = min((float(s["start_ts"]) for s in day_sessions), default=None)
        last_ts = max((float(s["end_ts"]) for s in day_sessions), default=None)

        # 전환 횟수, 20분+ 딥워크, 날짜별 카테고리/주요 작업 집계
        switches = 0
        prev_key = None
        deep_sec = 0
        cur_cat = None
        cur_end = 0.0
        cur_dur = 0
        day_cat_sec: Dict[str, int] = defaultdict(int)
        day_item_sec: Dict[Tuple[str, str, str], int] = defaultdict(int)
        for s in day_sessions:
            cat = s["category"] or "파일 정리·기타"
            app_disp = s["app_display"] or get_app_display(s["app_name"])
            witem = s["work_item"] or app_disp
            dur = int(s["duration_sec"])

            day_cat_sec[cat] += dur
            day_item_sec[(witem, app_disp, cat)] += dur

            k = (app_disp, cat)
            if prev_key is not None and k != prev_key:
                switches += 1
            prev_key = k

            st = float(s["start_ts"])
            et = float(s["end_ts"])
            if cur_cat == cat and (st - cur_end) <= 180:
                cur_end = max(cur_end, et)
                cur_dur += dur
            else:
                if cur_dur >= 1200:
                    deep_sec += cur_dur
                cur_cat = cat
                cur_end = et
                cur_dur = dur
        if cur_dur >= 1200:
            deep_sec += cur_dur

        top_categories = [
            {
                "category": c,
                "color": cat_color_map.get(c, "#64748B"),
                "seconds": sec,
                "duration_text": format_duration_ko(sec),
                "percent": round((sec / active_sec) * 100.0, 1) if active_sec > 0 else 0.0,
            }
            for c, sec in sorted(day_cat_sec.items(), key=lambda x: x[1], reverse=True)[:4]
        ]
        top_work_items = [
            {
                "work_item": wi,
                "app_display": ad,
                "category": ct,
                "color": cat_color_map.get(ct, "#64748B"),
                "seconds": sec,
                "duration_text": format_duration_ko(sec),
            }
            for (wi, ad, ct), sec in sorted(day_item_sec.items(), key=lambda x: x[1], reverse=True)[:5]
        ]

        ref = ref_map.get(dstr) or {}
        offline_list = list(ref.get("offline_activities") or [])
        today_tasks = list(ref.get("today_tasks") or [])
        offline_min = sum(max(0, int(x.get("minutes") or 0)) for x in offline_list)
        total_work_sec = active_sec + offline_min * 60
        goal_pct = round(min(150.0, (total_work_sec / max(1, daily_goal_sec)) * 100.0), 1)
        core_pct = round((core_sec / active_sec) * 100.0, 1) if active_sec > 0 else 0.0
        sph = round(switches / max(0.25, active_sec / 3600.0), 1) if active_sec >= 300 else 0.0
        mood = int(ref.get("mood") or 0)
        done_well = str(ref.get("done_well") or "")
        tomorrow_first = str(ref.get("tomorrow_first") or "")
        tomorrow_first_done = bool(ref.get("tomorrow_first_done", False))
        has_diary = bool(done_well.strip() or tomorrow_first.strip())
        has_ref = bool(mood or has_diary or offline_min > 0 or today_tasks)

        if total_work_sec <= 0:
            level = 0
        elif goal_pct < 35:
            level = 1
        elif goal_pct < 70:
            level = 2
        elif goal_pct < 100:
            level = 3
        else:
            level = 4

        if total_work_sec >= 300:
            active_days_count += 1
            total_month_work_sec += total_work_sec
            total_month_deep_sec += deep_sec
            weekday_totals[wd].append(total_work_sec)
            current_streak += 1
            best_streak = max(best_streak, current_streak)
        else:
            current_streak = 0

        if goal_pct >= 100:
            goal_met_days += 1
        if has_ref:
            reflection_days += 1
        if mood > 0:
            mood_values.append(mood)
            if active_sec >= 600:
                if sph <= 8.0:
                    mood_low_sw.append(mood)
                else:
                    mood_high_sw.append(mood)
                if mood >= 4:
                    deep_high_mood.append(deep_sec)
                elif mood <= 2:
                    deep_low_mood.append(deep_sec)

        if week_idx not in weekly_buckets:
            weekly_buckets[week_idx] = {
                "week": week_idx,
                "label": f"{week_idx}주차",
                "work_sec": 0,
                "deep_sec": 0,
                "core_pcts": [],
                "moods": [],
                "active_days": 0,
            }
        wb = weekly_buckets[week_idx]
        wb["work_sec"] += total_work_sec
        wb["deep_sec"] += deep_sec
        if active_sec >= 300:
            wb["core_pcts"].append(core_pct)
            wb["active_days"] += 1
        if mood > 0:
            wb["moods"].append(mood)

        days.append({
            "date_str": dstr,
            "day": day_num,
            "weekday": wd,
            "first_active": format_hhmm(first_ts),
            "last_active": format_hhmm(last_ts),
            "active_sec": active_sec,
            "active_text": format_duration_ko(active_sec) if active_sec else "0분",
            "offline_min": offline_min,
            "offline_activities": offline_list,
            "today_tasks": today_tasks,
            "total_work_sec": total_work_sec,
            "total_work_text": format_duration_ko(total_work_sec) if total_work_sec else "기록 없음",
            "goal_progress_pct": goal_pct,
            "core_ratio_pct": core_pct,
            "deep_work_sec": deep_sec,
            "deep_work_text": format_duration_ko(deep_sec) if deep_sec else "0분",
            "switches_per_hour": sph,
            "mood": mood,
            "done_well": done_well,
            "tomorrow_first": tomorrow_first,
            "tomorrow_first_done": tomorrow_first_done,
            "has_diary": has_diary,
            "has_reflection": has_ref,
            "top_categories": top_categories,
            "top_work_items": top_work_items,
            "focus_completed": focus_by_day.get(dstr, 0),
            "level": level,
        })

    weekly_trend = []
    for w_idx in sorted(weekly_buckets.keys()):
        wb = weekly_buckets[w_idx]
        avg_core = round(sum(wb["core_pcts"]) / len(wb["core_pcts"]), 1) if wb["core_pcts"] else 0.0
        avg_mood = round(sum(wb["moods"]) / len(wb["moods"]), 1) if wb["moods"] else None
        weekly_trend.append({
            "week": wb["week"],
            "label": wb["label"],
            "work_sec": wb["work_sec"],
            "work_hours": round(wb["work_sec"] / 3600.0, 1),
            "work_text": format_duration_ko(wb["work_sec"]),
            "deep_text": format_duration_ko(wb["deep_sec"]),
            "avg_core_pct": avg_core,
            "avg_mood": avg_mood,
            "active_days": wb["active_days"],
        })

    # 컨디션-몰입 상관 인사이트 생성
    insights: List[str] = []
    wd_names = ["월", "화", "수", "목", "금", "토", "일"]
    if mood_low_sw and mood_high_sw:
        avg_lo = round(sum(mood_low_sw) / len(mood_low_sw), 1)
        avg_hi = round(sum(mood_high_sw) / len(mood_high_sw), 1)
        if avg_lo >= avg_hi + 0.3:
            insights.append(
                f"전환이 적은 날(시간당 8회 이하)의 평균 만족도는 {avg_lo}점으로, 전환이 잦았던 날({avg_hi}점)보다 높았어요."
            )
        else:
            insights.append(
                f"이번 달 컨디션 점수는 전환이 적은 날 평균 {avg_lo}점, 전환이 잦은 날 평균 {avg_hi}점을 기록했어요."
            )
    if deep_high_mood and deep_low_mood:
        avg_dh = int(round(sum(deep_high_mood) / len(deep_high_mood)))
        avg_dl = int(round(sum(deep_low_mood) / len(deep_low_mood)))
        insights.append(
            f"만족도 4~5점인 날의 평균 깊은 집중(20분+) 시간은 {format_duration_ko(avg_dh)}이었어요 (버거웠던 날 평균 {format_duration_ko(avg_dl)})."
        )
    if weekday_totals:
        best_wd = max(weekday_totals.items(), key=lambda kv: sum(kv[1]) / len(kv[1]))
        avg_wd_sec = int(round(sum(best_wd[1]) / len(best_wd[1])))
        insights.append(
            f"{month}월에 가장 업무 리듬이 활발했던 요일은 {wd_names[best_wd[0]]}요일(평균 {format_duration_ko(avg_wd_sec)})이었어요."
        )
    if goal_met_days > 0:
        insights.append(
            f"하루 집중 목표({format_duration_ko(daily_goal_sec)})를 {goal_met_days}일 달성했고, 최장 연속 기록은 {best_streak}일이에요."
        )
    if not insights:
        insights.append("기록과 셀프 회고(컨디션 점수)가 며칠 쌓이면 나만의 요일·몰입 상관 패턴을 자동으로 분석해 드려요.")

    avg_mood_all = round(sum(mood_values) / len(mood_values), 1) if mood_values else None
    return {
        "year": year,
        "month": month,
        "label": f"{year}년 {month}월",
        "first_weekday": first_weekday,
        "days_in_month": days_in_month,
        "summary": {
            "total_work_sec": total_month_work_sec,
            "total_work_text": format_duration_ko(total_month_work_sec),
            "total_deep_sec": total_month_deep_sec,
            "total_deep_text": format_duration_ko(total_month_deep_sec),
            "active_days": active_days_count,
            "goal_met_days": goal_met_days,
            "reflection_days": reflection_days,
            "avg_mood": avg_mood_all,
            "best_streak": best_streak,
            "focus_completed_total": sum(focus_by_day.values()),
        },
        "days": days,
        "weekly_trend": weekly_trend,
        "insights": insights[:4],
    }


def build_printable_report_html(
    data: Dict[str, Any],
    reflection: Optional[Dict[str, Any]],
    settings: Dict[str, Any],
    *,
    scope: str = "daily",
    focus_summary: Optional[Dict[str, Any]] = None,
) -> str:
    """브라우저 인쇄 및 PDF 저장(Ctrl+P)에 최적화된 독립형 HTML 리포트를 생성한다."""
    import html as _html

    esc = _html.escape
    profile = settings.get("profile") or {}
    who = " · ".join(
        x for x in [str(profile.get("department") or "").strip(), str(profile.get("user_name") or "").strip()] if x
    ) or "나의 업무 기록"
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    common_css = """
    <style>
      @page { size: A4; margin: 14mm 14mm; }
      * { box-sizing: border-box; }
      body {
        margin: 0; padding: 24px 16px 48px;
        background: #F1F5F9; color: #0F172A;
        font-family: 'Pretendard','Malgun Gothic','Apple SD Gothic Neo',sans-serif;
        line-height: 1.55; -webkit-print-color-adjust: exact; print-color-adjust: exact;
      }
      .toolbar {
        max-width: 820px; margin: 0 auto 14px; display: flex; justify-content: space-between; align-items: center; gap: 10px;
        background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 12px; padding: 10px 16px;
      }
      .toolbar-hint { font-size: 12.5px; color: #475569; }
      .toolbar-btns { display: flex; gap: 8px; }
      .btn {
        border: 1px solid #CBD5E1; background: #FFFFFF; color: #0F172A; border-radius: 8px;
        padding: 7px 14px; font-size: 13px; font-weight: 700; cursor: pointer;
      }
      .btn-primary { background: #1D4ED8; border-color: #1D4ED8; color: #FFFFFF; }
      .sheet {
        max-width: 820px; margin: 0 auto; background: #FFFFFF; border: 1px solid #E2E8F0;
        border-radius: 16px; padding: 28px 32px; box-shadow: 0 4px 18px rgba(15,23,42,0.06);
      }
      .doc-head {
        display: flex; justify-content: space-between; align-items: flex-end; gap: 16px;
        padding-bottom: 16px; border-bottom: 2px solid #0F172A; margin-bottom: 20px;
      }
      .eyebrow { font-size: 11px; font-weight: 800; letter-spacing: 0.08em; color: #1D4ED8; text-transform: uppercase; }
      h1 { margin: 4px 0 0; font-size: 22px; line-height: 1.3; }
      .meta { text-align: right; font-size: 12px; color: #475569; }
      .hero {
        background: #F8FAFC; border: 1px solid #E2E8F0; border-left: 4px solid #1D4ED8;
        border-radius: 10px; padding: 14px 16px; margin-bottom: 18px;
      }
      .hero-title { font-size: 15px; font-weight: 700; margin-bottom: 6px; }
      .hero ul { margin: 6px 0 0 18px; padding: 0; font-size: 13px; color: #334155; }
      .kpi-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 20px; }
      .kpi { border: 1px solid #E2E8F0; border-radius: 10px; padding: 11px 12px; background: #F8FAFC; }
      .kpi-lbl { font-size: 11px; color: #475569; font-weight: 700; }
      .kpi-val { font-size: 18px; font-weight: 800; color: #0F172A; margin-top: 3px; }
      .kpi-sub { font-size: 11px; color: #64748B; margin-top: 2px; }
      .sec { margin-top: 20px; break-inside: avoid; }
      .sec-title { font-size: 14.5px; font-weight: 800; color: #0F172A; margin: 0 0 10px; padding-bottom: 5px; border-bottom: 1px solid #E2E8F0; }
      .bar-row { margin-bottom: 9px; }
      .bar-top { display: flex; justify-content: space-between; font-size: 12.5px; margin-bottom: 3px; }
      .bar-track { height: 7px; background: #E2E8F0; border-radius: 999px; overflow: hidden; }
      .bar-fill { height: 7px; border-radius: 999px; }
      .bar-sub { font-size: 11px; color: #64748B; margin-top: 2px; }
      .hourly-strip { display: flex; align-items: flex-end; gap: 3px; height: 74px; padding: 8px 6px 4px; background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 10px; }
      .h-col { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: flex-end; height: 100%; }
      .h-bar { width: 100%; max-width: 18px; border-radius: 3px 3px 1px 1px; }
      .h-lbl { font-size: 9px; color: #64748B; margin-top: 3px; }
      table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
      th, td { padding: 7px 8px; border-bottom: 1px solid #E2E8F0; text-align: left; }
      th { background: #F8FAFC; font-size: 11.5px; color: #475569; font-weight: 700; }
      td.num, th.num { text-align: right; white-space: nowrap; }
      .pill { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 700; background: #EEF2FF; color: #3730A3; margin: 2px 4px 2px 0; }
      .ref-box { background: #ECFDF5; border: 1px solid #A7F3D0; border-radius: 10px; padding: 14px 16px; font-size: 13px; }
      .ref-box h3 { margin: 0 0 6px; font-size: 13px; color: #065F46; }
      .task-ul { list-style: none; padding: 0; margin: 4px 0 8px; }
      .task-ul li { margin: 2px 0; font-size: 12.5px; }
      .foot { margin-top: 24px; padding-top: 12px; border-top: 1px solid #E2E8F0; font-size: 11px; color: #64748B; display: flex; justify-content: space-between; }
      @media print {
        body { background: #FFFFFF; padding: 0; }
        .toolbar { display: none !important; }
        .sheet { border: none; box-shadow: none; padding: 0; max-width: 100%; border-radius: 0; }
      }
    </style>
    """

    if scope == "monthly":
        s = data.get("summary") or {}
        title_str = f"{data.get('label', '')} 월간 업무 리포트"
        weeks_rows = "".join(
            f"<tr><td>{esc(w['label'])}</td><td class='num'>{w['active_days']}일</td>"
            f"<td class='num'><strong>{esc(w['work_text'])}</strong></td>"
            f"<td class='num'>{esc(w['deep_text'])}</td><td class='num'>{w['avg_core_pct']}%</td>"
            f"<td class='num'>{w['avg_mood'] if w.get('avg_mood') is not None else '-'}</td></tr>"
            for w in (data.get("weekly_trend") or [])
        ) or "<tr><td colspan='6'>이번 달 기록이 없습니다.</td></tr>"

        ins_lis = "".join(f"<li>{esc(i)}</li>" for i in (data.get("insights") or []))
        day_rows = ""
        for d in (data.get("days") or []):
            if d.get("total_work_sec", 0) <= 0 and not d.get("has_reflection"):
                continue
            memo = (d.get("done_well") or "").strip() or (d.get("top_work_items")[0]["work_item"] if d.get("top_work_items") else "-")
            mood_txt = f"{d['mood']}점" if d.get("mood") else "-"
            day_rows += (
                f"<tr><td>{esc(d['date_str'])}</td><td class='num'><strong>{esc(d['total_work_text'])}</strong></td>"
                f"<td class='num'>{d.get('core_ratio_pct', 0)}%</td><td class='num'>{esc(mood_txt)}</td>"
                f"<td>{esc(memo[:80])}</td></tr>"
            )
        if not day_rows:
            day_rows = "<tr><td colspan='5'>기록된 날짜가 없습니다.</td></tr>"

        body_html = f"""
        <div class="doc-head">
          <div>
            <div class="eyebrow">WorkPulse · Monthly Self-Reflection Report</div>
            <h1>{esc(title_str)}</h1>
          </div>
          <div class="meta"><div>{esc(who)}</div><div>출력 시각: {esc(now_str)}</div></div>
        </div>
        <div class="kpi-grid">
          <div class="kpi"><div class="kpi-lbl">이번 달 총 업무</div><div class="kpi-val">{esc(s.get('total_work_text', '0분'))}</div><div class="kpi-sub">깊은 집중 {esc(s.get('total_deep_text', '0분'))}</div></div>
          <div class="kpi"><div class="kpi-lbl">목표 달성일</div><div class="kpi-val">{s.get('goal_met_days', 0)}일</div><div class="kpi-sub">최장 연속 {s.get('best_streak', 0)}일</div></div>
          <div class="kpi"><div class="kpi-lbl">평균 컨디션</div><div class="kpi-val">{s['avg_mood'] if s.get('avg_mood') is not None else '-'} / 5</div><div class="kpi-sub">회고 작성 {s.get('reflection_days', 0)}일</div></div>
          <div class="kpi"><div class="kpi-lbl">집중 세션 완료</div><div class="kpi-val">{s.get('focus_completed_total', 0)}회</div><div class="kpi-sub">기록된 날 {s.get('active_days', 0)}일</div></div>
        </div>
        <div class="hero">
          <div class="hero-title">월간 컨디션 · 몰입 패턴 요약</div>
          <ul>{ins_lis}</ul>
        </div>
        <div class="sec">
          <h2 class="sec-title">주차별 업무 흐름</h2>
          <table><thead><tr><th>주차</th><th class="num">기록일</th><th class="num">총 업무</th><th class="num">깊은 집중</th><th class="num">핵심 비중</th><th class="num">평균 컨디션</th></tr></thead><tbody>{weeks_rows}</tbody></table>
        </div>
        <div class="sec">
          <h2 class="sec-title">일자별 기록 · 일기 요약</h2>
          <table><thead><tr><th style="width:100px;">날짜</th><th class="num" style="width:95px;">총 업무</th><th class="num" style="width:65px;">핵심</th><th class="num" style="width:60px;">컨디션</th><th>주요 작업 · 한 줄 일기</th></tr></thead><tbody>{day_rows}</tbody></table>
        </div>
        """
    else:
        ref = reflection or {}
        gc = data.get("goal_check") or {}
        rh = data.get("rhythm") or {}
        eng = data.get("engagement") or {}
        fsum = focus_summary or {}
        date_label = (
            data["start_date"]
            if data["start_date"] == data["end_date"]
            else f"{data['start_date']} ~ {data['end_date']}"
        )
        scope_ko = "주간(최근 7일) 업무 리포트" if scope == "weekly" else "일간 업무 리포트"
        title_str = f"{date_label} {scope_ko}"

        bullets_li = "".join(f"<li>{esc(b)}</li>" for b in (data.get("summary_bullets") or []))
        hourly_cols = ""
        for h in (data.get("hourly") or []):
            pct = max(4, min(100, int(round((h["active_sec"] / 3600.0) * 100)))) if h["active_sec"] > 0 else 4
            col = h["dominant_color"] if h["active_sec"] > 0 else "#E2E8F0"
            hourly_cols += f"<div class='h-col'><div class='h-bar' style='height:{pct}%;background:{esc(col)};'></div><div class='h-lbl'>{h['hour']:02d}</div></div>"

        cat_bars = "".join(
            f"<div class='bar-row'><div class='bar-top'><strong>{esc(c['category'])}{' [핵심]' if c.get('is_core') else ''}</strong>"
            f"<span>{esc(c['duration_text'])} ({c['percent']}%)</span></div>"
            f"<div class='bar-track'><div class='bar-fill' style='width:{max(3, int(round(c['percent'])))}%;background:{esc(c['color'])};'></div></div>"
            f"{('<div class=\"bar-sub\">' + esc(', '.join(i['title'] for i in c.get('top_items', [])[:3])) + '</div>') if c.get('top_items') else ''}</div>"
            for c in (data.get("categories") or [])
        ) or "<p class='bar-sub'>기록된 PC 업무가 없습니다.</p>"

        tags_html = ""
        if data.get("tags"):
            tag_pills = "".join(
                f"<span class='pill'>#{esc(t['tag'])} · {esc(t['duration_text'])} ({t['percent']}%)</span>"
                for t in data["tags"]
            )
            tags_html = f"<div class='sec'><h2 class='sec-title'>프로젝트 #태그별 투입 시간</h2><div>{tag_pills}</div></div>"

        drv_html = ""
        if data.get("interruption_drivers"):
            drv_rows = "".join(
                f"<tr><td><strong>{esc(d['label'])}</strong></td><td>{esc(d['category'])}</td>"
                f"<td class='num'>{d['count']}회</td><td class='num'>평균 {esc(d['avg_stay_text'])}</td></tr>"
                for d in data["interruption_drivers"]
            )
            drv_html = (
                "<div class='sec'><h2 class='sec-title'>핵심 업무 중 전환 요인 Top 3</h2>"
                "<table><thead><tr><th>앱 · 서비스</th><th>유형</th><th class='num'>전환 횟수</th><th class='num'>평균 체류</th></tr></thead>"
                f"<tbody>{drv_rows}</tbody></table></div>"
            )

        work_rows = "".join(
            f"<tr><td>{idx}</td><td><strong>{esc(w['work_item'])}</strong> <span style='color:#64748B;font-size:11px;'>· {esc(w['app_display'])}</span></td>"
            f"<td>{esc(w['category'])}</td><td class='num'><strong>{esc(w['duration_text'])}</strong></td></tr>"
            for idx, w in enumerate((data.get("top_work_items") or [])[:10], 1)
        ) or "<tr><td colspan='4'>주요 작업 기록이 없습니다.</td></tr>"

        ref_blocks = []
        if ref.get("mood"):
            ref_blocks.append(f"<div><strong>컨디션·만족도:</strong> {int(ref['mood'])} / 5</div>")
        if ref.get("today_tasks"):
            lis = "".join(
                f"<li>{'✓' if t.get('done') else '□'} {esc(t.get('text', ''))}</li>"
                for t in ref["today_tasks"]
            )
            ref_blocks.append(f"<div><strong>핵심 할 일 체크리스트</strong><ul class='task-ul'>{lis}</ul></div>")
        if ref.get("done_well"):
            ref_blocks.append(f"<div style='margin-top:6px;'><strong>오늘 잘한 점 · 한 줄 회고:</strong><br>{esc(ref['done_well']).replace(chr(10), '<br>')}</div>")
        if ref.get("tomorrow_first"):
            ref_blocks.append(f"<div style='margin-top:6px;'><strong>내일 가장 먼저 할 일:</strong> {esc(ref['tomorrow_first'])}</div>")
        if ref.get("offline_activities"):
            offs = ", ".join(f"[{o.get('kind','업무')}] {o.get('title','')}({int(o.get('minutes',0))}분)" for o in ref["offline_activities"])
            ref_blocks.append(f"<div style='margin-top:6px;'><strong>오프라인 업무:</strong> {esc(offs)}</div>")
        ref_html = (
            f"<div class='sec'><h2 class='sec-title'>셀프 회고 · 할 일 · 오프라인 업무</h2><div class='ref-box'>{''.join(ref_blocks)}</div></div>"
            if ref_blocks
            else ""
        )

        focus_note = f"집중 세션 {fsum.get('completed_count', 0)}/{fsum.get('total_count', 0)} 완주" if fsum.get("total_count") else f"전환 {rh.get('switches_per_hour', 0)}회/h"
        eng_val = f"{eng['active_input_ratio']}%" if eng.get("active_input_ratio") is not None else "-"

        body_html = f"""
        <div class="doc-head">
          <div>
            <div class="eyebrow">WorkPulse · Self-Reflection Work Report</div>
            <h1>{esc(title_str)}</h1>
          </div>
          <div class="meta"><div>{esc(who)}</div><div>출력 시각: {esc(now_str)}</div></div>
        </div>
        <div class="hero">
          <div class="hero-title">{esc(data.get('summary_headline', ''))}</div>
          <ul>{bullets_li}</ul>
        </div>
        <div class="kpi-grid">
          <div class="kpi"><div class="kpi-lbl">목표 달성률</div><div class="kpi-val">{gc.get('goal_progress_pct', 0)}%</div><div class="kpi-sub">총 {esc(gc.get('total_work_with_offline_text', '0분'))}</div></div>
          <div class="kpi"><div class="kpi-lbl">몰입 리듬</div><div class="kpi-val">{esc(rh.get('rhythm_grade', '-'))}</div><div class="kpi-sub">깊은 집중 {esc(rh.get('deep_work_text', '0분'))}</div></div>
          <div class="kpi"><div class="kpi-lbl">골든타임</div><div class="kpi-val" style="font-size:15px;">{esc(rh.get('golden_hour_text', '-'))}</div><div class="kpi-sub">{esc(focus_note)}</div></div>
          <div class="kpi"><div class="kpi-lbl">적극 편집 비중</div><div class="kpi-val">{esc(eng_val)}</div><div class="kpi-sub">핵심 업무 {gc.get('core_ratio_pct', 0)}%</div></div>
        </div>
        <div class="sec">
          <h2 class="sec-title">24시간 시간대별 집중 흐름</h2>
          <div class="hourly-strip">{hourly_cols}</div>
        </div>
        <div class="sec">
          <h2 class="sec-title">업무 유형별 시간 분배</h2>
          {cat_bars}
        </div>
        {tags_html}
        {drv_html}
        <div class="sec">
          <h2 class="sec-title">주요 작업 · 문서 Top 10</h2>
          <table><thead><tr><th style="width:28px;">#</th><th>작업 내용</th><th style="width:130px;">분류</th><th class="num" style="width:85px;">시간</th></tr></thead><tbody>{work_rows}</tbody></table>
        </div>
        {ref_html}
        """

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1.0">
  <title>{esc(title_str)} · 워크펄스(WorkPulse)</title>
  {common_css}
</head>
<body>
  <div class="toolbar">
    <span class="toolbar-hint">브라우저 인쇄 대화상자에서 <strong>PDF로 저장</strong>을 선택하면 깔끔한 보고서 파일로 보관할 수 있습니다.</span>
    <div class="toolbar-btns">
      <button type="button" class="btn btn-primary" onclick="window.print()">인쇄 / PDF 저장</button>
      <button type="button" class="btn" onclick="window.close()">닫기</button>
    </div>
  </div>
  <main class="sheet">
    {body_html}
    <footer class="foot">
      <span>워크펄스(WorkPulse) · 100% 로컬 개인 자기 점검 리포트</span>
      <span>외부 AI 전송 및 키 입력 원문 수집 없음</span>
    </footer>
  </main>
</body>
</html>
"""
