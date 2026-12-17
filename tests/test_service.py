from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from theta_core import keystore, service

PK = bytes.fromhex("00" * 31 + "01")
ADDR = "0x7e5f4552091a69125d5dfcb7b8c2659029395bdf"
TEC_ADDR = "0x885d04bc9732cc659d45986d030b04c5668b24dc"
PASSWORD = "testpassword"


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.data = root / "data"
        self.keystore_dir = root / "node-keystore"
        self.keystore_dir.mkdir()
        self.exe = root / "Theta Edge Node.exe"
        self.exe.write_bytes(b"stub")
        blob = keystore.encrypt_keystore(PK, PASSWORD, n=2**14)
        (root / "node-keystore" / ADDR[2:]).write_text(json.dumps(blob), encoding="utf-8")
        self.env = patch.dict(
            os.environ,
            {
                "THETA_PLUGIN_DATA_DIR": str(self.data),
                "THETA_KEYSTORE_DIR": str(self.keystore_dir),
                "THETA_DISABLE_SUPERVISOR": "1",
            },
        )
        self.env.start()
        service._LAST.update(launch_attempt=0.0, sweep_attempt=0.0)
        service._RESUMED = False

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def test_tick_launches_node_when_missing(self):
        from theta_core import state

        state.save_settings({"keep_alive": True, "last_running": False})
        launched = []
        with patch.object(service.installer, "find_exe", return_value=self.exe), patch.object(
            service.installer, "node_process_running", return_value=False
        ), patch.object(service, "_edgecore_up", return_value=False), patch.object(
            service.installer, "launch", side_effect=lambda exe: launched.append(exe)
        ):
            actions = service.tick()
        self.assertEqual(actions["node"], "launched")
        self.assertEqual(launched, [self.exe])
        self.assertTrue(state.load_settings()["last_running"])
        self.assertEqual(state.load_runtime()["last_service"]["event"], "launched")

    def test_tick_leaves_running_node_alone(self):
        from theta_core import state

        state.save_settings({"keep_alive": True})
        with patch.object(service.installer, "find_exe", return_value=self.exe), patch.object(
            service.installer, "node_process_running", return_value=True
        ), patch.object(service, "_edgecore_up", return_value=True), patch.object(
            service.installer, "launch", side_effect=AssertionError("must not launch")
        ):
            actions = service.tick()
        self.assertEqual(actions["node"], "running")

    def test_tick_respects_launch_backoff(self):
        from theta_core import state

        state.save_settings({"keep_alive": True})
        service._LAST["launch_attempt"] = 1e12
        with patch.object(service.installer, "find_exe", return_value=self.exe), patch.object(
            service.installer, "node_process_running", return_value=False
        ), patch.object(service, "_edgecore_up", return_value=False):
            actions = service.tick()
        self.assertEqual(actions["node"], "backoff")

    def test_tick_runs_auto_sweep(self):
        from theta_core import state

        state.save_settings(
            {"keep_alive": False, "sweep_enabled": True, "tec_receive_address": TEC_ADDR}
        )
        with patch.object(service, "sweep_once", return_value={"status": "sent"}) as sweep:
            actions = service.tick()
        sweep.assert_called_once()
        self.assertEqual(actions["sweep"], {"status": "sent"})

    def test_sweep_below_threshold_does_nothing(self):
        settings = {
            "tec_receive_address": TEC_ADDR,
            "sweep_min_tfuel": 1.0,
            "sweep_reserve_tfuel": 0.05,
        }
        with patch.object(keystore, "latest_keystore", return_value=self.keystore_dir / ADDR[2:]), patch.object(
            service.chain, "tfuel_balance", return_value=0.4
        ), patch.object(service.tx, "send_tfuel", side_effect=AssertionError("must not send")):
            result = service.sweep_once(settings)
        self.assertEqual(result["status"], "below_threshold")

    def test_sweep_sends_balance_minus_reserve(self):
        settings = {
            "tec_receive_address": TEC_ADDR,
            "sweep_min_tfuel": 1.0,
            "sweep_reserve_tfuel": 0.05,
        }
        sent = {}

        def fake_send(private_key, to, amount):
            sent.update(private_key=private_key, to=to, amount=amount)
            return {
                "tx_hash": "0x" + "11" * 32,
                "to": to,
                "amount_tfuel": float(amount),
                "fee_tfuel": 0.000084,
                "nonce": 1,
            }

        with patch.object(keystore, "latest_keystore", return_value=self.keystore_dir / ADDR[2:]), patch.object(
            keystore, "vault_get_password", return_value=PASSWORD
        ), patch.object(service.chain, "tfuel_balance", return_value=10.0), patch.object(
            service.tx, "send_tfuel", side_effect=fake_send
        ):
            result = service.sweep_once(settings)
        self.assertEqual(result["status"], "sent")
        self.assertEqual(sent["to"], TEC_ADDR)
        self.assertAlmostEqual(sent["amount"], 9.95, places=6)
        self.assertEqual(sent["private_key"], PK)
        self.assertEqual(result["tx_hash"], "0x" + "11" * 32)


    def test_resume_on_launch_runs_once_when_keep_alive_off(self):
        from theta_core import state

        state.save_settings({"keep_alive": False, "auto_launch": True, "last_running": True})
        launched = []
        with patch.object(service.installer, "find_exe", return_value=self.exe), patch.object(
            service.installer, "node_process_running", return_value=False
        ), patch.object(service, "_edgecore_up", return_value=False), patch.object(
            service.installer, "launch", side_effect=lambda exe: launched.append(exe)
        ):
            first = service.tick()
            service._LAST["launch_attempt"] = 0.0
            second = service.tick()
        self.assertEqual(first["node"], "launched")
        self.assertEqual(second["node"], "idle")
        self.assertEqual(launched, [self.exe])
        self.assertEqual(state.load_runtime()["last_service"]["reason"], "resume")

    def test_paused_stop_blocks_keep_alive_launch(self):
        from theta_core import state

        state.save_settings({"keep_alive": True, "last_running": False})
        state.save_runtime({"paused": True})
        with patch.object(service.installer, "find_exe", return_value=self.exe), patch.object(
            service.installer, "node_process_running", return_value=False
        ), patch.object(service, "_edgecore_up", return_value=False), patch.object(
            service.installer, "launch", side_effect=AssertionError("must not launch")
        ):
            actions = service.tick()
        self.assertEqual(actions["node"], "stopped")

    def test_supervisor_heartbeat_recorded(self):
        from theta_core import state

        state.save_settings({"keep_alive": False})
        with patch.object(service.installer, "find_exe", return_value=self.exe), patch.object(
            service.installer, "node_process_running", return_value=True
        ), patch.object(service, "_edgecore_up", return_value=True):
            service.tick()
        beat = state.load_runtime()["supervisor"]
        self.assertTrue(beat["at"])
        self.assertIn("pid", beat)


if __name__ == "__main__":
    unittest.main()
