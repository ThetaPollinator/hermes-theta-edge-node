"""Handlers for the agent half. Never returns a private key or wallet password."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .theta_core import chain, edge_rpc, installer, keystore, service, state, tx


def _wallet() -> dict[str, Any] | None:
    path = keystore.latest_keystore()
    if not path:
        return None
    try:
        address = keystore.keystore_address(path)
    except keystore.KeystoreError:
        return None
    stored_resolved = keystore.stored_dir().resolve()
    source = ""
    try:
        source = "stored" if Path(path).resolve().parent == stored_resolved else "node"
    except OSError:
        source = ""
    stored = keystore.stored_keystore()
    return {
        "address": address,
        "path": str(path),
        "keystore_source": source,
        "stored_path": str(stored) if stored else "",
        "keystore_dir": str(keystore.keystore_dir()),
    }


def _json(payload: Any) -> str:
    return json.dumps(payload, indent=2)


def theta_node_status(args: dict[str, Any] | None = None, **kwargs: Any) -> str:
    settings = state.load_settings()
    exe = installer.find_exe(settings.get("edge_node_path", ""))
    wallet = _wallet()
    status = edge_rpc.node_status(
        app_version=installer.file_version(exe),
        address=(wallet or {}).get("address", ""),
    )
    status["installed"] = bool(exe)
    status["exe_path"] = str(exe) if exe else ""
    status["process_running"] = installer.node_process_running()
    status["keep_alive"] = bool(settings.get("keep_alive"))
    status["start_on_login"] = bool(settings.get("start_on_login"))
    status["startup_value"] = installer.startup_registered_value()
    status["auto_launch"] = bool(settings.get("auto_launch"))
    status["supervisor"] = service.supervisor_status()
    runtime = state.load_runtime()
    status["last_service"] = runtime.get("last_service")
    status["paused"] = bool(runtime.get("paused"))
    if wallet:
        try:
            prices = chain.tfuel_usd()
            balance = chain.tfuel_balance(wallet["address"])
            vault = keystore.vault_status(wallet["address"])
            rewards = status.get("rewards") or {}
            status["wallet"] = {
                "address": wallet["address"],
                "tfuel": balance,
                "pending_rewards_tfuel": rewards.get("pending_tfuel", 0.0),
                "total_usd": balance * prices,
                "unlocked": bool(vault.get("unlocked")),
                "keystore_source": wallet["keystore_source"],
                "keystore_path": wallet["path"],
                "keystore_backup": wallet["stored_path"],
            }
        except Exception as exc:  # noqa: BLE001
            status["wallet"] = {"address": wallet["address"], "error": str(exc)}
    return _json(status)


def theta_wallet_address(args: dict[str, Any] | None = None, **kwargs: Any) -> str:
    wallet = _wallet()
    if not wallet:
        return _json(
            {
                "exists": False,
                "keystore_dir": str(keystore.keystore_dir()),
                "hint": "The Edge Node creates its wallet on first launch. Launch the node, wait for the keystore, then call this tool again.",
            }
        )
    result: dict[str, Any] = {
        "exists": True,
        "address": wallet["address"],
        "keystore_path": wallet["path"],
        "keystore_source": wallet["keystore_source"],
        "keystore_backup": wallet["stored_path"],
    }
    vault = keystore.vault_status(wallet["address"])
    result["unlocked"] = bool(vault.get("unlocked"))
    try:
        result["tfuel"] = chain.tfuel_balance(wallet["address"])
    except Exception as exc:  # noqa: BLE001
        result["error"] = str(exc)
    try:
        rewards = edge_rpc.rewards_summary(address=wallet["address"])
        result["pending_rewards_tfuel"] = rewards.get("pending_tfuel", 0.0)
        result["recent_rewards_tfuel"] = rewards.get("recent_tfuel", 0.0)
    except Exception:  # noqa: BLE001 - rewards are optional metadata
        pass
    if not result["unlocked"]:
        result["unlock_required"] = (
            "The wallet password is not in the Hermes vault. Ask the user to open the Theta Edge Node page, "
            "Wallet tab, and enter the node wallet password once; never ask for the password in chat."
        )
    return _json(result)


def theta_node_control(args: dict[str, Any] | None = None, **kwargs: Any) -> str:
    action = str((args or {}).get("action") or "status").strip().lower()
    settings = state.load_settings()
    if action == "status":
        exe = installer.find_exe(settings.get("edge_node_path", ""))
        wallet = _wallet()
        return _json(
            {
                "installed": bool(exe),
                "exe_path": str(exe) if exe else "",
                "running": bool(edge_rpc.node_status(address=(wallet or {}).get("address", "")).get("running")),
                "process_running": installer.node_process_running(),
                "keep_alive": bool(settings.get("keep_alive")),
                "start_on_login": bool(settings.get("start_on_login")),
                "startup_value": installer.startup_registered_value(),
                "auto_launch": bool(settings.get("auto_launch")),
                "paused": bool(state.load_runtime().get("paused")),
                "supervisor": service.supervisor_status(),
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
        state.save_runtime({"paused": False})
        installer.launch(exe)
        state.save_settings({"last_running": True})
        return _json({"ok": True, "exe_path": str(exe)})
    if action == "stop":
        state.save_runtime({"paused": True})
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
