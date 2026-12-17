"""Read-only diagnostics for the pane's Copy diagnostics button. No secrets."""

from __future__ import annotations

import platform
import sys
from typing import Any

from . import edge_rpc, installer, keystore, state


def collect() -> dict[str, Any]:
    settings = state.load_settings()
    exe = installer.find_exe(settings.get("edge_node_path", ""))
    blob = keystore.latest_keystore()
    address = ""
    if blob:
        try:
            address = keystore.keystore_address(blob)
        except keystore.KeystoreError:
            address = ""
    stored = keystore.stored_keystore()
    vault = keystore.vault_status(address)
    return {
        "plugin": "theta-edge-node",
        "version": state.VERSION,
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "node": edge_rpc.node_status(
            app_version=installer.file_version(exe),
            address=address,
        ),
        "install": installer.progress(),
        "exe_path": str(exe) if exe else "",
        "startup_value": installer.startup_registered_value(),
        "keystore_path": str(blob) if blob else "",
        "keystore_backup": str(stored) if stored else "",
        "wallet_address": address,
        "wallet_unlocked": bool(vault.get("unlocked")),
        "logs_dir": str(installer.logs_dir() or ""),
        "settings": settings,
        "runtime": state.load_runtime(),
    }
