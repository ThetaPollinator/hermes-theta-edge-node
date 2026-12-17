"""REST namespace for theta-edge-node, mounted at /api/plugins/theta-edge-node/.

Imported by path by the gateway, so shared modules are loaded through sys.path.
No secret is ever logged here.
"""

from __future__ import annotations

import asyncio
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from theta_core import chain, diagnostics, edge_rpc, installer, keystore, service, state, tx  # noqa: E402

router = APIRouter()
LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}
_EXPORT_LOCK = threading.Lock()
_EXPORT_FAILURES = {"count": 0, "until": 0.0}
_BOOL_SETTINGS = ("auto_launch", "keep_alive", "start_on_login", "sweep_enabled", "agent_spend_enabled")
_NUMBER_SETTINGS = ("sweep_min_tfuel", "sweep_reserve_tfuel", "agent_spend_max_tfuel")


def _schedule_service_start() -> None:
    """Start the uptime supervisor when the gateway imports this API.

    Hermes mounts plugin_api.py at web-server startup, so this runs on every
    Hermes launch even before the Theta page is opened. The short delay keeps
    boot fast and lets a short-lived validation process (plugins doctor) exit
    without starting anything.
    """
    if os.environ.get("THETA_DISABLE_SUPERVISOR"):
        return

    def _boot() -> None:
        time.sleep(4)
        try:
            service.ensure_started()
        except Exception:
            pass

    threading.Thread(target=_boot, name="theta-edge-node-boot", daemon=True).start()


_schedule_service_start()


def _client_is_local(request: Request) -> bool:
    host = getattr(request.client, "host", "") if request.client else ""
    return host in LOCAL_HOSTS


def _error(message: str, status_code: int = 400) -> JSONResponse:
    return JSONResponse({"ok": False, "error": message}, status_code=status_code)


def _wallet_address() -> tuple[str, str]:
    path = keystore.latest_keystore()
    if not path:
        return "", ""
    try:
        return keystore.keystore_address(path), str(path)
    except keystore.KeystoreError:
        return "", str(path)


def _maybe_start_service() -> None:
    if os.environ.get("THETA_DISABLE_SUPERVISOR"):
        return
    try:
        service.ensure_started()
    except Exception:
        pass


def _throttled() -> bool:
    with _EXPORT_LOCK:
        return _EXPORT_FAILURES["until"] > time.time()


def _record_failure() -> None:
    with _EXPORT_LOCK:
        _EXPORT_FAILURES["count"] += 1
        if _EXPORT_FAILURES["count"] >= 5:
            _EXPORT_FAILURES["count"] = 0
            _EXPORT_FAILURES["until"] = time.time() + 60


def _clear_failures() -> None:
    with _EXPORT_LOCK:
        _EXPORT_FAILURES["count"] = 0
        _EXPORT_FAILURES["until"] = 0.0


@router.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "plugin": "theta-edge-node", "version": state.VERSION}


@router.get("/node/status")
def node_status() -> dict[str, Any]:
    _maybe_start_service()
    settings = state.load_settings()
    override = settings.get("edge_node_path", "")
    exe = installer.find_exe(override)
    if exe is None:
        exe = installer.find_exe("")
        if exe is not None:
            state.save_settings({"edge_node_path": str(exe)})
            settings = state.load_settings()
    wallet_address, wallet_path = _wallet_address()
    if wallet_address and keystore.stored_keystore() is None:
        # First time the node's wallet is seen: keep the plugin's own secure
        # backup without waiting for the user to press the button.
        try:
            keystore.store_keystore()
        except keystore.KeystoreError:
            pass
    status = edge_rpc.node_status(
        app_version=installer.file_version(exe),
        address=wallet_address,
    )
    vault = keystore.vault_status(wallet_address)
    status.update(
        {
            "installed": bool(exe),
            "exe_path": str(exe) if exe else "",
            "process_running": installer.node_process_running(),
            "keystore_path": wallet_path,
            "wallet_address": wallet_address,
            "wallet_unlocked": bool(vault.get("unlocked")),
            "settings": settings,
            "startup_value": installer.startup_registered_value(),
            "runtime": state.load_runtime(),
            "supervisor": service.supervisor_status(),
        }
    )
    return status


@router.post("/node/install")
def node_install() -> dict[str, Any]:
    phase = installer.progress().get("phase")
    if phase in {"downloading", "verifying", "installing"}:
        return {"started": False, "reason": "install already running"}
    threading.Thread(target=installer.download_and_install, daemon=True).start()
    return {"started": True}


@router.post("/node/update")
def node_update() -> dict[str, Any]:
    return node_install()


@router.get("/node/install/status")
def node_install_status() -> dict[str, Any]:
    return installer.progress()


@router.post("/node/recheck")
def node_recheck() -> Any:
    """Rescan the machine for an installed Edge Node and enable it if found."""
    exe = installer.rescan()
    if exe is not None:
        installer.confirm_installed(exe)
        return {"ok": True, "installed": True, "exe_path": str(exe), "wallet_address": _wallet_address()[0]}
    return {
        "ok": False,
        "installed": False,
        "exe_path": "",
        "error": (
            "Theta Edge Node was not found in the usual install folders or the registry. "
            "If the installer window is open, finish it and press Recheck install. "
            "Otherwise restart Hermes and the plugin will rescan at startup."
        ),
    }


@router.post("/node/launch")
def node_launch() -> Any:
    exe = installer.find_exe(state.load_settings().get("edge_node_path", "")) or installer.rescan()
    if not exe:
        return _error("Theta Edge Node is not installed", 409)
    try:
        state.save_runtime({"paused": False})
        installer.launch(exe)
    except ValueError as exc:
        return _error(str(exc), 409)
    state.save_settings({"last_running": True})
    return {"ok": True, "exe_path": str(exe)}


@router.post("/node/stop")
def node_stop() -> dict[str, Any]:
    installer.stop()
    state.save_runtime({"paused": True})
    state.save_settings({"last_running": False})
    return {"ok": True}


@router.get("/node/logs")
def node_logs(lines: int = 200) -> dict[str, Any]:
    return installer.read_logs(lines)


@router.get("/diagnostics")
def get_diagnostics() -> dict[str, Any]:
    return diagnostics.collect()


@router.get("/service/status")
def service_status() -> dict[str, Any]:
    _maybe_start_service()
    settings = state.load_settings()
    exe = installer.find_exe(settings.get("edge_node_path", ""))
    if exe is None:
        exe = installer.find_exe("")
    return {
        "installed": bool(exe),
        "exe_path": str(exe) if exe else "",
        "running": service._edgecore_up(),
        "process_running": installer.node_process_running(),
        "keep_alive": bool(settings.get("keep_alive")),
        "start_on_login": bool(settings.get("start_on_login")),
        "startup_value": installer.startup_registered_value(),
        "auto_launch": bool(settings.get("auto_launch")),
        "paused": bool(state.load_runtime().get("paused")),
        "supervisor": service.supervisor_status(),
        "last_service": state.load_runtime().get("last_service"),
        "last_sweep": state.load_runtime().get("last_sweep"),
    }


@router.post("/service/tick")
def service_tick() -> dict[str, Any]:
    """Run one supervision pass now (used by tests and by the page's refresh)."""
    return {"ok": True, "actions": service.tick()}


@router.get("/wallet")
def get_wallet() -> dict[str, Any]:
    address, path = _wallet_address()
    stored_path = keystore.stored_keystore()
    stored_resolved = keystore.stored_dir().resolve()
    source = ""
    if path:
        try:
            source = "stored" if Path(path).resolve().parent == stored_resolved else "node"
        except OSError:
            source = ""
    vault = keystore.vault_status(address)
    settings = state.load_settings()
    runtime = state.load_runtime()
    return {
        "exists": bool(address),
        "address": address,
        "keystore_path": path,
        "keystore_source": source,
        "stored_path": str(stored_path) if stored_path else "",
        "keystore_dir": str(keystore.keystore_dir()),
        "downloads_dir": str(keystore.downloads_dir()),
        "unlocked": bool(vault.get("unlocked")),
        "vault": vault,
        "sweep": {
            "enabled": bool(settings.get("sweep_enabled")),
            "tec_receive_address": settings.get("tec_receive_address", ""),
            "min_tfuel": settings.get("sweep_min_tfuel"),
            "reserve_tfuel": settings.get("sweep_reserve_tfuel"),
        },
        "agent": {
            "enabled": bool(settings.get("agent_spend_enabled")),
            "max_tfuel": settings.get("agent_spend_max_tfuel"),
        },
        "last_sweep": runtime.get("last_sweep"),
    }


@router.get("/wallet/balances")
def wallet_balances() -> Any:
    address, _path = _wallet_address()
    if not address:
        return {"exists": False}
    try:
        value = chain.wallet_value(address)
    except Exception as exc:  # noqa: BLE001 - network failure is a pane state
        return _error(f"balance lookup failed: {exc}", 502)
    pending = 0.0
    try:
        pending = float(edge_rpc.rewards_summary(address=address).get("pending_tfuel", 0.0))
    except Exception:  # noqa: BLE001 - pending rewards are optional next to the liquid balance
        pending = 0.0
    return {
        "exists": True,
        **value,
        "pending_tfuel": round(pending, 6),
        "total_tfuel": round(float(value.get("tfuel", 0.0)) + pending, 6),
    }


@router.post("/wallet/import-keystore")
def import_keystore() -> Any:
    """Copy the node keystore into plugin data (user-only ACL) as a local backup."""
    try:
        result = keystore.store_keystore()
    except keystore.KeystoreError as exc:
        return _error(str(exc), 404)
    return {"ok": True, **result}


@router.post("/wallet/unlock")
async def wallet_unlock(request: Request) -> Any:
    """Verify the node password, back up the keystore, and save the login in the Hermes vault."""
    if not _client_is_local(request):
        return _error("wallet login is available only from a local desktop connection", 403)
    if _throttled():
        return _error("too many failed attempts; wait a minute", 429)
    body = await request.json()
    password = str(body.get("password") or "")
    path = keystore.latest_keystore()
    if not path:
        return _error("no Edge Node keystore found yet. Install and launch the node first.", 404)
    try:
        private_key = keystore.decrypt_keystore(keystore.read_keystore(path), password)
    except keystore.KeystoreError:
        await asyncio.sleep(0.4)
        _record_failure()
        return _error("wrong password or corrupt keystore", 400)
    _clear_failures()
    address = keystore.private_key_to_address(private_key)
    stored_error = ""
    try:
        keystore.store_keystore(path)
    except keystore.KeystoreError as exc:
        stored_error = str(exc)
    try:
        saved = keystore.vault_save_password(address, password)
    except keystore.KeystoreError as exc:
        return _error(f"password verified but could not be saved in the Hermes vault: {exc}", 500)
    return {
        "ok": True,
        "address": address,
        "vault": saved,
        "unlocked": True,
        "keystore_backed_up": not stored_error,
        "backup_error": stored_error,
        "keystore_path": str(path),
    }


@router.post("/wallet/forget-password")
async def wallet_forget_password(request: Request) -> Any:
    if not _client_is_local(request):
        return _error("wallet login is available only from a local desktop connection", 403)
    address, _path = _wallet_address()
    if not address:
        return _error("no Edge Node wallet found", 404)
    try:
        removed = keystore.vault_forget_password(address)
    except keystore.KeystoreError as exc:
        return _error(str(exc), 500)
    return {"ok": True, "removed": removed, "unlocked": False}


@router.post("/wallet/sweep-now")
def wallet_sweep_now() -> Any:
    settings = state.load_settings()
    if not settings.get("tec_receive_address"):
        return _error("Add your Theta EdgeCloud TFUEL deposit address first.", 409)
    if not keystore.vault_status(_wallet_address()[0]).get("unlocked"):
        return _error("Wallet locked: sign in with the node password once to save it in the Hermes vault.", 409)
    try:
        result = service.sweep_once(settings)
    except keystore.KeystoreError as exc:
        return _error(str(exc), 409)
    except tx.TxError as exc:
        return _error(f"sweep failed: {exc}", 502)
    except Exception as exc:  # noqa: BLE001 - network failure is a pane state
        return _error(f"sweep failed: {exc}", 502)
    return {"ok": True, **result}


@router.post("/wallet/verify-export")
def verify_export() -> dict[str, Any]:
    exported = keystore.scan_downloads()
    node_address, _path = _wallet_address()
    if not exported:
        return {"found": False, "matches_node_wallet": False, "node_address": node_address}
    return {
        "found": True,
        **exported,
        "node_address": node_address,
        "matches_node_wallet": bool(node_address)
        and exported["address"].lower() == node_address.lower(),
    }


@router.post("/wallet/export")
async def export_wallet(request: Request) -> Any:
    if not _client_is_local(request):
        return _error("private-key export is available only from a local desktop connection", 403)
    if _throttled():
        return _error("too many failed attempts; wait a minute", 429)
    body = await request.json()
    password = str(body.get("password") or "")
    path = keystore.latest_keystore()
    if not path:
        return _error("no Edge Node keystore found", 404)
    try:
        private_key = keystore.decrypt_keystore(keystore.read_keystore(path), password)
    except keystore.KeystoreError:
        await asyncio.sleep(0.4)
        _record_failure()
        return _error("wrong password or corrupt keystore", 400)
    _clear_failures()
    return {
        "ok": True,
        "private_key": "0x" + private_key.hex(),
        "address": keystore.private_key_to_address(private_key),
        "keystore_path": str(path),
    }


@router.get("/settings")
def get_settings() -> dict[str, Any]:
    settings = state.load_settings()
    # The Windows Run entry is the source of truth for Start at Windows login.
    registered = installer.start_on_login_enabled()
    if bool(settings.get("start_on_login")) != registered:
        settings = state.save_settings({"start_on_login": registered})
    return settings


def _validate_settings(body: dict[str, Any]) -> tuple[dict[str, Any], str]:
    clean: dict[str, Any] = {}
    for key in _BOOL_SETTINGS:
        if key in body:
            clean[key] = bool(body[key])
    if "edge_node_path" in body:
        value = str(body.get("edge_node_path") or "")
        if value and not installer.valid_override_path(value):
            return {}, "edge_node_path must point to Theta Edge Node.exe"
        clean["edge_node_path"] = value
    if "tec_receive_address" in body:
        value = str(body.get("tec_receive_address") or "").strip()
        if value:
            try:
                value = tx.normalize_address(value)
            except tx.TxError as exc:
                return {}, f"TEC receive address: {exc}"
        clean["tec_receive_address"] = value
    for key in _NUMBER_SETTINGS:
        if key in body:
            try:
                number = float(body[key])
            except (TypeError, ValueError):
                return {}, f"{key} must be a number"
            if number < 0:
                return {}, f"{key} cannot be negative"
            clean[key] = number
    if "agent_spend_max_tfuel" in clean and clean["agent_spend_max_tfuel"] <= 0:
        return {}, "agent_spend_max_tfuel must be greater than zero"
    return clean, ""


@router.post("/settings")
async def set_settings(request: Request) -> Any:
    body = await request.json()
    if not isinstance(body, dict):
        return _error("settings body must be an object")
    clean, problem = _validate_settings(body)
    if problem:
        return _error(problem)
    if "start_on_login" in clean:
        result = installer.set_start_on_login(bool(clean["start_on_login"]))
        if not result.get("ok"):
            return _error(str(result.get("error") or "could not update Windows startup"), 409)
        clean["start_on_login"] = bool(result.get("enabled"))
    saved = state.save_settings(clean)
    if "keep_alive" in clean:
        _maybe_start_service()
    return {**saved, "startup_value": installer.startup_registered_value()}
