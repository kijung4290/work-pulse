"""
워크펄스(WorkPulse) · 업무 보고서 HTML/텍스트 생성 및 SMTP 메일 발송 모듈
- Gmail / 네이버 / 다음·카카오 / Outlook / 직접 입력 SMTP 프리셋 지원
- Gmail·네이버·Outlook·모바일 메일 클라이언트 호환 인라인 스타일 HTML 보고서 생성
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


def resolve_report_range(scope: str = "daily", target_date: Optional[str] = None) -> Tuple[str, str]:
    base_dt = datetime.strptime(target_date, "%Y-%m-%d") if target_date else datetime.now()
    end_d = base_dt.strftime("%Y-%m-%d")
    if scope == "weekly":
        start_d = (base_dt - timedelta(days=6)).strftime("%Y-%m-%d")
        return start_d, end_d
    return end_d, end_d


def build_report_email(
    analysis: Dict[str, Any],
    settings: Dict[str, Any],
    scope: str = "daily",
) -> Tuple[str, str, str]:
    """
    반환: (subject, plain_text, html_body)
    """
    profile = settings.get("profile") or {}
    mail_cfg = settings.get("mail") or {}
    include_details = bool(mail_cfg.get("include_window_details", True))

    user_name = str(profile.get("user_name") or "").strip()
    dept = str(profile.get("department") or "").strip()
    pc_label = str(profile.get("pc_label") or "업무 PC").strip()

    who = " · ".join(x for x in [dept, user_name] if x) or pc_label
    scope_ko = "주간" if scope == "weekly" else "일간"
    date_label = (
        analysis["start_date"]
        if analysis["start_date"] == analysis["end_date"]
        else f"{analysis['start_date']} ~ {analysis['end_date']}"
    )
    subject = f"[워크펄스 {scope_ko} 업무보고] {date_label} · {who} ({analysis['total_active_text']})"

    # --- 텍스트 버전 ---
    lines = [
        f"워크펄스 {scope_ko} 업무 활동 보고서",
        f"대상: {who} ({pc_label})",
        f"기간: {date_label}",
        "",
        "[핵심 요약]",
        analysis["summary_headline"],
    ]
    for b in analysis["summary_bullets"]:
        lines.append(f"- {b}")

    lines.append("")
    lines.append("[업무 유형별 시간]")
    if analysis["categories"]:
        for c in analysis["categories"]:
            lines.append(f"- {c['category']}: {c['duration_text']} ({c['percent']}%)")
    else:
        lines.append("- 기록 없음")

    lines.append("")
    lines.append("[주요 사용 프로그램]")
    for p in analysis["programs"][:8]:
        lines.append(f"- {p['app_display']} [{p['category']}]: {p['duration_text']} ({p['percent']}%)")

    if include_details and analysis["top_work_items"]:
        lines.append("")
        lines.append("[주요 작업 문서 · 화면]")
        for w in analysis["top_work_items"][:10]:
            lines.append(f"- {w['work_item']} ({w['app_display']} · {w['duration_text']})")

    lines.append("")
    lines.append("본 보고서는 워크펄스(WorkPulse) 로컬 분석 엔진으로 생성되었습니다. 외부 AI 서버로 데이터를 전송하지 않습니다.")
    plain_text = "\n".join(lines)

    # --- HTML 버전 ---
    esc = html.escape
    bullets_html = "".join(
        f'<li style="margin:6px 0;color:#334155;font-size:14px;line-height:1.6;">{esc(b)}</li>'
        for b in analysis["summary_bullets"]
    )

    cat_rows = ""
    for c in analysis["categories"]:
        w_pct = max(4, min(100, int(round(c["percent"]))))
        sub_txt = ", ".join(esc(it["title"]) for it in c["top_items"][:2]) if include_details else ""
        sub_line = (
            f'<div style="font-size:12px;color:#64748B;margin-top:3px;">주요: {sub_txt}</div>'
            if sub_txt
            else ""
        )
        cat_rows += f"""
        <tr>
          <td style="padding:10px 0;border-bottom:1px solid #EEF2F6;">
            <table width="100%" cellpadding="0" cellspacing="0" border="0">
              <tr>
                <td style="font-size:14px;font-weight:600;color:#0F172A;">
                  <span style="display:inline-block;width:10px;height:10px;border-radius:3px;background:{esc(c['color'])};margin-right:8px;"></span>
                  {esc(c['category'])}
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
        cat_rows = '<tr><td style="padding:12px 0;color:#64748B;font-size:13px;">기록된 활동이 없습니다.</td></tr>'

    app_rows = ""
    for p in analysis["programs"][:8]:
        app_rows += f"""
        <tr>
          <td style="padding:8px 10px;border-bottom:1px solid #F1F5F9;font-size:13px;font-weight:600;color:#0F172A;">{esc(p['app_display'])}</td>
          <td style="padding:8px 10px;border-bottom:1px solid #F1F5F9;font-size:12px;color:#475569;">{esc(p['category'])}</td>
          <td align="right" style="padding:8px 10px;border-bottom:1px solid #F1F5F9;font-size:13px;font-weight:600;color:#0F172A;white-space:nowrap;">{esc(p['duration_text'])}</td>
          <td align="right" style="padding:8px 10px;border-bottom:1px solid #F1F5F9;font-size:12px;color:#64748B;white-space:nowrap;">{p['percent']}%</td>
        </tr>
        """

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
          <div style="font-size:15px;font-weight:700;color:#0F172A;margin-bottom:10px;">주요 작업 문서 · 화면 Top 10</div>
          <table width="100%" cellpadding="0" cellspacing="0" border="0" style="border-collapse:collapse;background:#FFFFFF;border:1px solid #E2E8F0;border-radius:10px;">
            {work_rows}
          </table>
        </div>
        """

    # 시간대별 미니 막대 (08~21시 중심, 활동 있는 시간 포함)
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

    html_body = f"""<!DOCTYPE html>
<html lang="ko">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1.0"></head>
<body style="margin:0;padding:0;background:#F1F5F9;font-family:'Pretendard','Malgun Gothic','Apple SD Gothic Neo',sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#F1F5F9;padding:24px 12px;">
    <tr>
      <td align="center">
        <table width="640" cellpadding="0" cellspacing="0" border="0" style="max-width:640px;width:100%;background:#FFFFFF;border-radius:16px;overflow:hidden;border:1px solid #E2E8F0;">
          <!-- Header -->
          <tr>
            <td style="background:#0F172A;padding:26px 28px;color:#FFFFFF;">
              <div style="font-size:12px;letter-spacing:0.08em;text-transform:uppercase;color:#93C5FD;font-weight:700;">WORKPULSE · {esc(scope_ko)} 업무 리포트</div>
              <div style="font-size:22px;font-weight:700;margin-top:6px;line-height:1.3;">{esc(date_label)} 업무 활동 보고서</div>
              <div style="font-size:13px;color:#CBD5E1;margin-top:6px;">{esc(who)} · {esc(pc_label)}</div>
            </td>
          </tr>
          <!-- Body -->
          <tr>
            <td style="padding:24px 28px;">
              <!-- Executive Summary -->
              <div style="background:#F8FAFC;border:1px solid #E2E8F0;border-left:4px solid #1D4ED8;border-radius:10px;padding:16px 18px;">
                <div style="font-size:15px;font-weight:700;color:#0F172A;line-height:1.5;">{esc(analysis['summary_headline'])}</div>
                <ul style="margin:10px 0 0 18px;padding:0;">{bullets_html}</ul>
              </div>

              <!-- KPI Row -->
              <table width="100%" cellpadding="0" cellspacing="0" border="0" style="margin-top:18px;">
                <tr>
                  <td width="33%" style="padding:12px;background:#EFF6FF;border-radius:10px;text-align:center;">
                    <div style="font-size:11px;color:#1E40AF;font-weight:600;">순수 PC 작업</div>
                    <div style="font-size:18px;font-weight:800;color:#1D4ED8;margin-top:4px;">{esc(analysis['total_active_text'])}</div>
                  </td>
                  <td width="2%"></td>
                  <td width="32%" style="padding:12px;background:#F8FAFC;border-radius:10px;text-align:center;border:1px solid #E2E8F0;">
                    <div style="font-size:11px;color:#475569;font-weight:600;">활동 시간대</div>
                    <div style="font-size:16px;font-weight:700;color:#0F172A;margin-top:4px;">{esc(analysis['first_active'])} ~ {esc(analysis['last_active'])}</div>
                  </td>
                  <td width="2%"></td>
                  <td width="31%" style="padding:12px;background:#ECFDF5;border-radius:10px;text-align:center;">
                    <div style="font-size:11px;color:#065F46;font-weight:600;">집중 비중</div>
                    <div style="font-size:18px;font-weight:800;color:#059669;margin-top:4px;">{analysis['focus_ratio']}%</div>
                  </td>
                </tr>
              </table>

              <!-- Hourly Bar -->
              <div style="margin-top:24px;">
                <div style="font-size:15px;font-weight:700;color:#0F172A;margin-bottom:10px;">시간대별 작업 흐름</div>
                <div style="background:#F8FAFC;border:1px solid #E2E8F0;border-radius:10px;padding:14px 10px;overflow-x:auto;">
                  <table width="100%" cellpadding="0" cellspacing="0" border="0">
                    <tr>{hour_cells}</tr>
                  </table>
                </div>
              </div>

              <!-- Categories -->
              <div style="margin-top:24px;">
                <div style="font-size:15px;font-weight:700;color:#0F172A;margin-bottom:6px;">업무 유형별 분포</div>
                <table width="100%" cellpadding="0" cellspacing="0" border="0">{cat_rows}</table>
              </div>

              <!-- Programs -->
              <div style="margin-top:24px;">
                <div style="font-size:15px;font-weight:700;color:#0F172A;margin-bottom:10px;">주로 사용한 프로그램</div>
                <table width="100%" cellpadding="0" cellspacing="0" border="0" style="border-collapse:collapse;border:1px solid #E2E8F0;border-radius:10px;">
                  <thead>
                    <tr style="background:#F8FAFC;">
                      <th align="left" style="padding:8px 10px;font-size:12px;color:#475569;border-bottom:1px solid #E2E8F0;">프로그램</th>
                      <th align="left" style="padding:8px 10px;font-size:12px;color:#475569;border-bottom:1px solid #E2E8F0;">업무 분류</th>
                      <th align="right" style="padding:8px 10px;font-size:12px;color:#475569;border-bottom:1px solid #E2E8F0;">사용 시간</th>
                      <th align="right" style="padding:8px 10px;font-size:12px;color:#475569;border-bottom:1px solid #E2E8F0;">비중</th>
                    </tr>
                  </thead>
                  <tbody>{app_rows or '<tr><td colspan="4" style="padding:12px;text-align:center;color:#64748B;font-size:13px;">기록 없음</td></tr>'}</tbody>
                </table>
              </div>

              {work_section}
            </td>
          </tr>
          <!-- Footer -->
          <tr>
            <td style="padding:16px 28px;background:#F8FAFC;border-top:1px solid #E2E8F0;font-size:11px;color:#64748B;line-height:1.6;">
              이 메일은 PC에 설치된 <strong>워크펄스(WorkPulse)</strong>가 로컬 기록을 분석해 자동 발송했습니다.<br>
              모든 분석은 외부 AI 서버 전송 없이 로컬 PC에서 수행되었습니다.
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
        raise ValueError("보고서를 받을 이메일 주소를 입력해 주세요.")
    sender_email = (from_email or username).strip()
    if not sender_email:
        raise ValueError("보내는 사람 이메일(또는 SMTP 계정)을 입력해 주세요.")

    msg = MIMEMultipart("alternative")
    msg["Subject"] = str(Header(subject, "utf-8"))
    msg["From"] = formataddr((str(Header(from_name or "워크펄스", "utf-8")), sender_email))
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
    start_d, end_d = resolve_report_range(scope, target_date)
    date_range = start_d if start_d == end_d else f"{start_d} ~ {end_d}"

    sessions = STORE.get_sessions(start_d, end_d, include_idle=True)
    analysis = analyze_sessions(sessions, start_d, end_d)
    subject, plain_text, html_body = build_report_email(analysis, cfg, scope=scope)

    if skip_if_empty and analysis["total_active_sec"] <= 0:
        STORE.add_mail_log(
            slot_key=slot_key,
            scope=scope,
            date_range=date_range,
            recipients=", ".join(recipients),
            subject=subject,
            status="skipped",
            error_message="기록된 활동이 없어 예약 발송을 건너뛰었습니다.",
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
            from_name=str(mail_cfg.get("from_name") or "워크펄스 업무 리포트").strip(),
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
    subject = "[워크펄스] 메일 발송 연동 테스트 성공"
    plain_text = f"워크펄스 SMTP 메일 설정이 정상적으로 연동되었습니다.\n발송 시각: {now_str}"
    html_body = f"""<!DOCTYPE html>
<html lang="ko"><body style="font-family:'Pretendard','Malgun Gothic',sans-serif;background:#F1F5F9;padding:24px;">
  <div style="max-width:520px;margin:0 auto;background:#FFFFFF;border-radius:14px;padding:24px;border:1px solid #E2E8F0;">
    <div style="font-size:12px;color:#1D4ED8;font-weight:700;letter-spacing:0.06em;">WORKPULSE MAIL TEST</div>
    <h2 style="margin:8px 0 12px;color:#0F172A;font-size:20px;">메일 보고서 발송 준비가 완료되었습니다</h2>
    <p style="color:#334155;font-size:14px;line-height:1.6;">
      설정하신 SMTP 서버를 통해 이 테스트 메일이 정상적으로 도착했습니다.<br>
      예약된 요일과 시각이 되면 PC 업무 분석 보고서가 자동으로 이 메일 주소로 발송됩니다.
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
        from_name=str(mail_cfg.get("from_name") or "워크펄스 업무 리포트").strip(),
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
