"""
워크펄스(WorkPulse) · Windows 시스템 트레이 아이콘 관리 모듈 (v1.3.0)
- 창을 닫아도 트레이에서 백그라운드 기록과 메일 스케줄러가 계속 동작
- 시간 한정 일시정지(30분/1시간), 집중 세션(25분/50분) 시작·종료, 알림(notify) 지원
"""

from __future__ import annotations

import threading
from typing import Callable, Optional

from PIL import Image, ImageDraw

from focus import FOCUS
from mailer import send_work_report
from tracker import TRACKER
from updates import UPDATER, VERSION


def create_tray_icon_image(paused: bool = False, focusing: bool = False) -> Image.Image:
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    if paused:
        bg = (100, 116, 139, 255)
        accent = (226, 232, 240, 255)
    elif focusing:
        bg = (79, 70, 229, 255)  # 집중 모드 인디고
        accent = (250, 204, 21, 255)  # 집중 골드 도트
    else:
        bg = (29, 78, 216, 255)
        accent = (52, 211, 153, 255)

    # 둥근 사각형 배경
    draw.rounded_rectangle([4, 4, 60, 60], radius=16, fill=bg)
    # 펄스(활동 파형) 라인
    pts = [(13, 35), (22, 35), (27, 20), (35, 45), (42, 27), (51, 27)]
    draw.line(pts, fill=(255, 255, 255, 255), width=5, joint="curve")
    # 우상단 상태 도트
    draw.ellipse([44, 10, 54, 20], fill=accent)
    return img


class TrayController:
    def __init__(self, on_open_dashboard: Callable[[], None], on_quit: Callable[[], None]) -> None:
        self._on_open_dashboard = on_open_dashboard
        self._on_quit = on_quit
        self._icon = None
        self._thread: Optional[threading.Thread] = None

    def notify(self, title: str, message: str) -> None:
        if self._icon is not None:
            try:
                self._icon.notify(message, title or "워크펄스")
            except Exception:
                pass

    def refresh_icon(self) -> None:
        if self._icon is None:
            return
        try:
            paused = TRACKER.is_paused()
            focusing = FOCUS.is_active()
            self._icon.icon = create_tray_icon_image(paused=paused, focusing=focusing)
            if paused:
                snap = TRACKER.snapshot()
                until = f" ~{snap['paused_until_text']}" if snap.get("paused_until_text") else ""
                self._icon.title = f"워크펄스 v{VERSION} (일시정지{until})"
            elif focusing:
                fsnap = FOCUS.snapshot()
                rem_min = max(1, int(round((fsnap.get("remaining_sec") or 0) / 60.0)))
                self._icon.title = f"워크펄스 v{VERSION} (집중 약 {rem_min}분 남음)"
            else:
                self._icon.title = f"워크펄스 v{VERSION} (업무 기록 중)"
            self._icon.update_menu()
        except Exception:
            pass

    def start(self) -> bool:
        try:
            import pystray
        except Exception:
            return False

        def open_action(icon, item):
            self._on_open_dashboard()

        def toggle_pause(icon, item):
            new_paused = not TRACKER.is_paused()
            TRACKER.set_paused(new_paused)
            self.refresh_icon()

        def pause_for(minutes: int):
            def _action(icon, item):
                TRACKER.set_paused(True, duration_min=minutes)
                self.refresh_icon()
                self.notify("워크펄스 일시정지", f"{minutes}분 동안 기록을 멈춥니다. 시간이 지나면 자동 재개됩니다.")
            return _action

        def toggle_focus_25(icon, item):
            if FOCUS.is_active():
                FOCUS.stop(completed=False)
                self.refresh_icon()
                self.notify("집중 세션 종료", "진행 중이던 집중 세션을 마쳤습니다.")
            else:
                FOCUS.start(minutes=25, label="트레이 25분 집중")
                self.refresh_icon()
                self.notify("25분 집중 세션 시작", "방해 없이 차분하게 몰입해 보세요!")

        def start_focus_50(icon, item):
            FOCUS.start(minutes=50, label="트레이 50분 딥워크")
            self.refresh_icon()
            self.notify("50분 딥워크 시작", "깊은 몰입 세션을 시작했습니다.")

        def send_now_action(icon, item):
            def worker():
                try:
                    res = send_work_report(scope="daily")
                    icon.notify(f"일간 업무 보고서를 발송했습니다 ({res.get('date_range', '')}).", "워크펄스")
                except Exception as exc:
                    icon.notify(f"메일 발송 실패: {exc}", "워크펄스")

            threading.Thread(target=worker, daemon=True).start()

        def check_update_action(icon, item):
            def worker():
                st = UPDATER.check_now(silent=False)
                if st.get("update_available"):
                    icon.notify(
                        f"새 버전 v{st['latest_version']}이 있습니다. 대시보드에서 업데이트하세요.",
                        "워크펄스 업데이트",
                    )
                else:
                    icon.notify(st.get("status_text") or "최신 버전입니다.", "워크펄스")

            threading.Thread(target=worker, daemon=True).start()

        def quit_action(icon, item):
            try:
                icon.stop()
            finally:
                self._on_quit()

        menu = pystray.Menu(
            pystray.MenuItem("오늘 돌아보기 열기", open_action, default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                lambda item: "집중 세션 종료" if FOCUS.is_active() else "25분 집중 세션 시작",
                toggle_focus_25,
            ),
            pystray.MenuItem("50분 딥워크 시작", start_focus_50),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                lambda item: "기록 다시 시작" if TRACKER.is_paused() else "기록 잠시 멈추기",
                toggle_pause,
            ),
            pystray.MenuItem("30분만 일시정지", pause_for(30)),
            pystray.MenuItem("1시간만 일시정지", pause_for(60)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("지금 내 메일로 하루 회고 받기", send_now_action),
            pystray.MenuItem("업데이트 확인", check_update_action),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("워크펄스 완전 종료", quit_action),
        )

        self._icon = pystray.Icon(
            "WorkPulse",
            create_tray_icon_image(paused=TRACKER.is_paused(), focusing=FOCUS.is_active()),
            f"워크펄스 v{VERSION} (업무 기록 중)",
            menu,
        )

        def run_tray():
            try:
                self._icon.run()
            except Exception:
                pass

        self._thread = threading.Thread(target=run_tray, daemon=True, name="workpulse-tray")
        self._thread.start()
        return True

    def stop(self) -> None:
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                pass
