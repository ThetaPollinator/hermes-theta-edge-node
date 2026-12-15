"""Handlers for the agent half. Never returns a private key or wallet password."""

from __future__ import annotations

import json
from typing import Any

from .theta_core import chain, edge_rpc, installer, keystore, service, state, tx


def _wallet() -> dict[str, Any] | None:
    path = keystore.latest_keystore()
    if not path:
        return None
    try:
        return {"address": keystore.keystore_address(path), "path": str(path)}
    except keystore.KeystoreError:
        return None


def _json(payload: Any) -> str:
    return json.dumps(payload, indent=2)


def theta_node_status(args: dict[str, Any] | None = None, **kwargs: Any) -> str:
    status = edge_rpc.node_status()
    settings = state.load_settings()
    exe = installer.find_exe(settings.get("edge_node_path", ""))
    status["installed"] = bool(exe)
    status["exe_path"] = str(exe) if exe else ""
    status["process_running"] = installer.node_process_running()
    status["keep_alive"] = bool(settings.get("keep_alive"))
    status["start_on_login"] = bool(settings.get("start_on_login"))
    status["startup_value"] = installer.startup_registered_value()
    status["last_service"] = state.load_runtime().get("last_service")
    wallet = _wallet()
    if wallet:
        try:
            prices = chain.tfuel_usd()
            balance = chain.tfuel_balance(wallet["address"])
            vault = keystore.vault_status(wallet["address"])
            status["wallet"] = {
                "address": wallet["address"],
                "tfuel": balance,
                "total_usd": balance * prices,
                "unlocked": bool(vault.get("unlocked")),
            }
        except Exception as exc:  # noqa: BLE001
            status["wallet"] = {"address": wallet["address"], "error": str(exc)}
    return _json(status)


def theta_wallet_address(args: dict[str, Any] | None = None, **kwargs: Any) -> str:
    wallet = _wallet()
    if not wallet:
        return _json({"exists": False})
    result: dict[str, Any] = {"exists": True, "address": wallet["address"]}
    vault = keystore.vault_status(wallet["address"])
    result["unlocked"] = bool(vault.get("unlocked"))
    try:
        result["tfuel"] = chain.tfuel_balance(wallet["address"])
    except Exception as exc:  # noqa: BLE001
        result["error"] = str(exc)
    return _json(result)


def theta_node_control(args: dict[str, Any] | None = None, **kwargs: Any) -> str:
    action = str((args or {}).get("action") or "status").strip().lower()
    settings = state.load_settings()
    if action == "status":
        exe = installer.find_exe(settings.get("edge_node_path", ""))
        return _json(
            {
                "installed": bool(exe),
                "exe_path": str(exe) if exe else "",
                "running": bool(edge_rpc.node_status().get("running")),
                "process_running": installer.node_process_running(),
                "keep_alive": bool(settings.get("keep_alive")),
                "start_on_login": bool(settings.get("start_on_login")),
            }
        )
    if action == "recheck":
        exe = installer.rescan()
        if exe is not None:
            installer.confirm_installed(exe)
            service.ensure_started()
        return _json({"ok": bool(exe), "installed": bool(exe), "exe_path": str(exe) if exe else ""})
    if action == "install":
        phase = installer.progress().get("phase")
        if phase in {"downloading", "verifying", "installing"}:
            return _json({"ok": False, "reason": "install already running", "phase": phase})
        import threading

        threading.Thread(target=installer.download_and_install, daemon=True).start()
        return _json({"ok": True, "started": True})
    if action == "start":
        exe = installer.find_exe(settings.get("edge_node_path", "")) or installer.rescan()
        if not exe:
            return _json({"ok": False, "error": "Theta Edge Node is not installed"})
        installer.launch(exe)
        state.save_settings({"last_running": True})
        return _json({"ok": True, "exe_path": str(exe)})
    if action == "stop":
        installer.stop()
        state.save_settings({"last_running": False})
        return _json({"ok": True})
    return _json({"ok": False, "error": f"unknown action {action!r}"})


def theta_wallet_send(args: dict[str, Any] | None = None, **kwargs: Any) -> str:
    body = args or {}
    settings = state.load_settings()
    if not settings.get("agent_spend_enabled"):
        return _json(
            {"ok": False, "error": "agent spending is off; the user can enable it in the Theta Edge Node Wallet tab"}
        )
    wallet = _wallet()
    if not wallet:
        return _json({"ok": False, "error": "no Edge Node wallet found"})
    if not keystore.vault_status(wallet["address"]).get("unlocked"):
        return _json({"ok": False, "error": "wallet is locked; the user must sign in once in the Wallet tab"})
    try:
        destination = tx.normalize_address(str(body.get("to") or ""))
        amount = float(str(body.get("amount_tfuel")))
    except (tx.TxError, TypeError, ValueError) as exc:
        return _json({"ok": False, "error": str(exc)})
    ceiling = float(settings.get("agent_spend_max_tfuel") or 0)
    if amount <= 0:
        return _json({"ok": False, "error": "amount_tfuel must be greater than zero"})
    if amount > ceiling:
        return _json(
            {"ok": False, "error": f"amount_tfuel {amount} exceeds the agent spending ceiling of {ceiling} TFUEL"}
        )
    try:
        result = service.send_tfuel(from_vault=True, to=destination, amount_tfuel=amount)
    except (keystore.KeystoreError, tx.TxError) as exc:
        return _json({"ok": False, "error": str(exc)})
    except Exception as exc:  # noqa: BLE001 - network failure is reported, not hidden
        return _json({"ok": False, "error": f"send failed: {exc}"})
    result["reason"] = str(body.get("reason") or "")
    state.save_runtime({"last_agent_send": result})
    return _json(result)


def theta_tec_sweep(args: dict[str, Any] | None = None, **kwargs: Any) -> str:
    body = args or {}
    action = str(body.get("action") or "status").strip().lower()
    settings = state.load_settings()
    runtime = state.load_runtime()
    if action == "status":
        return _json(
            {
                "enabled": bool(settings.get("sweep_enabled")),
                "tec_receive_address": settings.get("tec_receive_address", ""),
                "min_tfuel": settings.get("sweep_min_tfuel"),
                "reserve_tfuel": settings.get("sweep_reserve_tfuel"),
                "last_sweep": runtime.get("last_sweep"),
            }
        )
    if action == "configure":
        patch: dict[str, Any] = {}
        if "tec_receive_address" in body:
            try:
                patch["tec_receive_address"] = tx.normalize_address(str(body.get("tec_receive_address") or ""))
            except tx.TxError as exc:
                return _json({"ok": False, "error": str(exc)})
        if "enabled" in body:
            patch["sweep_enabled"] = bool(body.get("enabled"))
        if "min_tfuel" in body:
            patch["sweep_min_tfuel"] = max(0.0, float(body.get("min_tfuel") or 0))
        if "reserve_tfuel" in body:
            patch["sweep_reserve_tfuel"] = max(0.0, float(body.get("reserve_tfuel") or 0))
        saved = state.save_settings(patch)
        return _json(
            {
                "ok": True,
                "enabled": bool(saved.get("sweep_enabled")),
                "tec_receive_address": saved.get("tec_receive_address", ""),
                "min_tfuel": saved.get("sweep_min_tfuel"),
                "reserve_tfuel": saved.get("sweep_reserve_tfuel"),
            }
        )
    if action == "sweep_now":
        if not settings.get("tec_receive_address"):
            return _json({"ok": False, "error": "no TEC receive address configured"})
        try:
            result = service.sweep_once(settings)
        except (keystore.KeystoreError, tx.TxError) as exc:
            return _json({"ok": False, "error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            return _json({"ok": False, "error": f"sweep failed: {exc}"})
        return _json({"ok": True, **result})
    return _json({"ok": False, "error": f"unknown action {action!r}"})
