"""Plugin-owned state under <hermes home>/plugin-data/theta-edge-node/."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

PLUGIN_ID = "theta-edge-node"
VERSION = "0.5.0"
DEFAULT_SETTINGS: dict[str, Any] = {
    # Resume the node when Hermes starts if it was running when Hermes last exited.
    "auto_launch": True,
    "last_running": False,
    "edge_node_path": "",
    # Uptime supervision: Hermes restarts the node when it is installed and not running.
    "keep_alive": True,
    # Start the node at Windows login (HKCU Run entry).
    "start_on_login": False,
    # Wallet automation. Off until the user turns it on.
    "sweep_enabled": False,
    "tec_receive_address": "",
    "sweep_min_tfuel": 1.0,
    "sweep_reserve_tfuel": 0.05,
    # Agent spending. Off by default; a per-transaction ceiling applies when on.
    "agent_spend_enabled": False,
    "agent_spend_max_tfuel": 1.0,
}

_LOCK = threading.RLock()


def _hermes_home() -> Path:
    env = os.environ.get("HERMES_HOME")
    if env:
        return Path(env)
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    if local:
        return local / "hermes"
    return Path.home() / ".hermes"


def data_dir() -> Path:
    override = os.environ.get("THETA_PLUGIN_DATA_DIR")
    if override:
        root = Path(override)
        root.mkdir(parents=True, exist_ok=True)
        return root
    try:
        from plugins.plugin_storage import plugin_data_dir

        return plugin_data_dir(PLUGIN_ID)
    except Exception:
        # Outside the Hermes package (unit tests, a standalone probe) the
        # storage helper is not importable. Fall back to the same location the
        # helper resolves: <hermes home>/plugin-data/<plugin id>/.
        root = _hermes_home() / "plugin-data" / PLUGIN_ID
        root.mkdir(parents=True, exist_ok=True)
        return root


def _read(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(temporary, path)


def load_settings() -> dict[str, Any]:
    with _LOCK:
        stored = _read(data_dir() / "settings.json", {})
    result = dict(DEFAULT_SETTINGS)
    if isinstance(stored, dict):
        result.update({key: stored[key] for key in DEFAULT_SETTINGS if key in stored})
    return result


def save_settings(patch: dict[str, Any]) -> dict[str, Any]:
    with _LOCK:
        current = load_settings()
        current.update({key: patch[key] for key in DEFAULT_SETTINGS if key in patch})
        _write(data_dir() / "settings.json", current)
    return current


def load_runtime() -> dict[str, Any]:
    """Small runtime record the page reads: last service event and last sweep."""
    with _LOCK:
        stored = _read(data_dir() / "runtime.json", {})
    if not isinstance(stored, dict):
        stored = {}
    return stored


def save_runtime(patch: dict[str, Any]) -> dict[str, Any]:
    with _LOCK:
        current = load_runtime()
        current.update(patch)
        _write(data_dir() / "runtime.json", current)
    return current
