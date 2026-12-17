"""Local Theta Edge Node RPC client. Read-only; never signs anything.

The 5.2.x desktop app exposes several local JSON-RPC services:

- 127.0.0.1:15888  edgelauncher   (legacy; GetPastJobs blocks on remote calls)
- 127.0.0.1:17888  edgecore       (version, status, peers, node summary)
- 127.0.0.1:17935  edgeencoder    (TVA video encoding: pending_tfuel, recent_jobs)
- 127.0.0.1:17936  edgerenderer   (Blender render: pending_balances, past_jobs)

The app itself reads past jobs and pending rewards from the worker RPCs and a
few public Theta endpoints (modelsvc.lavita.ai, fedml-reward-svc). Those remote
reads are best-effort here: a remote timeout never marks the node offline.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any

LAUNCHER_URL = "http://127.0.0.1:15888/rpc"
EDGECORE_URL = "http://127.0.0.1:17888/rpc"
ENCODER_URL = "http://127.0.0.1:17935/rpc"
RENDERER_URL = "http://127.0.0.1:17936/rpc"

LAVITA_JOBS_URL = "https://modelsvc.lavita.ai/past_jobs"
LAVITA_PENDING_URL = "https://modelsvc.lavita.ai/pending_rewards"
FEDML_LOCAL_URL = "http://127.0.0.1:40800/fedml/api/v2/historyJobStatus"
FEDML_PENDING_URL = "https://fedml-reward-svc.thetatoken.org/pending_rewards"

USER_AGENT = "hermes-theta-edge-node/0.5"
REMOTE_TIMEOUT = 1.2
REMOTE_FAIL_BACKOFF = 600.0
REMOTE_CACHE_TTL = 300.0
SYNC_MAX_LAG_BLOCKS = 10
SYNC_MAX_AGE_SECONDS = 120
_CACHE: dict[str, Any] = {"at": 0.0, "key": "", "data": None}
_REMOTE_FAIL: dict[str, float] = {}
_REMOTE_CACHE: dict[str, dict[str, Any]] = {}


class EdgeRpcError(RuntimeError):
    """The local node did not answer, or answered with an error."""


def rpc(url: str, method: str, params: list[Any] | None = None, timeout: float = 2.5) -> Any:
    body = json.dumps(
        {"jsonrpc": "2.0", "method": method, "params": params or [], "id": 1}
    ).encode("utf-8")
    request = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json", "User-Agent": USER_AGENT}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise EdgeRpcError(f"{method}: {exc}") from exc
    if not isinstance(payload, dict):
        raise EdgeRpcError(f"{method}: invalid JSON-RPC response")
    if payload.get("error"):
        error = payload["error"]
        message = error.get("message") if isinstance(error, dict) else str(error)
        raise EdgeRpcError(f"{method}: {message}")
    return payload.get("result")


def _http_json(url: str, payload: dict[str, Any] | None, label: str, timeout: float = REMOTE_TIMEOUT) -> Any:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise EdgeRpcError(f"{label}: {exc}") from exc


def _version_text(result: Any) -> str:
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        for key in ("version", "Version"):
            value = result.get(key)
            if isinstance(value, str):
                return value
    return ""


def _bool_field(result: Any, keys: tuple[str, ...]) -> bool | None:
    if not isinstance(result, dict):
        return None
    for key in keys:
        if key in result:
            return bool(result[key])
    return None


def _int_field(result: Any, keys: tuple[str, ...]) -> int | None:
    if not isinstance(result, dict):
        return None
    for key in keys:
        try:
            return int(result[key])
        except (KeyError, TypeError, ValueError):
            continue
    return None


def _peer_count(result: Any) -> int | None:
    """GetPeers answers {"peers": [...]} on 5.2.26; older builds answer [...]."""
    if isinstance(result, list):
        return len(result)
    if isinstance(result, dict):
        for key in ("peers", "Peers"):
            value = result.get(key)
            if isinstance(value, list):
                return len(value)
            if isinstance(value, (int, float)):
                return int(value)
    return None


def _float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _wei_to_tfuel(value: Any) -> float:
    text = str(value or "").strip()
    if not text:
        return 0.0
    try:
        if text.lower().startswith("0x"):
            return int(text, 16) / 1e18
        if "." in text:
            return float(text)
        number = int(text)
    except (TypeError, ValueError):
        return 0.0
    # Worker RPCs report integer strings in wei; small integers are plain TFUEL.
    return number / 1e18 if abs(number) >= 10**12 else float(number)


def _job_date(value: Any) -> str:
    """Accept ISO timestamps, unix milliseconds, or unix seconds; return YYYY-MM-DD."""
    if value is None or value == "":
        return ""
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return ""
        try:
            cleaned = text.replace("Z", "+00:00")
            return datetime.fromisoformat(cleaned).astimezone(timezone.utc).strftime("%Y-%m-%d")
        except ValueError:
            pass
        try:
            value = float(text)
        except ValueError:
            return ""
    try:
        stamp = float(value)
    except (TypeError, ValueError):
        return ""
    if stamp > 1e12:
        stamp /= 1000.0
    try:
        return datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError):
        return ""


def summary() -> str:
    result = rpc(EDGECORE_URL, "edgecore.GetEdgeNodeSummary")
    if isinstance(result, dict):
        for key in ("Summary", "summary"):
            value = result.get(key)
            if isinstance(value, str) and value.startswith("0x"):
                return value
    return ""


def _holder_address(raw_summary: str) -> str:
    """The summary blob starts with the node holder address (20 bytes hex)."""
    text = (raw_summary or "").strip()
    if len(text) >= 42 and text.lower().startswith("0x"):
        return text[:42]
    return text


def _encoder_snapshot() -> dict[str, Any]:
    result = rpc(ENCODER_URL, "edgeencoder.GetTVAStatus", timeout=2.0)
    if not isinstance(result, dict):
        return {"pending_tfuel": 0.0, "recent_jobs": [], "status": "", "encoder_state": ""}
    jobs = result.get("recent_jobs")
    return {
        "status": str(result.get("status") or ""),
        "encoder_state": str(result.get("encoder_state") or ""),
        "pending_tfuel": _float(result.get("pending_tfuel")),
        "recent_jobs": [row for row in jobs if isinstance(row, dict)] if isinstance(jobs, list) else [],
    }


def _renderer_snapshot() -> dict[str, Any]:
    result = rpc(RENDERER_URL, "edgerenderer.GetStatus", [{"force_fetch": True}], timeout=2.5)
    if not isinstance(result, dict):
        return {"pending_tfuel": 0.0, "past_jobs": [], "pending_balances": []}
    balances = result.get("pending_balances")
    pending = 0.0
    balance_rows: list[dict[str, Any]] = []
    if isinstance(balances, list):
        for row in balances:
            if not isinstance(row, dict):
                continue
            balance_rows.append(row)
            token = str(row.get("token_name") or row.get("tokenName") or "TFUEL").upper()
            if token in {"TFUEL", "TFUELWEI"}:
                pending += _wei_to_tfuel(row.get("amount"))
    jobs = result.get("past_jobs")
    return {
        "pending_tfuel": pending,
        "pending_balances": balance_rows,
        "past_jobs": [row for row in jobs if isinstance(row, dict)] if isinstance(jobs, list) else [],
    }


def _remote_enabled(name: str, force: bool = False) -> bool:
    if force:
        return True
    return time.time() >= _REMOTE_FAIL.get(name, 0.0)


def _remote_failed(name: str) -> None:
    _REMOTE_FAIL[name] = time.time() + REMOTE_FAIL_BACKOFF


def _remote_cached(name: str, compute, force: bool) -> dict[str, Any]:
    """Cache a remote reward snapshot so a slow endpoint is queried every 5 min at most."""
    now = time.time()
    cached = _REMOTE_CACHE.get(name)
    if not force and cached and now - cached["at"] < REMOTE_CACHE_TTL:
        return cached["data"]
    data = compute()
    _REMOTE_CACHE[name] = {"at": now, "data": data}
    return data


def _lavita_snapshot(address: str, force: bool = False) -> dict[str, Any]:
    if not address or not _remote_enabled("lavita", force):
        return {"jobs": [], "pending_tfuel": 0.0, "error": "unavailable (backoff)"}
    query = urllib.parse.urlencode({"page": 0, "num": 20, "wallet_address": address})
    try:
        jobs_body = _http_json(f"{LAVITA_JOBS_URL}?{query}", None, "lavita past_jobs")
        pending_body = _http_json(
            f"{LAVITA_PENDING_URL}?{urllib.parse.quote(address, safe='')}", None, "lavita pending_rewards"
        )
    except EdgeRpcError as exc:
        _remote_failed("lavita")
        return {"jobs": [], "pending_tfuel": 0.0, "error": str(exc)}
    rows = jobs_body.get("body") if isinstance(jobs_body, dict) else jobs_body
    pending = 0.0
    if isinstance(pending_body, dict):
        inner = pending_body.get("body")
        if isinstance(inner, dict):
            pending = _wei_to_tfuel(inner.get("pending_rewards"))
        elif inner is not None:
            pending = _wei_to_tfuel(inner)
    return {
        "jobs": [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else [],
        "pending_tfuel": pending,
        "error": "",
    }


def _fedml_snapshot(address: str, force: bool = False) -> dict[str, Any]:
    if not address or not _remote_enabled("fedml", force):
        return {"jobs": [], "pending_tfuel": 0.0, "error": "unavailable (backoff)"}
    try:
        history = _http_json(FEDML_LOCAL_URL, {}, "fedml history")
        pending_body = _http_json(
            f"{FEDML_PENDING_URL}?{urllib.parse.quote(address, safe='')}", None, "fedml pending_rewards"
        )
    except EdgeRpcError as exc:
        _remote_failed("fedml")
        return {"jobs": [], "pending_tfuel": 0.0, "error": str(exc)}
    rows: list[dict[str, Any]] = []
    if isinstance(history, list):
        for row in history:
            if not isinstance(row, dict):
                continue
            message = str(row.get("msg") or "").upper()
            if message not in {"FINISHED", "KILLED"}:
                continue
            rows.append(
                {
                    "id": str(row.get("jobId") or ""),
                    "status": "completed" if message == "FINISHED" else "errored",
                    "reward_amount": "0",
                    "end_time": row.get("startedTime"),
                }
            )
    pending = 0.0
    if isinstance(pending_body, dict):
        inner = pending_body.get("body")
        if isinstance(inner, dict):
            pending = _wei_to_tfuel(inner.get("pending_rewards"))
        elif inner is not None:
            pending = _wei_to_tfuel(inner)
    return {"jobs": rows, "pending_tfuel": pending, "error": ""}


def rewards_summary(address: str = "", force: bool = False) -> dict[str, Any]:
    """Pending and recent TFUEL rewards from the local node workers plus remote APIs.

    Local sources: edgeencoder (pending_tfuel, recent_jobs) and edgerenderer
    (pending_balances, past_jobs). Remote sources (lavita, fedml) are tried with
    a short timeout and backed off for ten minutes after a failure, so a slow
    public endpoint never stalls the page.
    """
    now = time.time()
    key = (address or "").strip().lower()
    if not force and _CACHE["data"] and _CACHE["key"] == key and now - _CACHE["at"] < 30:
        return _CACHE["data"]

    sources: list[dict[str, Any]] = []
    recent: list[dict[str, Any]] = []
    daily_totals: dict[str, float] = {}
    pending = 0.0
    paid = 0.0
    errored = 0
    encoder_pending = 0.0
    encoder_ok = False
    renderer_ok = False

    try:
        encoder = _encoder_snapshot()
        encoder_ok = True
        encoder_pending = encoder["pending_tfuel"]
        pending += encoder_pending
        for row in encoder["recent_jobs"]:
            amount = _wei_to_tfuel(row.get("reward_tfuelwei") or row.get("reward_amount"))
            failed = bool(row.get("is_failed")) or bool(row.get("error"))
            job_status = "errored" if failed else "completed"
            if failed:
                errored += 1
            stamp = row.get("finish_time") or row.get("create_time") or row.get("start_time")
            date = _job_date(stamp)
            if date and amount:
                daily_totals[date] = daily_totals.get(date, 0.0) + amount
            recent.append(
                {
                    "id": str(row.get("id") or ""),
                    "source": "edgeencoder",
                    "status": job_status,
                    "tfuel": amount,
                    "date": date,
                }
            )
        sources.append(
            {
                "name": "edgeencoder",
                "ok": True,
                "error": "",
                "pending_tfuel": encoder_pending,
                "jobs": len(encoder["recent_jobs"]),
                "state": encoder.get("encoder_state") or encoder.get("status") or "",
            }
        )
    except EdgeRpcError as exc:
        sources.append(
            {"name": "edgeencoder", "ok": False, "error": str(exc), "pending_tfuel": 0.0, "jobs": 0}
        )

    try:
        renderer = _renderer_snapshot()
        renderer_ok = True
        pending += renderer["pending_tfuel"]
        for row in renderer["past_jobs"]:
            amount = _wei_to_tfuel(
                row.get("reward_amount") or row.get("reward") or row.get("amount")
            )
            job_status = str(row.get("status") or ("completed" if row.get("finished_at") else "unknown")).lower()
            if job_status in {"errored", "failed"}:
                errored += 1
            stamp = (
                row.get("finished_at")
                or row.get("failed_at")
                or row.get("started_at")
                or row.get("created_at")
            )
            date = _job_date(stamp)
            if date and amount:
                daily_totals[date] = daily_totals.get(date, 0.0) + amount
            recent.append(
                {
                    "id": str(row.get("id") or row.get("job_id") or ""),
                    "source": "edgerenderer",
                    "status": job_status,
                    "tfuel": amount,
                    "date": date,
                }
            )
        sources.append(
            {
                "name": "edgerenderer",
                "ok": True,
                "error": "",
                "pending_tfuel": renderer["pending_tfuel"],
                "jobs": len(renderer["past_jobs"]),
            }
        )
    except EdgeRpcError as exc:
        sources.append(
            {"name": "edgerenderer", "ok": False, "error": str(exc), "pending_tfuel": 0.0, "jobs": 0}
        )

    if key:
        lavita = _remote_cached("lavita", lambda: _lavita_snapshot(key, force), force)
        fedml = _remote_cached("fedml", lambda: _fedml_snapshot(key, force), force)
        for name, snapshot in (("lavita", lavita), ("fedml", fedml)):
            pending += snapshot["pending_tfuel"]
            for row in snapshot["jobs"]:
                amount = _wei_to_tfuel(row.get("reward_amount") or row.get("reward"))
                job_status = str(row.get("status") or "").lower()
                stamp = (
                    row.get("end_time")
                    or row.get("finished_at")
                    or row.get("start_time")
                    or row.get("created_at")
                )
                date = _job_date(stamp)
                if job_status == "rewarded":
                    paid += amount
                elif job_status == "errored":
                    errored += 1
                if date and amount:
                    daily_totals[date] = daily_totals.get(date, 0.0) + amount
                recent.append(
                    {
                        "id": str(row.get("id") or row.get("job_id") or ""),
                        "source": name,
                        "status": job_status,
                        "tfuel": amount,
                        "date": date,
                    }
                )
            sources.append(
                {
                    "name": name,
                    "ok": not snapshot["error"],
                    "error": snapshot["error"],
                    "pending_tfuel": snapshot["pending_tfuel"],
                    "jobs": len(snapshot["jobs"]),
                }
            )

    today = datetime.now(timezone.utc).date()
    days = []
    for offset in range(6, -1, -1):
        day = (today - timedelta(days=offset)).isoformat()
        days.append({"date": day, "tfuel": round(daily_totals.get(day, 0.0), 6)})

    recent.sort(key=lambda row: row.get("date") or "", reverse=True)
    recent_reward = sum(row["tfuel"] for row in recent if row["status"] != "errored")
    local_errors = [
        row["error"] for row in sources if not row["ok"] and row["name"] in {"edgeencoder", "edgerenderer"}
    ]
    result = {
        "pending_tfuel": round(pending, 6),
        "paid_tfuel": round(paid, 6),
        "recent_tfuel": round(recent_reward, 6),
        "encoder_pending_tfuel": round(encoder_pending, 6),
        "jobs": len(recent),
        "errored": errored,
        "daily": days,
        "recent": recent[:20],
        "sources": sources,
        "local_ok": encoder_ok or renderer_ok,
        "error": "; ".join(local_errors) if local_errors else "",
    }
    _CACHE.update(at=now, key=key, data=result)
    return result


def node_status(app_version: str = "", address: str = "") -> dict[str, Any]:
    """Live node status from edgecore plus rewards from the workers.

    ``synced`` compares the node's block height and timestamp with the chain
    head from eth_getBlockByNumber; if that read fails the block age alone
    decides. ``peers`` counts the GetPeers list.
    """
    status: dict[str, Any] = {
        "running": False,
        "version": app_version or "",
        "core_version": "",
        "app_version": app_version or "",
        "chain_id": "",
        "holder_address": "",
        "holder_summary": "",
        "block_height": None,
        "chain_height": None,
        "sync_lag_blocks": None,
        "block_age_s": None,
        "synced": None,
        "peers": None,
        "rewards": None,
        "rewards_error": "",
        "error": "",
    }
    try:
        core_version = _version_text(rpc(EDGECORE_URL, "edgecore.GetVersion", timeout=1.5))
        status["core_version"] = core_version
        if not status["version"]:
            status["version"] = core_version
        raw_summary = summary()
        status["holder_summary"] = raw_summary
        status["holder_address"] = _holder_address(raw_summary)
        status["running"] = True
    except EdgeRpcError as exc:
        status["error"] = str(exc)
        return status

    # edgecore.GetStatus answers {address, chain_id, peer_id, current_height,
    # current_time}. There is no "synced" field; derive it from the chain head.
    try:
        core = rpc(EDGECORE_URL, "edgecore.GetStatus", timeout=1.5)
        if isinstance(core, dict):
            core_address = str(core.get("address") or "")
            if core_address:
                status["holder_address"] = core_address
            status["chain_id"] = str(core.get("chain_id") or "")
            height = _int_field(core, ("current_height", "currentHeight"))
            block_time = _int_field(core, ("current_time", "currentTime"))
            status["block_height"] = height
            if block_time:
                status["block_age_s"] = max(0, int(time.time()) - block_time)
            status["peers"] = _int_field(core, ("peers", "Peers"))
            status["synced"] = _bool_field(core, ("synced", "Synced"))
            if status["synced"] is None and block_time:
                age = max(0, int(time.time()) - block_time)
                status["block_age_s"] = age
                status["synced"] = age <= SYNC_MAX_AGE_SECONDS
            if height is not None:
                from . import chain  # local import keeps this module importable alone

                try:
                    head = chain.block_info()
                    if "height" not in head:
                        raise RuntimeError("chain block height unavailable")
                    chain_height = int(head["height"])
                    lag = chain_height - height
                    status["chain_height"] = chain_height
                    status["sync_lag_blocks"] = lag
                    status["synced"] = (
                        lag <= SYNC_MAX_LAG_BLOCKS
                        and (status["block_age_s"] is None or status["block_age_s"] <= SYNC_MAX_AGE_SECONDS)
                    )
                except Exception:
                    pass
    except EdgeRpcError:
        pass

    if status["peers"] is None:
        try:
            status["peers"] = _peer_count(rpc(EDGECORE_URL, "edgecore.GetPeers", timeout=1.5))
        except EdgeRpcError:
            pass

    # Rewards come from the worker RPCs (17935/17936) and, best-effort, the
    # public lavita/fedml reward services. A failure here never marks the node
    # offline; the pane shows rewards as unavailable.
    try:
        rewards = rewards_summary(address=address or status["holder_address"])
        status["rewards"] = rewards
        if rewards.get("error"):
            status["rewards_error"] = str(rewards["error"])
    except Exception as exc:  # noqa: BLE001 - rewards are an add-on to status
        status["rewards_error"] = str(exc)
    return status
