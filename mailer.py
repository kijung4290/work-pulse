"""
워크펄스(WorkPulse) · 자기 점검 업무 회고 메일 생성 및 SMTP 발송 모듈 (v1.1.0)
- 감시 보고서가 아닌 '나를 위한 하루 업무 돌아보기' 톤의 HTML/텍스트 메일 생성
- 내가 적은 오늘의 회고·내일 먼저 할 일·오프라인 업무·몰입 진단·7일 평균 비교를 함께 발송
"""

from __future__ import annotations

import html
import smtplib
import ssl
from datetime import datetime, timedelta
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from typing import Any, Dict, List, Optional, Tuple

from analyzer import analyze_sessions
from config import SETTINGS
from storage import STORE

SMTP_PRESETS: Dict[str, Dict[str, Any]] = {
    "gmail": {
        "name": "Gmail",
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 587,
        "security": "starttls",
        "guide": "Google 계정 → 보안 → 2단계 인증 활성화 후 '앱 비밀번호'(16자리)를 생성해 입력해 주세요.",
    },
    "naver": {
        "name": "네이버 메일",
        "smtp_host": "smtp.naver.com",
        "smtp_port": 587,
        "security": "starttls",
        "guide": "네이버 메일 → 환경설정 → POP3/IMAP 설정에서 'IMAP/SMTP 사용'을 켜고, 2단계 인증 사용 시 애플리케이션 비밀번호를 입력해 주세요.",
    },
    "daum": {
        "name": "다음 / 카카오 메일",
        "smtp_host": "smtp.daum.net",
        "smtp_port": 465,
        "security": "ssl",
        "guide": "다음 메일 → 환경설정 → IMAP/POP3 설정에서 사용함으로 변경 후 카카오 계정 앱 비밀번호를 입력해 주세요.",
    },
    "outlook": {
        "name": "Outlook / Microsoft 365",
        "smtp_host": "smtp.office365.com",
        "smtp_port": 587,
        "security": "starttls",
        "guide": "Microsoft 계정 이메일과 비밀번호(2단계 인증 시 앱 비밀번호)를 입력해 주세요.",
    },
    "custom": {
        "name": "직접 입력 (사내 SMTP)",
        "smtp_host": "",
        "smtp_port": 587,
        "security": "starttls",
        "guide": "사내 또는 기관 메일 서버의 SMTP 주소·포트·보안 방식(STARTTLS/SSL)을 직접 입력해 주세요.",
    },
}

MOOD_LABELS = {
    1: "지침 (1/5)",
    2: "조금 버거움 (2/5)",
    3: "무난함 (3/5)",
    4: "만족스러움 (4/5)",
    5: "최고의 몰입 (5/5)",
}


def resolve_report_range(scope: str = "daily", target_date: Optional[str] = None) -> Tuple[str, str]:
    base_dt = datetime.strptime(target_date, "%Y-%m-%d") if target_date else datetime.now()
    end_d = base_dt.strftime("%Y-%m-%d")
    if scope == "weekly":
        start_d = (base_dt - timedelta(days=6)).strftime("%Y-%m-%d")
        return start_d, end_d
    return end_d, end_d


def build_context_analysis(
    scope: str = "daily",
    target_date: Optional[str] = None,
    cfg: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any], List[Dict[str, Any]]]:
    """
    기간 내 세션 + 직전 7일 비교 기준선 + 오늘의 셀프 회고 + 목표 설정을 모두 결합해 분석한다.
    반환: (analysis, reflection, sessions)
    """
    settings = cfg or SETTINGS.get()
    start_d, end_d = resolve_report_range(scope, target_date)
    sessions = STORE.get_sessions(start_d, end_d, include_idle=True)

    # 일간(직전 7일 평균) & 주간(직전 7일 합산) 비교 기준선 로드
    baseline_sessions = None
    if start_d == end_d:
        dt = datetime.strptime(end_d, "%Y-%m-%d")
        b_start = (dt - timedelta(days=7)).strftime("%Y-%m-%d")
        b_end = (dt - timedelta(days=1)).strftime("%Y-%m-%d")
        baseline_sessions = STORE.get_sessions(b_start, b_end, include_idle=False)
        reflection = STORE.get_reflection(end_d)
    else:
        st_dt = datetime.strptime(start_d, "%Y-%m-%d")
        b_start = (st_dt - timedelta(days=7)).strftime("%Y-%m-%d")
        b_end = (st_dt - timedelta(days=1)).strftime("%Y-%m-%d")
        baseline_sessions = STORE.get_sessions(b_start, b_end, include_idle=False)
        refs = STORE.get_reflections_range(start_d, end_d)
        all_offline: List[Dict[str, Any]] = []
        all_tasks: List[Dict[str, Any]] = []
        for r in refs:
            all_offline.extend(r.get("offline_activities") or [])
            all_tasks.extend(r.get("today_tasks") or [])
        latest = refs[0] if refs else STORE.get_reflection(end_d)
        reflection = {
            **latest,
            "offline_activities": all_offline,
            "today_tasks": all_tasks[:15],
        }

    analysis = analyze_sessions(
        sessions,
        start_d,
        end_d,
        goals=settings.get("goals"),
        reflection=reflection,
        baseline_sessions=baseline_sessions,
        custom_categories=STORE.list_custom_categories(),
        project_tags=STORE.list_project_tags(),
    )
    return analysis, reflection, sessions


def build_report_email(
    analysis: Dict[str, Any],
    settings: Dict[str, Any],
    scope: str = "daily",
    reflection: Optional[Dict[str, Any]] = None,
) -> Tuple[str, str, str]:
    profile = settings.get("profile") or {}
    mail_cfg = settings.get("mail") or {}
    include_details = bool(mail_cfg.get("include_window_details", True))
    ref = reflection or {}

    user_name = str(profile.get("user_name") or "").strip()
    dept = str(profile.get("department") or "").strip()
    who = " · ".join(x for x in [dept, user_name] if x) or "나의 업무 기록"
    scope_ko = "주간" if scope == "weekly" else "오늘의"
    date_label = (
        analysis["start_date"]
        if analysis["start_date"] == analysis["end_date"]
        else f"{analysis['start_date']} ~ {analysis['end_date']}"
    )
    gc = analysis.get("goal_check") or {}
    rhythm = analysis.get("rhythm") or {}
    engagement = analysis.get("engagement") or {}
    comp = analysis.get("comparison")

    subject = (
        f"[워크펄스 {scope_ko} 업무 돌아보기] {date_label} · {who} "
        f"({analysis['total_active_text']}, 핵심 {gc.get('core_ratio_pct', 0)}%)"
    )

    # --- 텍스트 버전 ---
    lines = [
        f"워크펄스 {scope_ko} 업무 돌아보기",
        f"기록 주체: {who}",
        f"기간: {date_label}",
        "",
        "[오늘의 핵심 요약]",
        analysis["summary_headline"],
    ]
    for b in analysis["summary_bullets"]:
        lines.append(f"- {b}")

    if ref.get("done_well") or ref.get("tomorrow_first") or ref.get("offline_activities") or ref.get("today_tasks"):
        lines.append("")
        lines.append("[내가 남긴 셀프 회고]")
        if ref.get("mood"):
            lines.append(f"- 오늘 컨디션·만족도: {MOOD_LABELS.get(ref['mood'], str(ref['mood']))}")
        if ref.get("today_tasks"):
            done_cnt = sum(1 for t in ref["today_tasks"] if t.get("done"))
            lines.append(f"- 핵심 할 일 ({done_cnt}/{len(ref['today_tasks'])} 완료):")
            for tk in ref["today_tasks"]:
                sym = "[✓]" if tk.get("done") else "[ ]"
                lines.append(f"  {sym} {tk.get('text', '')}")
        if ref.get("done_well"):
            lines.append(f"- 잘한 점 / 돌아보기: {ref['done_well']}")
        if ref.get("tomorrow_first"):
            lines.append(f"- 내일 가장 먼저 할 일: {ref['tomorrow_first']}")
        for off in ref.get("offline_activities") or []:
            lines.append(f"- 오프라인 업무({off.get('kind', '업무')}): {off.get('title', '')} ({off.get('minutes', 0)}분)")

    if analysis.get("coaching_tips"):
        lines.append("")
        lines.append("[스스로 점검할 포인트]")
        for t in analysis["coaching_tips"]:
            lines.append(f"- {t}")

    lines.append("")
    lines.append("[업무 유형별 시간]")
    for c in analysis["categories"]:
        core_tag = " [핵심]" if c.get("is_core") else ""
        lines.append(f"- {c['category']}{core_tag}: {c['duration_text']} ({c['percent']}%)")

    if analysis.get("tags"):
        lines.append("")
        lines.append("[프로젝트 #태그별 시간]")
        for t in analysis["tags"]:
            lines.append(f"- #{t['tag']}: {t['duration_text']} ({t['percent']}%)")

    if analysis.get("interruption_drivers"):
        lines.append("")
        lines.append("[핵심 업무 중 주요 전환 요인 Top 3]")
        for d in analysis["interruption_drivers"]:
            lines.append(f"- {d['label']} ({d['category']}): {d['count']}회 · 평균 {d['avg_stay_text']} (총 {d['total_text']})")

    if include_details and analysis["top_work_items"]:
        lines.append("")
        lines.append("[시간을 가장 많이 쏟은 작업]")
        for w in analysis["top_work_items"][:10]:
            lines.append(f"- {w['work_item']} ({w['app_display']} · {w['duration_text']})")

    lines.append("")
    lines.append("본 메일은 내 PC의 워크펄스(WorkPulse)가 100% 로컬 분석으로 정리해 보냈습니다. 키보드 입력 원문은 수집하지 않습니다.")
    plain_text = "\n".join(lines)

    # --- HTML 버전 ---
    esc = html.escape
    bullets_html = "".join(
        f'<li style="margin:6px 0;color:#334155;font-size:14px;line-height:1.6;">{esc(b)}</li>'
        for b in analysis["summary_bullets"]
    )

    # 셀프 회고 블록
    ref_section = ""
    has_ref = bool(
        ref.get("mood")
        or ref.get("done_well")
        or ref.get("tomorrow_first")
        or ref.get("offline_activities")
        or ref.get("today_tasks")
    )
    if has_ref:
        ref_parts = []
        if ref.get("mood"):
            ref_parts.append(
                f'<div style="font-size:12px;color:#065F46;font-weight:700;margin-bottom:6px;">오늘의 컨디션 · 만족도: {esc(MOOD_LABELS.get(ref["mood"], ""))}</div>'
            )
        if ref.get("today_tasks"):
            done_cnt = sum(1 for t in ref["today_tasks"] if t.get("done"))
            task_lis = "".join(
                f'<li style="margin:3px 0;color:{"#047857" if t.get("done") else "#334155"};text-decoration:{"line-through" if t.get("done") else "none"};">{"✓ " if t.get("done") else "□ "}{esc(t.get("text",""))}</li>'
                for t in ref["today_tasks"]
            )
            ref_parts.append(
                f'<div style="margin:6px 0 8px;"><strong style="color:#0F172A;font-size:12.5px;">핵심 할 일 ({done_cnt}/{len(ref["today_tasks"])} 완료)</strong><ul style="margin:4px 0 0 16px;padding:0;list-style:none;font-size:13px;line-height:1.5;">{task_lis}</ul></div>'
            )
        if ref.get("done_well"):
            ref_parts.append(
                f'<div style="margin:6px 0;"><strong style="color:#0F172A;font-size:13px;">오늘 잘한 점 · 돌아보기</strong><div style="color:#334155;font-size:13.5px;margin-top:3px;line-height:1.6;">{esc(ref["done_well"]).replace(chr(10), "<br>")}</div></div>'
            )
        if ref.get("tomorrow_first"):
            ref_parts.append(
                f'<div style="margin:10px 0 4px;padding:10px 12px;background:#FFFFFF;border:1px solid #A7F3D0;border-radius:8px;"><strong style="color:#047857;font-size:12.5px;">내일 가장 먼저 할 일 (Next Action)</strong><div style="color:#0F172A;font-size:13.5px;font-weight:600;margin-top:3px;">{esc(ref["tomorrow_first"]).replace(chr(10), "<br>")}</div></div>'
            )
        if ref.get("offline_activities"):
            off_chips = "".join(
                f'<span style="display:inline-block;margin:3px 6px 3px 0;padding:4px 9px;background:#FFFFFF;border:1px solid #D1FAE5;border-radius:999px;font-size:12px;color:#065F46;">{esc(o.get("kind","업무"))} · {esc(o.get("title",""))} ({int(o.get("minutes",0))}분)</span>'
                for o in ref["offline_activities"]
            )
            ref_parts.append(
                f'<div style="margin-top:8px;"><strong style="color:#0F172A;font-size:12.5px;display:block;margin-bottom:4px;">PC 밖 오프라인 업무 ({gc.get("offline_total_text","0분")})</strong>{off_chips}</div>'
            )
        ref_section = f"""
        <div style="margin-top:18px;background:#ECFDF5;border:1px solid #A7F3D0;border-radius:12px;padding:16px 18px;">
          <div style="font-size:13px;font-weight:800;color:#065F46;letter-spacing:0.02em;margin-bottom:6px;">내가 남긴 오늘의 셀프 회고</div>
          {"".join(ref_parts)}
        </div>
        """

    # 자기 점검 코칭 포인트
    tips_html = ""
    if analysis.get("coaching_tips"):
        tip_items = "".join(
            f'<li style="margin:5px 0;color:#1E3A8A;font-size:13.5px;line-height:1.55;">{esc(t)}</li>'
            for t in analysis["coaching_tips"]
        )
        comp_line = (
            f'<div style="margin-top:8px;padding-top:8px;border-top:1px dashed #BFDBFE;font-size:12.5px;color:#1D4ED8;font-weight:600;">{esc(comp["summary_line"])}</div>'
            if comp
            else ""
        )
        tips_html = f"""
        <div style="margin-top:18px;background:#EFF6FF;border:1px solid #BFDBFE;border-radius:12px;padding:14px 18px;">
          <div style="font-size:13px;font-weight:800;color:#1D4ED8;margin-bottom:4px;">스스로 점검하는 업무 리듬 포인트</div>
          <ul style="margin:6px 0 0 18px;padding:0;">{tip_items}</ul>
          {comp_line}
        </div>
        """

    cat_rows = ""
    for c in analysis["categories"]:
        w_pct = max(4, min(100, int(round(c["percent"]))))
        core_badge = (
            '<span style="display:inline-block;margin-left:6px;padding:1px 6px;border-radius:999px;background:#EFF6FF;color:#1D4ED8;font-size:10px;font-weight:700;">핵심</span>'
            if c.get("is_core")
            else ""
        )
        sub_txt = ", ".join(esc(it["title"]) for it in c["top_items"][:2]) if include_details else ""
        sub_line = f'<div style="font-size:12px;color:#64748B;margin-top:3px;">주요: {sub_txt}</div>' if sub_txt else ""
        cat_rows += f"""
        <tr>
          <td style="padding:10px 0;border-bottom:1px solid #EEF2F6;">
            <table width="100%" cellpadding="0" cellspacing="0" border="0">
              <tr>
                <td style="font-size:14px;font-weight:600;color:#0F172A;">
                  <span style="display:inline-block;width:10px;height:10px;border-radius:3px;background:{esc(c['color'])};margin-right:8px;"></span>
                  {esc(c['category'])}{core_badge}
                </td>
                <td align="right" style="font-size:13px;font-weight:600;color:#1E293B;white-space:nowrap;">
                  {esc(c['duration_text'])} <span style="color:#64748B;font-weight:400;">({c['percent']}%)</span>
                </td>
              </tr>
            </table>
            <div style="margin-top:6px;background:#EEF2F6;border-radius:999px;height:7px;overflow:hidden;">
              <div style="width:{w_pct}%;background:{esc(c['color'])};height:7px;border-radius:999px;"></div>
            </div>
            {sub_line}
          </td>
        </tr>
        """
    if not cat_rows:
        cat_rows = '<tr><td style="padding:12px 0;color:#64748B;font-size:13px;">기록된 PC 활동이 없습니다.</td></tr>'

    work_section = ""
    if include_details and analysis["top_work_items"]:
        work_rows = ""
        for idx, w in enumerate(analysis["top_work_items"][:10], 1):
            work_rows += f"""
            <tr>
              <td style="padding:8px 8px;border-bottom:1px solid #F1F5F9;font-size:12px;color:#94A3B8;width:24px;">{idx}</td>
              <td style="padding:8px 8px;border-bottom:1px solid #F1F5F9;font-size:13px;color:#0F172A;">
                <div style="font-weight:600;">{esc(w['work_item'])}</div>
                <div style="font-size:11px;color:#64748B;margin-top:2px;">{esc(w['app_display'])} · {esc(w['category'])}</div>
              </td>
              <td align="right" style="padding:8px 8px;border-bottom:1px solid #F1F5F9;font-size:13px;font-weight:600;color:#1D4ED8;white-space:nowrap;">{esc(w['duration_text'])}</td>
            </tr>
            """
        work_section = f"""
        <div style="margin-top:24px;">
          <div style="font-size:15px;font-weight:700;color:#0F172A;margin-bottom:10px;">시간을 가장 많이 쏟은 작업 Top 10</div>
          <table width="100%" cellpadding="0" cellspacing="0" border="0" style="border-collapse:collapse;background:#FFFFFF;border:1px solid #E2E8F0;border-radius:10px;">
            {work_rows}
          </table>
        </div>
        """

    active_hours = [h["hour"] for h in analysis["hourly"] if h["active_sec"] > 0]
    h_start = min([8] + active_hours) if active_hours else 9
    h_end = max([19] + active_hours) if active_hours else 18
    hour_cells = ""
    for h in analysis["hourly"][h_start : h_end + 1]:
        bar_h = max(4, min(48, int(round((h["active_sec"] / 3600.0) * 48)))) if h["active_sec"] > 0 else 3
        bar_col = h["dominant_color"] if h["active_sec"] > 0 else "#E2E8F0"
        mins = int(round(h["active_sec"] / 60))
        min_lbl = f"{mins}m" if mins > 0 else ""
        hour_cells += f"""
        <td valign="bottom" align="center" style="padding:0 2px;">
          <div style="font-size:10px;color:#64748B;margin-bottom:3px;">{min_lbl}</div>
          <div style="width:16px;height:{bar_h}px;background:{esc(bar_col)};border-radius:4px 4px 2px 2px;margin:0 auto;"></div>
          <div style="font-size:10px;color:#475569;margin-top:4px;">{h['hour']:02d}</div>
        </td>
        """

    eng_text = f"{engagement['active_input_ratio']}%" if engagement.get("active_input_ratio") is not None else "-"

    html_body = f"""<!DOCTYPE html>
<html lang="ko">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1.0"></head>
<body style="margin:0;padding:0;background:#F1F5F9;font-family:'Pretendard','Malgun Gothic','Apple SD Gothic Neo',sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#F1F5F9;padding:24px 12px;">
    <tr>
      <td align="center">
        <table width="640" cellpadding="0" cellspacing="0" border="0" style="max-width:640px;width:100%;background:#FFFFFF;border-radius:16px;overflow:hidden;border:1px solid #E2E8F0;">
          <tr>
            <td style="background:#0F172A;padding:26px 28px;color:#FFFFFF;">
              <div style="font-size:12px;letter-spacing:0.08em;text-transform:uppercase;color:#34D399;font-weight:700;">WORKPULSE · {esc(scope_ko)} 업무 돌아보기</div>
              <div style="font-size:22px;font-weight:700;margin-top:6px;line-height:1.3;">{esc(date_label)} 나의 하루 업무 정리</div>
              <div style="font-size:13px;color:#CBD5E1;margin-top:6px;">{esc(who)}</div>
            </td>
          </tr>
          <tr>
            <td style="padding:24px 28px;">
              <div style="background:#F8FAFC;border:1px solid #E2E8F0;border-left:4px solid #1D4ED8;border-radius:10px;padding:16px 18px;">
                <div style="font-size:15px;font-weight:700;color:#0F172A;line-height:1.5;">{esc(analysis['summary_headline'])}</div>
                <ul style="margin:10px 0 0 18px;padding:0;">{bullets_html}</ul>
              </div>

              {ref_section}

              <!-- Self-Check 4 KPIs -->
              <table width="100%" cellpadding="0" cellspacing="0" border="0" style="margin-top:18px;">
                <tr>
                  <td width="24%" style="padding:11px 8px;background:#EFF6FF;border-radius:10px;text-align:center;">
                    <div style="font-size:11px;color:#1E40AF;font-weight:600;">목표 달성률</div>
                    <div style="font-size:17px;font-weight:800;color:#1D4ED8;margin-top:4px;">{gc.get('goal_progress_pct', 0)}%</div>
                    <div style="font-size:10px;color:#475569;margin-top:2px;">총 {esc(gc.get('total_work_with_offline_text','-'))}</div>
                  </td>
                  <td width="1.3%"></td>
                  <td width="24%" style="padding:11px 8px;background:#ECFDF5;border-radius:10px;text-align:center;">
                    <div style="font-size:11px;color:#065F46;font-weight:600;">몰입 리듬</div>
                    <div style="font-size:16px;font-weight:800;color:#059669;margin-top:4px;">{esc(rhythm.get('rhythm_grade','-'))}</div>
                    <div style="font-size:10px;color:#475569;margin-top:2px;">깊은집중 {esc(rhythm.get('deep_work_text','0분'))}</div>
                  </td>
                  <td width="1.3%"></td>
                  <td width="24%" style="padding:11px 8px;background:#F8FAFC;border-radius:10px;text-align:center;border:1px solid #E2E8F0;">
                    <div style="font-size:11px;color:#475569;font-weight:600;">골든타임</div>
                    <div style="font-size:14px;font-weight:800;color:#0F172A;margin-top:5px;">{esc(rhythm.get('golden_hour_text','-'))}</div>
                    <div style="font-size:10px;color:#64748B;margin-top:2px;">전환 {rhythm.get('switches_per_hour',0)}회/h</div>
                  </td>
                  <td width="1.3%"></td>
                  <td width="24%" style="padding:11px 8px;background:#F8FAFC;border-radius:10px;text-align:center;border:1px solid #E2E8F0;">
                    <div style="font-size:11px;color:#475569;font-weight:600;">적극 편집 비중</div>
                    <div style="font-size:17px;font-weight:800;color:#0F172A;margin-top:4px;">{esc(eng_text)}</div>
                    <div style="font-size:10px;color:#64748B;margin-top:2px;">핵심업무 {gc.get('core_ratio_pct',0)}%</div>
                  </td>
                </tr>
              </table>

              {tips_html}

              {"".join([
                  '<div style="margin-top:14px;background:#FFFBEB;border:1px solid #FDE68A;border-radius:10px;padding:12px 16px;">',
                  '<div style="font-size:12.5px;font-weight:800;color:#92400E;margin-bottom:6px;">핵심 업무 중 주요 전환 요인 Top 3</div>',
                  "".join(
                      f'<div style="font-size:12.5px;color:#451A03;margin:3px 0;">• <strong>{esc(d["label"])}</strong> <span style="color:#92400E;">({esc(d["category"])})</span> — {d["count"]}회 · 평균 {esc(d["avg_stay_text"])}</div>'
                      for d in (analysis.get("interruption_drivers") or [])
                  ),
                  '</div>'
              ]) if analysis.get("interruption_drivers") else ""}

              <div style="margin-top:22px;">
                <div style="font-size:15px;font-weight:700;color:#0F172A;margin-bottom:10px;">시간대별 나의 집중 흐름</div>
                <div style="background:#F8FAFC;border:1px solid #E2E8F0;border-radius:10px;padding:14px 10px;overflow-x:auto;">
                  <table width="100%" cellpadding="0" cellspacing="0" border="0">
                    <tr>{hour_cells}</tr>
                  </table>
                </div>
              </div>

              <div style="margin-top:22px;">
                <div style="font-size:15px;font-weight:700;color:#0F172A;margin-bottom:6px;">업무 유형별 에너지 분배</div>
                <table width="100%" cellpadding="0" cellspacing="0" border="0">{cat_rows}</table>
              </div>

              {"".join([
                  '<div style="margin-top:18px;">',
                  '<div style="font-size:14px;font-weight:700;color:#0F172A;margin-bottom:8px;">프로젝트 #태그별 투입 시간</div>',
                  '<div>',
                  "".join(
                      f'<span style="display:inline-block;margin:3px 6px 3px 0;padding:5px 10px;background:#EEF2FF;border:1px solid #C7D2FE;border-radius:999px;font-size:12px;font-weight:700;color:#3730A3;">#{esc(t["tag"])} · {esc(t["duration_text"])} ({t["percent"]}%)</span>'
                      for t in (analysis.get("tags") or [])
                  ),
                  '</div></div>'
              ]) if analysis.get("tags") else ""}

              {work_section}
            </td>
          </tr>
          <tr>
            <td style="padding:16px 28px;background:#F8FAFC;border-top:1px solid #E2E8F0;font-size:11px;color:#64748B;line-height:1.6;">
              이 메일은 스스로 업무를 돌아보기 위해 내 PC의 <strong>워크펄스(WorkPulse)</strong>가 로컬에서 정리해 보냈습니다.<br>
              외부 AI 전송이나 키보드 타이핑 원문 수집 없이 안전하게 동작합니다.
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""

    return subject, plain_text, html_body


def _parse_recipients(raw: str) -> List[str]:
    return [addr.strip() for addr in (raw or "").replace(";", ",").split(",") if addr.strip()]


def send_smtp_email(
    *,
    smtp_host: str,
    smtp_port: int,
    security: str,
    username: str,
    password: str,
    from_name: str,
    from_email: str,
    recipients: List[str],
    subject: str,
    plain_text: str,
    html_body: str,
) -> None:
    if not smtp_host:
        raise ValueError("SMTP 서버 주소가 입력되지 않았습니다.")
    if not recipients:
        raise ValueError("회고 메일을 받을 내 이메일 주소를 입력해 주세요.")
    sender_email = (from_email or username).strip()
    if not sender_email:
        raise ValueError("보내는 사람 이메일(또는 SMTP 계정)을 입력해 주세요.")

    msg = MIMEMultipart("alternative")
    msg["Subject"] = str(Header(subject, "utf-8"))
    msg["From"] = formataddr((str(Header(from_name or "워크펄스 하루 회고", "utf-8")), sender_email))
    msg["To"] = ", ".join(recipients)
    msg.attach(MIMEText(plain_text, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    context = ssl.create_default_context()
    sec = (security or "starttls").lower()

    try:
        if sec == "ssl":
            with smtplib.SMTP_SSL(smtp_host, int(smtp_port), timeout=20, context=context) as server:
                if username:
                    server.login(username, password)
                server.sendmail(sender_email, recipients, msg.as_string())
        else:
            with smtplib.SMTP(smtp_host, int(smtp_port), timeout=20) as server:
                server.ehlo()
                if sec == "starttls":
                    server.starttls(context=context)
                    server.ehlo()
                if username:
                    server.login(username, password)
                server.sendmail(sender_email, recipients, msg.as_string())
    except smtplib.SMTPAuthenticationError as exc:
        raise RuntimeError(
            "메일 로그인(인증)에 실패했습니다. Gmail은 '2단계 인증 앱 비밀번호(16자리)', 네이버는 'IMAP/SMTP 사용 설정'과 애플리케이션 비밀번호를 확인해 주세요."
        ) from exc
    except (smtplib.SMTPException, OSError) as exc:
        raise RuntimeError(f"메일 서버 연결·발송 실패: {exc}") from exc


def send_work_report(
    *,
    scope: str = "daily",
    target_date: Optional[str] = None,
    slot_key: str = "",
    skip_if_empty: bool = False,
) -> Dict[str, Any]:
    cfg = SETTINGS.get()
    mail_cfg = cfg.get("mail") or {}
    recipients = _parse_recipients(mail_cfg.get("to_emails", ""))
    analysis, reflection, _ = build_context_analysis(scope=scope, target_date=target_date, cfg=cfg)
    date_range = (
        analysis["start_date"]
        if analysis["start_date"] == analysis["end_date"]
        else f"{analysis['start_date']} ~ {analysis['end_date']}"
    )
    subject, plain_text, html_body = build_report_email(analysis, cfg, scope=scope, reflection=reflection)

    has_any_work = (
        analysis["total_active_sec"] > 0
        or (analysis.get("goal_check", {}).get("offline_total_min", 0) > 0)
        or bool(reflection.get("done_well"))
    )
    if skip_if_empty and not has_any_work:
        STORE.add_mail_log(
            slot_key=slot_key,
            scope=scope,
            date_range=date_range,
            recipients=", ".join(recipients),
            subject=subject,
            status="skipped",
            error_message="기록된 활동과 회고가 없어 예약 발송을 건너뛰었습니다.",
        )
        return {"ok": True, "status": "skipped", "message": "기록된 활동이 없어 건너뛰었습니다."}

    password = SETTINGS.get_smtp_password()
    try:
        send_smtp_email(
            smtp_host=str(mail_cfg.get("smtp_host") or "").strip(),
            smtp_port=int(mail_cfg.get("smtp_port") or 587),
            security=str(mail_cfg.get("security") or "starttls"),
            username=str(mail_cfg.get("username") or "").strip(),
            password=password,
            from_name=str(mail_cfg.get("from_name") or "워크펄스 하루 회고").strip(),
            from_email=str(mail_cfg.get("from_email") or "").strip(),
            recipients=recipients,
            subject=subject,
            plain_text=plain_text,
            html_body=html_body,
        )
        STORE.add_mail_log(
            slot_key=slot_key,
            scope=scope,
            date_range=date_range,
            recipients=", ".join(recipients),
            subject=subject,
            status="sent",
        )
        return {
            "ok": True,
            "status": "sent",
            "subject": subject,
            "recipients": recipients,
            "date_range": date_range,
        }
    except Exception as exc:
        STORE.add_mail_log(
            slot_key=slot_key,
            scope=scope,
            date_range=date_range,
            recipients=", ".join(recipients),
            subject=subject,
            status="failed",
            error_message=str(exc),
        )
        raise


def send_test_email() -> Dict[str, Any]:
    cfg = SETTINGS.get()
    mail_cfg = cfg.get("mail") or {}
    recipients = _parse_recipients(mail_cfg.get("to_emails", ""))
    password = SETTINGS.get_smtp_password()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    subject = "[워크펄스] 내 메일 회고 발송 연동 테스트 성공"
    plain_text = f"워크펄스 SMTP 메일 설정이 정상적으로 연동되었습니다.\n발송 시각: {now_str}"
    html_body = f"""<!DOCTYPE html>
<html lang="ko"><body style="font-family:'Pretendard','Malgun Gothic',sans-serif;background:#F1F5F9;padding:24px;">
  <div style="max-width:520px;margin:0 auto;background:#FFFFFF;border-radius:14px;padding:24px;border:1px solid #E2E8F0;">
    <div style="font-size:12px;color:#059669;font-weight:700;letter-spacing:0.06em;">WORKPULSE SELF-CHECK MAIL TEST</div>
    <h2 style="margin:8px 0 12px;color:#0F172A;font-size:20px;">하루 업무 돌아보기 메일 준비 완료</h2>
    <p style="color:#334155;font-size:14px;line-height:1.6;">
      설정하신 SMTP 서버를 통해 이 테스트 메일이 정상적으로 도착했습니다.<br>
      예약된 요일과 시각이 되면 나의 업무 리듬 분석과 셀프 회고가 이 메일함으로 차분히 도착합니다.
    </p>
    <div style="margin-top:16px;padding:12px 14px;background:#F8FAFC;border-radius:8px;font-size:12px;color:#64748B;">
      발송 시각: {now_str}
    </div>
  </div>
</body></html>"""

    send_smtp_email(
        smtp_host=str(mail_cfg.get("smtp_host") or "").strip(),
        smtp_port=int(mail_cfg.get("smtp_port") or 587),
        security=str(mail_cfg.get("security") or "starttls"),
        username=str(mail_cfg.get("username") or "").strip(),
        password=password,
        from_name=str(mail_cfg.get("from_name") or "워크펄스 하루 회고").strip(),
        from_email=str(mail_cfg.get("from_email") or "").strip(),
        recipients=recipients,
        subject=subject,
        plain_text=plain_text,
        html_body=html_body,
    )
    STORE.add_mail_log(
        slot_key="",
        scope="test",
        date_range=now_str[:10],
        recipients=", ".join(recipients),
        subject=subject,
        status="sent",
    )
    return {"ok": True, "recipients": recipients, "sent_at": now_str}
