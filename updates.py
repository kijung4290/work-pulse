"""
워크펄스(WorkPulse) · GitHub Releases 실시간 자동 업데이트 모듈
- 공개 GitHub 저장소(kijung4290/work-pulse)의 최신 릴리스를 10분 간격 또는 수동 확인
- 설치형 EXE(frozen) 실행 시 WorkPulse-Setup-{version}-x64.exe를 SHA-256 검증 후 무음 업데이트·재시작
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

VERSION = "1.3.3"
APP_MUTEX_NAME = "WorkPulseDesktopAppMutex"
REPOSITORY = os.environ.get("WORKPULSE_REPO", "kijung4290/work-pulse")
API_BASE = f"https://api.github.com/repos/{REPOSITORY}"
SITE_BASE = f"https://github.com/{REPOSITORY}"
MAX_INSTALLER_BYTES = 250 * 1024 * 1024
_ETAG_LOCK = threading.Lock()
_LAST_ETAG: Optional[str] = None
_LAST_RELEASE_PAYLOAD: Optional[Dict[str, Any]] = None
_MUTEX_LOCK = threading.Lock()
_MUTEX_HANDLE: Optional[int] = None


def acquire_app_mutex() -> None:
    """Inno Setup AppMutex 감지를 위해 Windows 네임드 뮤텍스를 획득한다."""
    global _MUTEX_HANDLE
    if sys.platform != "win32":
        return
    with _MUTEX_LOCK:
        if _MUTEX_HANDLE:
            return
        try:
            kernel32 = ctypes.windll.kernel32
            kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
            kernel32.CreateMutexW.restype = ctypes.c_void_p
            handle = kernel32.CreateMutexW(None, False, APP_MUTEX_NAME)
            if handle:
                _MUTEX_HANDLE = int(handle)
        except Exception:
            pass


def release_app_mutex() -> None:
    """무음 업데이트 설치기 실행 직전 AppMutex를 해제해 '실행 중 감지' 모달 차단을 방지한다."""
    global _MUTEX_HANDLE
    if sys.platform != "win32":
        return
    with _MUTEX_LOCK:
        handle = _MUTEX_HANDLE
        _MUTEX_HANDLE = None
    if handle:
        try:
            kernel32 = ctypes.windll.kernel32
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel32.CloseHandle.restype = ctypes.c_bool
            kernel32.CloseHandle(ctypes.c_void_p(handle))
        except Exception:
            pass
RELEASE_HOSTS = {
    "github.com",
    "api.github.com",
    "release-assets.githubusercontent.com",
    "objects.githubusercontent.com",
}


class _GitHubOnlyRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlsplit(newurl)
        if parsed.scheme != "https" or parsed.hostname not in RELEASE_HOSTS or parsed.username or parsed.password:
            raise ValueError("GitHub 외부 주소로의 리다이렉트를 보안상 차단했습니다.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = build_opener(_GitHubOnlyRedirect())


@dataclass(frozen=True)
class ReleaseInfo:
    version: str
    tag: str
    html_url: str
    asset_name: Optional[str]
    download_url: Optional[str]
    size: int
    digest: Optional[str]
    notes: str


def version_tuple(tag: str) -> tuple[int, int, int]:
    match = re.fullmatch(r"v?(\d{1,5})\.(\d{1,5})\.(\d{1,5})", (tag or "").strip())
    if match is None:
        raise ValueError(f"지원하지 않는 버전 형식입니다: {tag}")
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def _gh_request(url: str, accept: str, *, etag: Optional[str] = None) -> Request:
    headers = {
        "User-Agent": f"WorkPulse-Updater/{VERSION}",
        "Accept": accept,
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if etag:
        headers["If-None-Match"] = etag
    token = os.environ.get("WORKPULSE_GH_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return Request(url, headers=headers)


def parse_release_payload(payload: Dict[str, Any], current_version: str = VERSION) -> Optional[ReleaseInfo]:
    tag = str(payload.get("tag_name") or "").strip()
    if not tag or payload.get("draft") or payload.get("prerelease"):
        return None
    if version_tuple(tag) <= version_tuple(current_version):
        return None

    ver = tag.removeprefix("v")
    expected_name = f"WorkPulse-Setup-{ver}-x64.exe"
    expected_url = f"{SITE_BASE}/releases/download/{tag}/{expected_name}"
    html_url = str(payload.get("html_url") or f"{SITE_BASE}/releases/tag/{tag}")
    notes = str(payload.get("body") or "").strip()[:1200]

    for asset in payload.get("assets") or []:
        name = asset.get("name")
        dl = asset.get("browser_download_url")
        size = asset.get("size")
        digest = str(asset.get("digest") or "")
        if (
            name == expected_name
            and dl == expected_url
            and isinstance(size, int)
            and 0 < size <= MAX_INSTALLER_BYTES
        ):
            sha256 = digest[7:] if re.fullmatch(r"sha256:[a-f0-9]{64}", digest) else None
            return ReleaseInfo(
                version=ver,
                tag=tag,
                html_url=html_url,
                asset_name=expected_name,
                download_url=dl,
                size=size,
                digest=sha256,
                notes=notes,
            )

    return ReleaseInfo(
        version=ver,
        tag=tag,
        html_url=html_url,
        asset_name=None,
        download_url=None,
        size=0,
        digest=None,
        notes=notes,
    )


def fetch_latest_release(current_version: str = VERSION) -> Optional[ReleaseInfo]:
    global _LAST_ETAG, _LAST_RELEASE_PAYLOAD
    with _ETAG_LOCK:
        cached_etag = _LAST_ETAG
        cached_payload = _LAST_RELEASE_PAYLOAD

    try:
        req = _gh_request(
            f"{API_BASE}/releases/latest",
            "application/vnd.github+json",
            etag=cached_etag,
        )
        with _OPENER.open(req, timeout=12) as resp:
            data = resp.read(1024 * 1024)
            new_etag = resp.headers.get("ETag")
        payload = json.loads(data.decode("utf-8"))
        with _ETAG_LOCK:
            if new_etag:
                _LAST_ETAG = new_etag
            _LAST_RELEASE_PAYLOAD = payload
        return parse_release_payload(payload, current_version)
    except HTTPError as exc:
        if exc.code == 304 and cached_payload is not None:
            return parse_release_payload(cached_payload, current_version)
        if exc.code == 404:
            return None
        raise RuntimeError(f"GitHub 릴리스 조회 실패 (HTTP {exc.code})") from exc
    except URLError as exc:
        raise RuntimeError(f"네트워크 연결 실패: {exc.reason}") from exc


def cleanup_stale_installers(max_age_sec: int = 3600) -> int:
    """이전 자동 업데이트로 %TEMP%에 남아 있는 오래된 WorkPulse 설치 파일을 정리한다."""
    removed = 0
    now = time.time()
    tmp_dir = Path(tempfile.gettempdir())
    for cand in tmp_dir.glob("WorkPulse-*.exe"):
        try:
            st = cand.stat()
            if (now - st.st_mtime) >= max_age_sec:
                cand.unlink(missing_ok=True)
                removed += 1
        except OSError:
            pass
    return removed


def download_installer(release: ReleaseInfo, on_progress=None) -> Path:
    if not release.download_url or not release.size:
        raise ValueError("해당 릴리스에 Windows 설치 파일(.exe)이 포함되어 있지 않습니다.")

    fd, tmp_name = tempfile.mkstemp(prefix=f"WorkPulse-{release.version}-", suffix=".exe")
    path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as dst, _OPENER.open(
            _gh_request(release.download_url, "application/octet-stream"), timeout=60
        ) as src:
            written = 0
            last_pct = -1
            while True:
                chunk = src.read(256 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > release.size:
                    raise ValueError("다운로드 크기가 릴리스 정보와 일치하지 않습니다.")
                dst.write(chunk)
                pct = int(written * 100 / release.size)
                if on_progress and pct != last_pct:
                    on_progress(pct)
                    last_pct = pct

        if path.stat().st_size != release.size:
            raise ValueError("설치 파일 크기가 일치하지 않습니다.")
        if release.digest:
            with path.open("rb") as f:
                actual = hashlib.file_digest(f, "sha256").hexdigest()
            if actual != release.digest:
                raise ValueError("설치 파일의 SHA-256 무결성 검증에 실패했습니다.")
        return path
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def launch_silent_update(installer_path: Path) -> None:
    # 설치기가 AppMutex를 감지해 대화상자로 멈추지 않도록 먼저 뮤텍스를 해제한다.
    release_app_mutex()
    args = [
        str(installer_path),
        "/VERYSILENT",
        "/SUPPRESSMSGBOXES",
        "/CLOSEAPPLICATIONS",
        "/FORCECLOSEAPPLICATIONS",
        "/NORESTART",
        "/WORKPULSEUPDATE=1",
    ]
    bundle = getattr(sys, "_MEIPASS", None)
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    if bundle:
        folder = Path(sys.executable).resolve().parent
        if (folder / "unins000.exe").exists():
            args.append(f"/DIR={folder}")
        path_parts = env.get("PATH", "").split(os.pathsep)
        env["PATH"] = os.pathsep.join(
            p for p in path_parts if p and not Path(p).is_relative_to(bundle)
        )
        try:
            ctypes.windll.kernel32.SetDllDirectoryW(None)
        except Exception:
            pass
    try:
        subprocess.Popen(args, env=env, close_fds=True)
    finally:
        if bundle:
            try:
                ctypes.windll.kernel32.SetDllDirectoryW(ctypes.c_wchar_p(bundle))
            except Exception:
                pass


class UpdateManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.state: Dict[str, Any] = {
            "current_version": VERSION,
            "repository": REPOSITORY,
            "repo_url": SITE_BASE,
            "is_installed_exe": bool(getattr(sys, "frozen", False)),
            "auto_install": True,
            "checking": False,
            "downloading": False,
            "progress": 0,
            "update_available": False,
            "can_auto_install": False,
            "latest_version": VERSION,
            "release_url": None,
            "notes": "",
            "last_checked": None,
            "error": None,
            "status_text": f"v{VERSION} 사용 중",
        }
        self._latest_release: Optional[ReleaseInfo] = None
        self._bg_started = False
        self._notifier = None
        self._auto_attempted_versions: set[str] = set()

    def set_notifier(self, cb) -> None:
        with self._lock:
            self._notifier = cb

    def _notify(self, title: str, msg: str) -> None:
        cb = None
        with self._lock:
            cb = self._notifier
        if cb:
            try:
                cb(title, msg)
            except Exception:
                pass

    def _is_auto_install_enabled(self) -> bool:
        try:
            from config import SETTINGS
            return bool((SETTINGS.get().get("updates") or {}).get("auto_install", True))
        except Exception:
            return True

    def _can_run_silent_auto_update(self) -> bool:
        return bool(getattr(sys, "frozen", False)) or os.environ.get("WORKPULSE_FORCE_AUTO_UPDATE") == "1"

    def poll_once(self) -> Dict[str, Any]:
        """최신 릴리스를 확인하고, 설치형 앱에서 자동 업데이트가 켜져 있으면 무음 자동 설치를 시작한다."""
        snap = self.check_now(silent=True)
        auto_on = self._is_auto_install_enabled()
        with self._lock:
            self.state["auto_install"] = auto_on
            rel = self._latest_release
            already_attempted = bool(rel and rel.version in self._auto_attempted_versions)

        if not (auto_on and rel and rel.download_url and self._can_run_silent_auto_update()):
            return self.snapshot()
        if already_attempted:
            return self.snapshot()

        # 집중 세션(딥워크 타이머) 진행 중에는 재시작을 미뤄 몰입이 끊기지 않게 보호
        try:
            from focus import FOCUS
            if FOCUS.is_active():
                with self._lock:
                    self.state["status_text"] = f"새 버전 v{rel.version} 대기 중 (집중 세션 종료 후 자동 업데이트)"
                return self.snapshot()
        except Exception:
            pass

        with self._lock:
            self._auto_attempted_versions.add(rel.version)

        self._notify(
            "워크펄스 자동 업데이트",
            f"새 버전 v{rel.version}을 감지해 백그라운드에서 안전하게 자동 업데이트합니다.",
        )
        return self.start_install(auto=True)

    def start_background_polling(self, interval_sec: int = 600) -> None:
        if self._bg_started:
            return
        self._bg_started = True
        try:
            cleanup_stale_installers()
        except Exception:
            pass

        def loop() -> None:
            time.sleep(4.0)
            while True:
                try:
                    self.poll_once()
                except Exception:
                    pass
                try:
                    from config import SETTINGS
                    mins = int((SETTINGS.get().get("updates") or {}).get("check_interval_min", 10))
                    sleep_sec = max(60, min(3600, mins * 60))
                except Exception:
                    sleep_sec = interval_sec
                time.sleep(sleep_sec)

        threading.Thread(target=loop, daemon=True, name="workpulse-updater").start()

    def snapshot(self) -> Dict[str, Any]:
        auto_on = self._is_auto_install_enabled()
        with self._lock:
            out = dict(self.state)
            out["auto_install"] = auto_on
            return out

    def check_now(self, silent: bool = False) -> Dict[str, Any]:
        with self._lock:
            if self.state["checking"] or self.state["downloading"]:
                return dict(self.state)
            self.state["checking"] = True
            self.state["error"] = None
            self.state["status_text"] = "GitHub 최신 버전 확인 중…"

        try:
            rel = fetch_latest_release(VERSION)
            with self._lock:
                self._latest_release = rel
                self.state["checking"] = False
                self.state["last_checked"] = time.strftime("%Y-%m-%d %H:%M:%S")
                if rel is not None:
                    self.state["update_available"] = True
                    self.state["latest_version"] = rel.version
                    self.state["release_url"] = rel.html_url
                    self.state["notes"] = rel.notes
                    self.state["can_auto_install"] = bool(rel.download_url)
                    self.state["status_text"] = f"새 버전 v{rel.version} 사용 가능"
                else:
                    self.state["update_available"] = False
                    self.state["latest_version"] = VERSION
                    self.state["can_auto_install"] = False
                    self.state["status_text"] = f"최신 버전(v{VERSION}) 사용 중"
        except Exception as exc:
            with self._lock:
                self.state["checking"] = False
                self.state["last_checked"] = time.strftime("%Y-%m-%d %H:%M:%S")
                self.state["error"] = None if silent else str(exc)
                self.state["status_text"] = f"v{VERSION} (GitHub 연결 대기)"
        return self.snapshot()

    def start_install(self, *, auto: bool = False) -> Dict[str, Any]:
        with self._lock:
            rel = self._latest_release
            if not rel or not rel.download_url:
                raise ValueError("설치할 새 릴리스 파일이 없습니다. 먼저 업데이트를 확인해 주세요.")
            if self.state["downloading"]:
                return dict(self.state)
            self.state["downloading"] = True
            self.state["progress"] = 0
            self.state["error"] = None
            prefix = "자동 업데이트 · " if auto else ""
            self.state["status_text"] = f"{prefix}v{rel.version} 설치 파일 내려받는 중…"

        def worker() -> None:
            try:
                def on_prog(pct: int) -> None:
                    with self._lock:
                        self.state["progress"] = pct
                        self.state["status_text"] = f"{prefix}v{rel.version} 내려받는 중… {pct}%"

                installer = download_installer(rel, on_progress=on_prog)
                with self._lock:
                    self.state["progress"] = 100
                    self.state["status_text"] = f"v{rel.version} 설치 시작 중… 곧 앱이 재시작됩니다."
                launch_silent_update(installer)
                time.sleep(0.25)
                os._exit(0)
            except Exception as exc:
                with self._lock:
                    self.state["downloading"] = False
                    self.state["error"] = str(exc)
                    self.state["status_text"] = f"업데이트 실패: {exc}"

        threading.Thread(target=worker, daemon=True, name="workpulse-installer").start()
        return self.snapshot()


UPDATER = UpdateManager()
