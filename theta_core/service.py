"""Uptime supervisor and TEC auto-sweep for the Theta Edge Node.

One daemon thread per plugin process. It keeps the node running while Hermes
is up (when keep_alive is on), resumes it once at Hermes launch when
auto_launch is on and it was running at last exit, and sweeps newly paid TFUEL
to the user's Theta EdgeCloud deposit address (when the sweep toggle is on and
a wallet password is saved in the Hermes vault). Every action is written to
runtime.json for the page; nothing here logs a password or a private key.
"""

from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timezone
from typing import Any

from . import chain, edge_rpc, installer, keystore, state, tx

TICK_SECONDS = 45
LAUNCH_BACKOFF_SECONDS = 60
SWEEP_BACKOFF_SECONDS = 180

_LOCK = threading.Lock()
_THREAD: threading.Thread | None = None
_STOP = threading.Event()
_LAST = {"launch_attempt": 0.0, "sweep_attempt": 0.0}
_RESUMED = False


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _edgecore_up() -> bool:
    try:
        edge_rpc.rpc(edge_rpc.EDGECORE_URL, "edgecore.GetVersion", timeout=1.5)
        return True
    except Exception:
        return False


def _record_service(event: str, **extra: Any) -> None:
    try:
        state.save_runtime({"last_service": {"at": _now(), "event": event, **extra}})
    except Exception:
        pass


def _record_sweep(payload: dict[str, Any]) -> None:
    try:
        state.save_runtime({"last_sweep": {"at": _now(), **payload}})
    except Exception:
        pass


def _record_heartbeat(actions: dict[str, Any] | None = None) -> None:
    try:
        state.save_runtime(
            {
                "supervisor": {
                    "pid": os.getpid(),
                    "at": _now(),
                    "tick": TICK_SECONDS,
                    "actions": actions or {},
                }
            }
        )
    except Exception:
        pass


def ensure_started() -> bool:
    """Start the supervisor thread once per process. Safe to call often."""
    global _THREAD
    with _LOCK:
        if _THREAD is not None and _THREAD.is_alive():
            return False
        _STOP.clear()
        _THREAD = threading.Thread(target=_loop, name="theta-edge-node-service", daemon=True)
        _THREAD.start()
        return True


def stop_supervisor() -> None:
    _STOP.set()


def supervisor_status() -> dict[str, Any]:
    """Liveness of the in-process supervisor, from its heartbeat."""
    runtime = state.load_runtime()
    raw_beat = runtime.get("supervisor")
    beat: dict[str, Any] = raw_beat if isinstance(raw_beat, dict) else {}
    at = str(beat.get("at") or "")
    alive = False
    if at:
        try:
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(at)).total_seconds()
            alive = age <= TICK_SECONDS * 3
        except ValueError:
            alive = False
    return {
        "alive": alive,
        "thread": bool(_THREAD is not None and _THREAD.is_alive()),
        "pid": beat.get("pid"),
        "at": at,
        "actions": beat.get("actions") or {},
    }


def _loop() -> None:
    global _RESUMED
    # Let Hermes finish booting before the first supervision pass.
    if _STOP.wait(5):
        return
    # "paused" is session-scoped: a stop pressed while Hermes was running must
    # not block the next session's Keep running / Resume settings.
    try:
        state.save_runtime({"paused": False})
    except Exception:
        pass
    _RESUMED = False
    while not _STOP.is_set():
        try:
            tick()
        except Exception:
            pass
        if _STOP.wait(TICK_SECONDS):
            break


def tick() -> dict[str, Any]:
    """One supervision pass. Returns the actions taken (used by tests)."""
    global _RESUMED
    settings = state.load_settings()
    runtime = state.load_runtime()
    paused = bool(runtime.get("paused"))
    actions: dict[str, Any] = {}

    # ---- node uptime -------------------------------------------------------
    exe = installer.find_exe(settings.get("edge_node_path", ""))
    if exe is None and settings.get("keep_alive"):
        exe = installer.rescan()
    alive = installer.node_process_running() or _edgecore_up()

    if exe is not None and alive:
        if paused or not settings.get("last_running"):
            state.save_settings({"last_running": True})
            if paused:
                state.save_runtime({"paused": False})
        actions["node"] = "running"
        _RESUMED = True

    if exe is not None and not alive:
        reason = ""
        if settings.get("keep_alive") and not paused:
            reason = "keep_alive"
        elif (
            not _RESUMED
            and settings.get("auto_launch")
            and settings.get("last_running")
            and not paused
        ):
            reason = "resume"
        if reason:
            if time.time() - _LAST["launch_attempt"] >= LAUNCH_BACKOFF_SECONDS:
                _LAST["launch_attempt"] = time.time()
                try:
                    installer.launch(exe)
                    state.save_settings({"last_running": True})
                    state.save_runtime({"paused": False})
                    _record_service("launched", exe=str(exe), reason=reason)
                    actions["node"] = "launched"
                except Exception as exc:  # noqa: BLE001
                    _record_service("launch_failed", error=str(exc), reason=reason)
                    actions["node"] = "launch_failed"
            else:
                actions["node"] = "backoff"
        else:
            actions["node"] = "stopped" if paused else "idle"
        _RESUMED = True

    # ---- auto sweep to Theta EdgeCloud ------------------------------------
    if settings.get("sweep_enabled") and settings.get("tec_receive_address"):
        if time.time() - _LAST["sweep_attempt"] >= SWEEP_BACKOFF_SECONDS:
            _LAST["sweep_attempt"] = time.time()
            try:
                actions["sweep"] = sweep_once(settings)
            except Exception as exc:  # noqa: BLE001
                _record_sweep({"status": "error", "error": str(exc)})
                actions["sweep"] = {"status": "error", "error": str(exc)}

    _record_heartbeat(actions)
    return actions


def _decrypt_wallet_password(address: str) -> bytes:
    path = keystore.latest_keystore()
    if path is None:
        raise keystore.KeystoreError("no Edge Node keystore found")
    password = keystore.vault_get_password(address)
    return keystore.decrypt_keystore(keystore.read_keystore(path), password)


def send_tfuel(from_vault: bool = True, to: str = "", amount_tfuel: float | str = 0) -> dict[str, Any]:
    """Sign and broadcast a TFUEL transfer from the node wallet.

    The password comes from the Hermes vault; if it is missing the wallet is
    locked and the caller gets a KeystoreError to show the user.
    """
    path = keystore.latest_keystore()
    if path is None:
        raise keystore.KeystoreError("no Edge Node keystore found")
    address = keystore.keystore_address(path)
    if from_vault:
        private_key = _decrypt_wallet_password(address)
    else:  # pragma: no cover - explicit test seam
        raise keystore.KeystoreError("wallet is locked")
    result = tx.send_tfuel(private_key, to, amount_tfuel)
    _record_sweep(
        {
            "status": "sent",
            "tx_hash": result["tx_hash"],
            "to": result["to"],
            "amount_tfuel": result["amount_tfuel"],
            "fee_tfuel": result["fee_tfuel"],
            "nonce": result["nonce"],
        }
    )
    return result


def sweep_once(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    """Send the node wallet's spendable TFUEL to the configured TEC address.

    Sends balance minus sweep_reserve_tfuel (kept for the next transaction
    fee) when the balance is at least sweep_min_tfuel. Below threshold it does
    nothing and records why.
    """
    settings = settings or state.load_settings()
    destination = tx.normalize_address(settings.get("tec_receive_address", ""))
    path = keystore.latest_keystore()
    if path is None:
        raise keystore.KeystoreError("no Edge Node keystore found")
    address = keystore.keystore_address(path)
    balance = chain.tfuel_balance(address)
    minimum = float(settings.get("sweep_min_tfuel") or 0)
    reserve = float(settings.get("sweep_reserve_tfuel") or 0)
    spendable = round(balance - reserve, 6)
    if balance < minimum or spendable <= 0:
        payload = {
            "status": "below_threshold",
            "balance_tfuel": balance,
            "min_tfuel": minimum,
            "reserve_tfuel": reserve,
            "to": destination,
        }
        _record_sweep(payload)
        return payload
    private_key = _decrypt_wallet_password(address)
    result = tx.send_tfuel(private_key, destination, spendable)
    payload = {
        "status": "sent",
        "tx_hash": result["tx_hash"],
        "from": address,
        "to": destination,
        "amount_tfuel": result["amount_tfuel"],
        "fee_tfuel": result["fee_tfuel"],
        "nonce": result["nonce"],
        "balance_before_tfuel": balance,
    }
    _record_sweep(payload)
    return payload
