from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi import FastAPI
from fastapi.testclient import TestClient

from theta_core import keystore

PK = bytes.fromhex("00" * 31 + "01")
ADDR = "0x7e5f4552091a69125d5dfcb7b8c2659029395bdf"
PASSWORD = "testpassword"
TEC_ADDR = "0x885d04Bc9732CC659d45986D030b04c5668b24dc"


class FakeMeta:
    def __init__(self, record):
        self.id = record["id"]
        self._record = dict(record)

    def to_dict(self):
        return dict(self._record)


class FakeVault:
    """In-memory stand-in for agent.vault_store.VaultStore."""

    def __init__(self):
        self.items = []
        self.count = 0

    def list_items(self):
        return [FakeMeta(item["meta"]) for item in self.items]

    def add_item(self, kind, label, secret, origin=None):
        self.count += 1
        item_id = f"vault_{self.count}"
        meta = {
            "id": item_id,
            "kind": kind,
            "label": label,
            "origin": origin,
            "identifier": secret.get("identifier"),
        }
        self.items.append({"meta": meta, "secret": {"password": secret.get("password", "")}})
        return FakeMeta(meta)

    def update_item(self, item_id, label=None, origin=None, secret=None):
        for item in self.items:
            if item["meta"]["id"] == item_id:
                if label is not None:
                    item["meta"]["label"] = label
                if origin is not None:
                    item["meta"]["origin"] = origin
                if secret:
                    item["meta"]["identifier"] = secret.get("identifier", item["meta"]["identifier"])
                    item["secret"]["password"] = secret.get("password", item["secret"]["password"])
                return FakeMeta(item["meta"])
        raise KeyError(item_id)

    def resolve_secret(self, item_id):
        for item in self.items:
            if item["meta"]["id"] == item_id:
                return dict(item["secret"])
        raise KeyError(item_id)

    def remove_item(self, item_id):
        before = len(self.items)
        self.items = [item for item in self.items if item["meta"]["id"] != item_id]
        return len(self.items) != before


def load_plugin_api():
    path = ROOT / "dashboard" / "plugin_api.py"
    spec = importlib.util.spec_from_file_location("theta_plugin_api_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.keystore_dir = root / "keystore"
        self.downloads_dir = root / "downloads"
        self.logs_dir = root / "logs"
        for directory in (self.keystore_dir, self.downloads_dir, self.logs_dir):
            directory.mkdir()
        self.env = patch.dict(
            os.environ,
            {
                "THETA_PLUGIN_DATA_DIR": str(root / "data"),
                "THETA_KEYSTORE_DIR": str(self.keystore_dir),
                "THETA_DOWNLOADS_DIR": str(self.downloads_dir),
                "THETA_LOGS_DIR": str(self.logs_dir),
                "THETA_DISABLE_SUPERVISOR": "1",
            },
        )
        self.env.start()
        self.api = load_plugin_api()
        self.api._EXPORT_FAILURES.update(count=0, until=0.0)
        self.vault = FakeVault()
        self.vault_patch = patch.object(self.api.keystore, "_vault_store", return_value=self.vault)
        self.vault_patch.start()
        app = FastAPI()
        app.include_router(self.api.router, prefix="/api/plugins/theta-edge-node")
        self.client = TestClient(app, client=("127.0.0.1", 50000))

    def tearDown(self):
        self.vault_patch.stop()
        self.env.stop()
        self.temp.cleanup()

    def write_keystore(self, directory: Path, name: str = "node-keystore") -> Path:
        blob = keystore.encrypt_keystore(PK, PASSWORD, n=2**14)
        path = directory / name
        path.write_text(json.dumps(blob), encoding="utf-8")
        return path

    def test_health(self):
        response = self.client.get("/api/plugins/theta-edge-node/health")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["version"], "0.4.0")

    def test_node_status_offline(self):
        with patch.object(
            self.api.edge_rpc, "node_status", return_value={"running": False, "error": "x"}
        ), patch.object(self.api.installer, "find_exe", return_value=None), patch.object(
            self.api.installer, "node_process_running", return_value=False
        ), patch.object(self.api.keystore, "latest_keystore", return_value=None):
            response = self.client.get("/api/plugins/theta-edge-node/node/status")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertFalse(body["running"])
        self.assertFalse(body["installed"])

    def test_settings_roundtrip(self):
        response = self.client.post(
            "/api/plugins/theta-edge-node/settings", json={"auto_launch": False}
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["auto_launch"])

    def test_settings_rejects_invalid_edge_node_path(self):
        response = self.client.post(
            "/api/plugins/theta-edge-node/settings",
            json={"edge_node_path": r"C:\Windows\System32\cmd.exe"},
        )
        self.assertEqual(response.status_code, 400)

    def test_settings_accepts_valid_edge_node_path(self):
        exe = Path(self.temp.name) / self.api.installer.EXE_NAME
        exe.write_bytes(b"stub")
        response = self.client.post(
            "/api/plugins/theta-edge-node/settings", json={"edge_node_path": str(exe)}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["edge_node_path"], str(exe))

    def test_settings_validates_tec_address(self):
        bad = self.client.post(
            "/api/plugins/theta-edge-node/settings", json={"tec_receive_address": "nope"}
        )
        self.assertEqual(bad.status_code, 400)
        good = self.client.post(
            "/api/plugins/theta-edge-node/settings",
            json={"tec_receive_address": TEC_ADDR, "sweep_enabled": True, "sweep_min_tfuel": 2},
        )
        self.assertEqual(good.status_code, 200)
        body = good.json()
        self.assertEqual(body["tec_receive_address"], TEC_ADDR.lower())
        self.assertTrue(body["sweep_enabled"])
        self.assertEqual(body["sweep_min_tfuel"], 2.0)

    def test_settings_rejects_negative_numbers(self):
        response = self.client.post(
            "/api/plugins/theta-edge-node/settings", json={"sweep_reserve_tfuel": -1}
        )
        self.assertEqual(response.status_code, 400)

    def test_node_recheck_found(self):
        exe = Path(self.temp.name) / "Theta Edge Node" / self.api.installer.EXE_NAME
        exe.parent.mkdir()
        exe.write_bytes(b"stub")
        with patch.object(self.api.installer, "rescan", return_value=exe):
            response = self.client.post("/api/plugins/theta-edge-node/node/recheck")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["ok"])
        self.assertTrue(body["installed"])
        self.assertEqual(body["exe_path"], str(exe))
        settings = self.api.state.load_settings()
        self.assertEqual(settings["edge_node_path"], str(exe))

    def test_node_recheck_not_found(self):
        with patch.object(self.api.installer, "rescan", return_value=None):
            response = self.client.post("/api/plugins/theta-edge-node/node/recheck")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertFalse(body["ok"])
        self.assertIn("restart Hermes", body["error"])

    def test_wallet_no_keystore(self):
        response = self.client.get("/api/plugins/theta-edge-node/wallet")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["exists"])

    def test_wallet_unlock_saves_in_vault_and_backs_up(self):
        self.write_keystore(self.keystore_dir)
        wrong = self.client.post(
            "/api/plugins/theta-edge-node/wallet/unlock", json={"password": "wrong-password"}
        )
        self.assertEqual(wrong.status_code, 400)
        self.assertTrue(self.client.post(
            "/api/plugins/theta-edge-node/wallet/unlock", json={"password": PASSWORD}
        ).is_success)
        ok = self.client.post(
            "/api/plugins/theta-edge-node/wallet/unlock", json={"password": PASSWORD}
        )
        self.assertEqual(ok.status_code, 200)
        body = ok.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["address"], ADDR)
        self.assertTrue(body["keystore_backed_up"])
        self.assertEqual(keystore.vault_get_password(ADDR), PASSWORD)
        self.assertIsNotNone(keystore.stored_keystore())
        wallet = self.client.get("/api/plugins/theta-edge-node/wallet").json()
        self.assertTrue(wallet["unlocked"])
        self.assertTrue(wallet["stored_path"])
        self.assertEqual(wallet["keystore_source"], "node")

    def test_wallet_unlock_remote_blocked(self):
        self.write_keystore(self.keystore_dir)
        with patch.object(self.api, "_client_is_local", return_value=False):
            response = self.client.post(
                "/api/plugins/theta-edge-node/wallet/unlock", json={"password": PASSWORD}
            )
        self.assertEqual(response.status_code, 403)

    def test_wallet_forget_password(self):
        self.write_keystore(self.keystore_dir)
        self.client.post("/api/plugins/theta-edge-node/wallet/unlock", json={"password": PASSWORD})
        response = self.client.post("/api/plugins/theta-edge-node/wallet/forget-password")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["removed"])
        self.assertFalse(self.client.get("/api/plugins/theta-edge-node/wallet").json()["unlocked"])

    def test_wallet_import_keystore(self):
        self.write_keystore(self.keystore_dir)
        response = self.client.post("/api/plugins/theta-edge-node/wallet/import-keystore")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["stored"])
        self.assertEqual(response.json()["address"], ADDR)

    def test_wallet_sweep_now_requires_address_and_login(self):
        self.write_keystore(self.keystore_dir)
        no_address = self.client.post("/api/plugins/theta-edge-node/wallet/sweep-now")
        self.assertEqual(no_address.status_code, 409)
        self.client.post(
            "/api/plugins/theta-edge-node/settings", json={"tec_receive_address": TEC_ADDR}
        )
        locked = self.client.post("/api/plugins/theta-edge-node/wallet/sweep-now")
        self.assertEqual(locked.status_code, 409)
        self.assertIn("locked", locked.json()["error"].lower())

    def test_wallet_sweep_now_sends(self):
        self.write_keystore(self.keystore_dir)
        self.client.post("/api/plugins/theta-edge-node/wallet/unlock", json={"password": PASSWORD})
        self.client.post(
            "/api/plugins/theta-edge-node/settings", json={"tec_receive_address": TEC_ADDR}
        )
        with patch.object(
            self.api.service,
            "sweep_once",
            return_value={"status": "sent", "tx_hash": "0xabc", "amount_tfuel": 1.5, "to": TEC_ADDR},
        ):
            response = self.client.post("/api/plugins/theta-edge-node/wallet/sweep-now")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["status"], "sent")

    def test_wallet_export_roundtrip(self):
        self.write_keystore(self.keystore_dir)
        wrong = self.client.post(
            "/api/plugins/theta-edge-node/wallet/export", json={"password": "wrong-password"}
        )
        self.assertEqual(wrong.status_code, 400)
        right = self.client.post(
            "/api/plugins/theta-edge-node/wallet/export", json={"password": PASSWORD}
        )
        self.assertEqual(right.status_code, 200)
        self.assertEqual(right.json()["address"], ADDR)
        self.assertEqual(right.json()["private_key"], "0x" + PK.hex())

    def test_export_remote_blocked(self):
        self.write_keystore(self.keystore_dir)
        with patch.object(self.api, "_client_is_local", return_value=False):
            response = self.client.post(
                "/api/plugins/theta-edge-node/wallet/export", json={"password": PASSWORD}
            )
        self.assertEqual(response.status_code, 403)

    def test_verify_export(self):
        self.write_keystore(self.keystore_dir)
        self.write_keystore(self.downloads_dir, name="exported-keystore")
        response = self.client.post("/api/plugins/theta-edge-node/wallet/verify-export")
        body = response.json()
        self.assertTrue(body["found"])
        self.assertTrue(body["matches_node_wallet"])

    def test_wallet_balances(self):
        self.write_keystore(self.keystore_dir)
        with patch.object(
            self.api.chain,
            "wallet_value",
            return_value={"address": ADDR, "tfuel": 1.0, "total_usd": 0.01},
        ):
            response = self.client.get("/api/plugins/theta-edge-node/wallet/balances")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["address"], ADDR)
        self.assertEqual(response.json()["tfuel"], 1.0)

    def test_install_start(self):
        with patch.object(self.api.installer, "download_and_install", return_value=None):
            response = self.client.post("/api/plugins/theta-edge-node/node/install")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["started"])

    def test_node_logs(self):
        Path(self.logs_dir, "node.log").write_text("hello\nworld\n", encoding="utf-8")
        with patch.object(self.api.installer, "_main_log_file", return_value=None):
            response = self.client.get("/api/plugins/theta-edge-node/node/logs?lines=1")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["lines"], ["world"])

    def test_service_status(self):
        with patch.object(
            self.api.service, "_edgecore_up", return_value=True
        ), patch.object(self.api.installer, "node_process_running", return_value=True), patch.object(
            self.api.installer, "find_exe", return_value=None
        ):
            response = self.client.get("/api/plugins/theta-edge-node/service/status")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["running"])
        self.assertTrue(body["keep_alive"])

    def test_service_tick_uses_service(self):
        with patch.object(self.api.service, "tick", return_value={"node": "running"}):
            response = self.client.post("/api/plugins/theta-edge-node/service/tick")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["actions"], {"node": "running"})


if __name__ == "__main__":
    unittest.main()
