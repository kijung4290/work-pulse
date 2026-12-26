"""
워크펄스(WorkPulse) · 선택형 100% 로컬 AI (Ollama) 심층 회고 요약 모듈
- 기본값은 완전히 비활성화(opt-in)되어 있으며, 활성화 시에도 로컬(localhost / 내부망) Ollama 서버로만 통신
- 전송 전 개인정보 마스킹(mask_pii_text)을 한 번 더 적용해 안전하게 처리
"""

from __future__ import annotations

import ipaddress
import json
from datetime import datetime
from typing import Any, Dict, List
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from privacy import mask_pii_text


def _validate_local_endpoint(endpoint: str) -> str:
    url = (endpoint or "http://127.0.0.1:11434").strip().rstrip("/")
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Ollama 서버 주소 형식이 올바르지 않습니다 (예: http://127.0.0.1:11434).")

    host = parsed.hostname.lower()
    if host not in ("localhost", "127.0.0.1", "::1"):
        try:
            ip = ipaddress.ip_address(host)
            if not (ip.is_loopback or ip.is_private):
                raise ValueError("보안을 위해 로컬 PC 또는 사내 내부망(Private IP) Ollama 주소만 허용됩니다.")
        except ValueError as exc:
            if "보안을 위해" in str(exc):
                raise
            raise ValueError("보안을 위해 로컬(127.0.0.1 / localhost) Ollama 서버만 연결할 수 있습니다.") from exc
    return url


def list_ollama_models(endpoint: str = "http://127.0.0.1:11434") -> List[str]:
    base = _validate_local_endpoint(endpoint)
    req = Request(f"{base}/api/tags", headers={"Accept": "application/json"})
    try:
        with urlopen(req, timeout=4) as resp:
            payload = json.loads(resp.read(1024 * 1024).decode("utf-8"))
        models = []
        for m in payload.get("models") or []:
            name = str(m.get("name") or "").strip()
            if name:
                models.append(name)
        return models
    except (URLError, HTTPError, TimeoutError, OSError) as exc:
        raise RuntimeError(
            f"로컬 Ollama({base})에 연결할 수 없습니다. Ollama가 실행 중인지 확인해 주세요. ({exc})"
        ) from exc


def build_ai_prompt(analysis: Dict[str, Any], reflection: Dict[str, Any], scope: str = "daily") -> str:
    scope_ko = "최근 7일 주간" if scope == "weekly" else "오늘 하루"
    gc = analysis.get("goal_check") or {}
    rh = analysis.get("rhythm") or {}
    cats = ", ".join(
        f"{c['category']} {c['duration_text']}({c['percent']}%)"
        for c in (analysis.get("categories") or [])[:5]
    )
    tags = ", ".join(
        f"#{t['tag']} {t['duration_text']}"
        for t in (analysis.get("tags") or [])[:5]
    )
    works = "\n".join(
        f"- {mask_pii_text(w['work_item'])} ({w['category']}, {w['duration_text']})"
        for w in (analysis.get("top_work_items") or [])[:6]
    )
    ref_done = mask_pii_text(str(reflection.get("done_well") or ""))
    ref_next = mask_pii_text(str(reflection.get("tomorrow_first") or ""))
    offline = ", ".join(
        f"{o.get('kind', '')} {mask_pii_text(o.get('title', ''))}({o.get('minutes', 0)}분)"
        for o in (reflection.get("offline_activities") or [])
    )
    tasks = reflection.get("today_tasks") or []
    tasks_summary = ""
    if tasks:
        done_n = sum(1 for t in tasks if t.get("done"))
        sample = ", ".join(
            f"{'✓' if t.get('done') else '□'}{mask_pii_text(str(t.get('text') or ''))}"
            for t in tasks[:5]
        )
        tasks_summary = f"{done_n}/{len(tasks)} 완료 ({sample})"
    drivers = ", ".join(
        f"{d['label']}({d['count']}회, 평균 {d['avg_stay_text']})"
        for d in (analysis.get("interruption_drivers") or [])[:3]
    )
    webs = ", ".join(
        f"{w['service']}({w['duration_text']})"
        for w in (analysis.get("web_services") or [])[:3]
    )

    return f"""당신은 직장인의 하루를 따뜻하고 차분하게 돌아보도록 돕는 개인 업무 코치입니다.
감시하거나 평가하는 말투는 절대 쓰지 말고, 다정하고 실용적인 한국어로 3단락(① 흐름 요약, ② 잘 지켜낸 점, ③ 내일 가볍게 시도해볼 1가지)으로 정리해 주세요. 전체 분량은 350자 내외로 간결하게 작성하세요.

[분석 기간] {scope_ko} ({analysis.get('start_date')} ~ {analysis.get('end_date')})
[총 PC 작업] {analysis.get('total_active_text')} / 오프라인 업무 {gc.get('offline_total_text', '0분')} (목표 달성률 {gc.get('goal_progress_pct', 0)}%)
[몰입 리듬] {rh.get('rhythm_grade')} / 깊은 집중(20분+) {rh.get('deep_work_text')} / 시간당 전환 {rh.get('switches_per_hour')}회 / 골든타임 {rh.get('golden_hour_text')}
[업무 유형] {cats or '없음'}
[주요 웹 서비스] {webs or '없음'}
[핵심 업무 전환 요인] {drivers or '특이사항 없음'}
[프로젝트 태그] {tags or '없음'}
[주요 작업]
{works or '- 기록 없음'}
[핵심 할 일] {tasks_summary or '미등록'}
[오프라인 업무] {offline or '없음'}
[사용자 셀프 회고] 잘한 점: {ref_done or '미입력'} / 내일 먼저 할 일: {ref_next or '미입력'}
"""


def generate_local_ai_review(
    analysis: Dict[str, Any],
    reflection: Dict[str, Any],
    cfg: Dict[str, Any],
    scope: str = "daily",
) -> Dict[str, Any]:
    ai_cfg = cfg.get("ai") or {}
    if not ai_cfg.get("enabled"):
        raise ValueError("로컬 AI 회고 기능이 꺼져 있습니다. 설정에서 Ollama 연동을 먼저 켜 주세요.")

    base = _validate_local_endpoint(str(ai_cfg.get("endpoint") or "http://127.0.0.1:11434"))
    model = str(ai_cfg.get("model") or "").strip()
    if not model:
        models = list_ollama_models(base)
        if not models:
            raise ValueError("Ollama에 설치된 모델이 없습니다. (예: ollama pull llama3.2 또는 qwen2.5)")
        model = models[0]

    prompt = build_ai_prompt(analysis, reflection, scope=scope)
    body = json.dumps({
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.5, "num_predict": 420},
    }).encode("utf-8")

    req = Request(
        f"{base}/api/generate",
        data=body,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read(2 * 1024 * 1024).decode("utf-8"))
        text = str(data.get("response") or "").strip()
        if not text:
            raise RuntimeError("로컬 AI가 빈 응답을 반환했습니다.")
        return {
            "ok": True,
            "model": model,
            "review": text,
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
    except (URLError, HTTPError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"로컬 Ollama 호출 실패: {exc}") from exc
