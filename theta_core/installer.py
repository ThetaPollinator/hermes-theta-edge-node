"""Windows Theta Edge Node installer, launcher and log reader.

Downloads only from Theta's official endpoint, verifies the installer against a
pinned SHA-256 and the pinned Theta Labs Authenticode certificate, and never
installs at plugin import time.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from . import keystore, state

DOWNLOAD_URL = "https://theta-mkt-api.thetatoken.org/v1/downloads/edge-node/windows"
ALLOWED_HOSTS = {
    "theta-mkt-api.thetatoken.org",
    "assets.thetatoken.org",
}
S3_HOST = "s3.us-east-2.amazonaws.com"
S3_PATH_PREFIX = "/assets.thetatoken.org/"
EXE_NAME = "Theta Edge Node.exe"
INSTALLER_NAME = "ThetaEdgeNodeSetup.exe"
SIGNATURE_SCRIPT = "verify_signature.ps1"
PROGRESS_FILE = "install-progress.json"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "ThetaEdgeNode"
# Fallback discovery: the 5.2.26 installer unpacks under
# %LOCALAPPDATA%\Programs\theta-pgn and writes no InstallLocation value, so
# fixed candidate paths alone miss it.
PROGRAMS_SUBPATH = Path("Programs")
PROGRAMS_SCAN_DEPTH = 1

# Catalog bumps update this table. A build that is not pinned here is refused,
# so /node/update can only install a reviewed Theta release.
PINNED_INSTALLERS = {
    "5.2.26": "6acac6a905cdf74cce703d4b1ada0da18569b32781105ba1557003d10655f4eb",
}
SIGNER_SUBJECT = 'CN="Theta Labs, Inc.", O="Theta Labs, Inc.", L=San Jose, S=California, C=US'
SIGNER_THUMBPRINT = "D5A10D49B0D0CCC53CDA4F3883AD7E23DB107001"
VERSION_RE = re.compile(r"Setup[+ ](\d+(?:\.\d+)+)\.exe", re.IGNORECASE)

_PROGRESS: dict[str, Any] = {
    "phase": "idle",
    "version": "",
    "downloaded": 0,
    "total": 0,
    "sha256": "",
    "signature": {},
    "path": "",
    "error": "",
    "installed_path": "",
}
_LOCK = threading.Lock()


def progress() -> dict[str, Any]:
    with _LOCK:
        return dict(_PROGRESS)


def _progress_path() -> Path:
    return state.data_dir() / PROGRESS_FILE


def _persist_progress() -> None:
    try:
        with _LOCK:
            snapshot = dict(_PROGRESS)
        path = _progress_path()
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(json.dumps(snapshot, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(temporary, path)
    except Exception:
        # Progress is a UI convenience; never let a locked data dir break an install.
        pass


def _set(**values: Any) -> None:
    with _LOCK:
        _PROGRESS.update(values)
    _persist_progress()


def _restore_progress() -> None:
    """Pick up the last install phase after a Hermes restart.

    An interrupted install resolves against the disk: if the exe is there the
    install finished; if not, the pane offers Recheck and Retry.
    """
    try:
        stored = json.loads(_progress_path().read_text(encoding="utf-8"))
    except Exception:
        return
    if not isinstance(stored, dict):
        return
    with _LOCK:
        for key in _PROGRESS:
            if key in stored:
                _PROGRESS[key] = stored[key]
    phase = stored.get("phase")
    if phase in {"downloading", "verifying", "installing"}:
        exe = find_exe()
        if exe:
            _set(phase="done", installed_path=str(exe), error="")
        else:
            _set(
                phase="manual",
                error="The install was interrupted when Hermes closed. If the installer window is open, finish it, then press Recheck install.",
            )


def _programs_dirs() -> list[Path]:
    """Application folders the Theta installer has been seen to use.

    The 5.2.26 installer unpacks into a short random-looking folder under
    ``%LOCALAPPDATA%\\Programs`` (``theta-pgn`` on this machine) and registers
    no InstallLocation, so scan one level under Programs for the exe.
    """
    roots = []
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    program_files = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    program_files_x86 = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
    for parent in (local / PROGRAMS_SUBPATH, program_files, program_files_x86):
        if not str(parent) or not parent.is_dir():
            continue
        roots.append(parent)
    found: list[Path] = []
    for root in roots:
        try:
            children = sorted((entry for entry in root.iterdir() if entry.is_dir()), key=lambda p: p.name.lower())
        except OSError:
            continue
        for child in children:
            if child.name.startswith(("WindowsApps", "Microsoft", "Common")):
                continue
            candidate = child / EXE_NAME
            if candidate.is_file():
                found.append(candidate)
    return found


def _candidate_paths() -> list[Path]:
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    program_files = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    user = Path(os.environ.get("USERPROFILE", ""))
    fixed = [
        local / "Programs" / "Theta Edge Node" / EXE_NAME,
        local / "Programs" / "theta-edge-node" / EXE_NAME,
        local / "Programs" / "theta-pgn" / EXE_NAME,
        program_files / "Theta Edge Node" / EXE_NAME,
        user / "AppData" / "Local" / "Programs" / "Theta Edge Node" / EXE_NAME,
    ]
    return [*fixed, *_programs_dirs()]


def _exe_from_registry_string(value: str) -> Path | None:
    """Resolve an exe path from InstallLocation, DisplayIcon or UninstallString."""
    if not value:
        return None
    text = str(value).strip()
    # DisplayIcon is often "C:\path\Theta Edge Node.exe,0"; UninstallString is quoted.
    match = re.search(r'([A-Za-z]:\\[^",]+?\.exe)', text, re.IGNORECASE)
    if match:
        candidate = Path(match.group(1))
        return candidate
    if text.startswith('"') and '"' in text[1:]:
        candidate = Path(text[1 : text.index('"', 1)])
        return candidate
    return None


def _registry_paths() -> list[Path]:
    try:
        import winreg
    except ImportError:
        return []
    found: list[Path] = []
    roots = [
        (winreg.HKEY_CURRENT_USER, winreg.KEY_READ),
        (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_READ | winreg.KEY_WOW64_64KEY),
        (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_READ | winreg.KEY_WOW64_32KEY),
    ]
    for root, flags in roots:
        try:
            base = winreg.OpenKey(root, r"Software\Microsoft\Windows\CurrentVersion\Uninstall", 0, flags)
        except OSError:
            continue
        try:
            count = winreg.QueryInfoKey(base)[0]
        except OSError:
            continue
        for index in range(count):
            try:
                subkey = winreg.OpenKey(base, winreg.EnumKey(base, index))
                display = str(winreg.QueryValueEx(subkey, "DisplayName")[0])
                if "theta" not in display.lower() or "edge node" not in display.lower():
                    continue
                for name in ("InstallLocation", "DisplayIcon", "UninstallString"):
                    try:
                        raw = str(winreg.QueryValueEx(subkey, name)[0])
                    except OSError:
                        continue
                    resolved = _exe_from_registry_string(raw)
                    if resolved is None and raw:
                        resolved = Path(raw) / EXE_NAME
                    if resolved is not None and resolved.name.lower() == EXE_NAME.lower():
                        found.append(resolved)
                        if resolved.is_file():
                            return found
            except OSError:
                continue
    return found


def valid_override_path(value: str) -> bool:
    if not value:
        return False
    path = Path(value)
    return path.name == EXE_NAME and path.is_file()


def find_exe(override: str = "") -> Path | None:
    if override and valid_override_path(override):
        return Path(override)
    for candidate in [*_candidate_paths(), *_registry_paths()]:
        if candidate.is_file():
            return candidate
    return None


_VERSION_CACHE: dict[str, str] = {}


def file_version(exe: Path | None) -> str:
    """Product/File version of Theta Edge Node.exe (e.g. '5.2.26.0').

    The edgecore RPC reports an internal build string (0.0.1); the version the
    user recognizes is the Windows file version of the installed app.
    """
    if exe is None:
        return ""
    key = str(exe)
    if key in _VERSION_CACHE:
        return _VERSION_CACHE[key]
    version = ""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            api = ctypes.windll.version
            size = api.GetFileVersionInfoSizeW(key, None)
            if size:
                buffer = ctypes.create_string_buffer(size)
                if api.GetFileVersionInfoW(key, 0, size, buffer):
                    pointer = ctypes.c_void_p()
                    length = wintypes.UINT()
                    if api.VerQueryValueW(buffer, "\\", ctypes.byref(pointer), ctypes.byref(length)):

                        class _FixedFileInfo(ctypes.Structure):
                            _fields_ = [
                                ("dwSignature", wintypes.DWORD),
                                ("dwStrucVersion", wintypes.DWORD),
                                ("dwFileVersionMS", wintypes.DWORD),
                                ("dwFileVersionLS", wintypes.DWORD),
                                ("dwProductVersionMS", wintypes.DWORD),
                                ("dwProductVersionLS", wintypes.DWORD),
                                ("dwFileFlagsMask", wintypes.DWORD),
                                ("dwFileFlags", wintypes.DWORD),
                                ("dwFileOS", wintypes.DWORD),
                                ("dwFileType", wintypes.DWORD),
                                ("dwFileSubtype", wintypes.DWORD),
                                ("dwFileDateMS", wintypes.DWORD),
                                ("dwFileDateLS", wintypes.DWORD),
                            ]

                        info = ctypes.cast(pointer, ctypes.POINTER(_FixedFileInfo)).contents
                        high, low = info.dwFileVersionMS, info.dwFileVersionLS
                        version = f"{high >> 16}.{high & 0xFFFF}.{low >> 16}.{low & 0xFFFF}"
        except Exception:
            version = ""
    _VERSION_CACHE[key] = version
    return version


def rescan() -> Path | None:
    """Scan the box for an installed Theta Edge Node and remember its path.

    Called after a silent install and from the pane's Recheck button, so a
    completed install is picked up without restarting Hermes. A stale
    edge_node_path override is cleared when the scan finds the exe somewhere
    else (the app moves between Theta builds).
    """
    settings = state.load_settings()
    override = str(settings.get("edge_node_path") or "")
    exe = find_exe(override)
    if exe is None and override:
        exe = find_exe("")
    if exe is not None and str(exe) != override:
        state.save_settings({"edge_node_path": str(exe)})
    return exe


def confirm_installed(exe: Path) -> None:
    """Record a discovered install: remember the path and mark progress done."""
    path = Path(exe)
    if not valid_override_path(str(path)):
        raise ValueError(f"not a Theta Edge Node executable: {path}")
    state.save_settings({"edge_node_path": str(path)})
    _set(phase="done", installed_path=str(path), error="", path=_PROGRESS.get("path", ""))


def keystore_path() -> Path | None:
    return keystore.latest_keystore()


def node_process_running() -> bool:
    try:
        completed = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {EXE_NAME}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return EXE_NAME.lower() in (completed.stdout or "").lower()
    except Exception:
        return False


def launch(exe: Path) -> None:
    path = Path(exe)
    if path.name != EXE_NAME or not path.is_file():
        raise ValueError(f"refusing to launch {path.name!r}; expected {EXE_NAME}")
    os.startfile(str(path))  # type: ignore[attr-defined]


def stop() -> None:
    subprocess.run(
        ["taskkill", "/IM", EXE_NAME, "/F"],
        capture_output=True,
        text=True,
        timeout=15,
    )


def verify_host(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https":
        return False
    host = (parsed.hostname or "").lower()
    if host in ALLOWED_HOSTS:
        return True
    if host == S3_HOST:
        return parsed.path.startswith(S3_PATH_PREFIX)
    return False


def installer_version(url: str) -> str:
    match = VERSION_RE.search(urllib.parse.unquote(url))
    return match.group(1) if match else ""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def authenticode(path: Path) -> dict[str, Any]:
    """Return the Authenticode status and signer for a downloaded installer."""
    script = state.data_dir() / SIGNATURE_SCRIPT
    script.write_text(
        "param([string]$Path)\n"
        "$sig = Get-AuthenticodeSignature -LiteralPath $Path\n"
        "$cert = $sig.SignerCertificate\n"
        "[pscustomobject]@{\n"
        "  Status = $sig.Status.ToString()\n"
        "  Subject = if ($cert) { $cert.Subject } else { '' }\n"
        "  Thumbprint = if ($cert) { $cert.Thumbprint } else { '' }\n"
        "} | ConvertTo-Json -Compress\n",
        encoding="utf-8",
    )
    try:
        completed = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except Exception as exc:  # noqa: BLE001 - signature check is best effort at the edge
        return {"status": "Unavailable", "subject": "", "thumbprint": "", "error": str(exc)}
    output = (completed.stdout or "").strip().lstrip("\ufeff")
    try:
        payload = json.loads(output) if output else {}
    except json.JSONDecodeError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    return {
        "status": str(payload.get("Status") or "Unknown"),
        "subject": str(payload.get("Subject") or ""),
        "thumbprint": str(payload.get("Thumbprint") or ""),
        "error": (completed.stderr or "").strip() if completed.returncode else "",
    }


def verify_installer(path: Path, version: str) -> tuple[bool, dict[str, Any], str]:
    actual = _sha256(path)
    info = authenticode(path)
    info.update({"sha256": actual, "version": version})

    expected = PINNED_INSTALLERS.get(version)
    if not expected:
        return False, info, f"installer version {version or 'unknown'} is not pinned"
    if actual != expected:
        return False, info, "SHA-256 does not match the pinned build"
    if info.get("status") != "Valid":
        return False, info, f"signature status: {info.get('status') or 'unknown'}"
    if str(info.get("thumbprint") or "").upper() != SIGNER_THUMBPRINT:
        return False, info, "signer thumbprint does not match the pinned Theta Labs certificate"
    if str(info.get("subject") or "").strip() != SIGNER_SUBJECT:
        return False, info, "signer subject does not match the pinned Theta Labs certificate"
    return True, info, ""


def download_and_install() -> None:
    _set(
        phase="downloading",
        version="",
        downloaded=0,
        total=0,
        sha256="",
        signature={},
        path="",
        error="",
        installed_path="",
    )
    destination = state.data_dir() / "downloads" / INSTALLER_NAME
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        request = urllib.request.Request(
            DOWNLOAD_URL, headers={"User-Agent": "hermes-theta-edge-node/0.5"}
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            final_url = response.geturl()
            if not verify_host(final_url):
                raise RuntimeError(f"unexpected download host: {urllib.parse.urlparse(final_url).hostname}")
            total = int(response.headers.get("Content-Length") or 0)
            version = installer_version(final_url)
            _set(total=total, version=version)
            digest = hashlib.sha256()
            with open(destination, "wb") as handle:
                while True:
                    chunk = response.read(1024 * 256)
                    if not chunk:
                        break
                    handle.write(chunk)
                    digest.update(chunk)
                    with _LOCK:
                        _PROGRESS["downloaded"] += len(chunk)
        _set(phase="verifying", sha256=digest.hexdigest(), version=version, path=str(destination))
        ok, info, error = verify_installer(destination, version)
        _set(signature=info)
        if not ok:
            destination.unlink(missing_ok=True)
            _set(phase="failed", error=f"Installer verification failed: {error}")
            return
        _set(phase="installing")
        subprocess.run(
            [str(destination), "/S"],
            capture_output=True,
            text=True,
            timeout=900,
        )
        # The NSIS installer can exit before its unpacked files settle (and
        # some builds spawn a helper that finishes a few seconds later), so
        # poll the discovery scan briefly instead of checking once.
        exe = find_exe(state.load_settings().get("edge_node_path", ""))
        deadline = time.time() + 60
        while exe is None and time.time() < deadline:
            time.sleep(2)
            exe = find_exe("")
        if exe:
            state.save_settings({"edge_node_path": str(exe)})
            _set(phase="done", installed_path=str(exe), error="")
        else:
            _set(
                phase="manual",
                error=(
                    "Silent install finished but Theta Edge Node was not found. "
                    "Finish the installer window if it is open, then press Recheck install. "
                    "If it still is not found, restart Hermes so the plugin rescans the machine."
                ),
            )
            try:
                os.startfile(str(destination))  # type: ignore[attr-defined]
            except OSError:
                pass
    except Exception as exc:  # noqa: BLE001 - surfaced in the pane
        _set(phase="failed", error=str(exc))


def logs_dir() -> Path | None:
    override = os.environ.get("THETA_LOGS_DIR")
    if override:
        path = Path(override)
        return path if path.is_dir() else None
    appdata = Path(os.environ.get("APPDATA", ""))
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    profile = Path(os.environ.get("USERPROFILE", ""))
    candidates = [
        appdata / "Theta Edge Node" / "ThetaEdgeNode" / "logs",
        appdata / "Theta Edge Node" / "logs",
        local / "Theta Edge Node" / "logs",
        profile / ".edgelauncher" / "logs",
        # The 5.2.26 app writes its main log straight into Roaming\Theta Edge Node\log.log.
        appdata / "Theta Edge Node",
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return None


def _tail(path: Path, lines: int) -> str:
    with open(path, "rb") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        block = min(size, 128 * 1024)
        handle.seek(size - block)
        raw = handle.read()
    return raw.decode("utf-8", errors="replace")


def _main_log_file() -> Path | None:
    """The 5.2.26 app's own log.log, when present (the launcher/edgecore RPC logs
    are not written to a logs/ folder on this build)."""
    if os.environ.get("THETA_LOGS_DIR"):
        return None
    appdata = Path(os.environ.get("APPDATA", ""))
    for candidate in (
        appdata / "Theta Edge Node" / "log.log",
        appdata / "Theta Edge Node" / "ThetaEdgeNode" / "logs" / "launcher.log",
    ):
        if candidate.is_file():
            return candidate
    return None


def read_logs(lines: int = 200) -> dict[str, Any]:
    main = _main_log_file()
    if main is not None:
        text = _tail(main, lines)
        return {"path": str(main), "lines": text.splitlines()[-max(1, min(lines, 1000)):]}
    directory = logs_dir()
    if not directory:
        return {"path": "", "lines": []}
    files = [
        path
        for path in directory.rglob("*")
        if path.is_file()
        and path.suffix.lower() in {".log", ".txt"}
        and "Local Storage" not in path.parts
        and "Session Storage" not in path.parts
    ]
    if not files:
        return {"path": str(directory), "lines": []}
    newest = max(files, key=lambda path: path.stat().st_mtime)
    text = _tail(newest, lines)
    return {"path": str(newest), "lines": text.splitlines()[-max(1, min(lines, 1000)):]}


def downloads_dir() -> Path:
    return keystore.downloads_dir()


def startup_registered_value() -> str:
    """The HKCU Run entry for the node, if any ('ThetaEdgeNode')."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
            value, _kind = winreg.QueryValueEx(key, RUN_VALUE_NAME)
            return str(value or "")
    except OSError:
        return ""


def start_on_login_enabled() -> bool:
    return bool(startup_registered_value())


def set_start_on_login(enabled: bool, exe: Path | None = None) -> dict[str, Any]:
    """Add or remove the Windows login start entry (HKCU ...\\Run\\ThetaEdgeNode).

    Only the exact 'Theta Edge Node.exe' path is ever written. Returns
    {'ok': bool, 'enabled': bool, 'error': str}.
    """
    if not enabled:
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                try:
                    winreg.DeleteValue(key, RUN_VALUE_NAME)
                except FileNotFoundError:
                    pass
        except OSError as exc:
            return {"ok": False, "enabled": start_on_login_enabled(), "error": str(exc)}
        return {"ok": True, "enabled": False, "error": ""}
    target = exe if exe is not None else rescan()
    if target is None or not valid_override_path(str(target)):
        return {"ok": False, "enabled": start_on_login_enabled(), "error": "Theta Edge Node is not installed"}
    try:
        import winreg

        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, RUN_VALUE_NAME, 0, winreg.REG_SZ, f'"{target}"')
    except OSError as exc:
        return {"ok": False, "enabled": start_on_login_enabled(), "error": str(exc)}
    return {"ok": True, "enabled": start_on_login_enabled(), "error": ""}


try:
    _restore_progress()
except Exception:
    pass
