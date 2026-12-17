from __future__ import annotations

import os
import sys
import time
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from theta_core import chain, edge_rpc

DAY = int(datetime.now(timezone.utc).timestamp() * 1000)
ADDRESS = "0x885d04Bc9732CC659d45986D030b04c5668b24dc"


def encoder_job(amount_wei: str, failed: bool = False) -> dict:
    return {
        "id": "job_1",
        "reward_tfuelwei": amount_wei,
        "is_failed": failed,
        "finish_time": "2026-12-17T12:48:53.291Z",
    }


class EdgeRpcTests(unittest.TestCase):
    def setUp(self):
        edge_rpc._CACHE.update(at=0.0, key="", data=None)
        edge_rpc._REMOTE_FAIL.clear()
        edge_rpc._REMOTE_CACHE.clear()

    def test_rewards_from_encoder_and_renderer(self):
        def fake_rpc(url, method, params=None, timeout=2.5):
            if method == "edgeencoder.GetTVAStatus":
                return {
                    "pending_tfuel": 0.293,
                    "encoder_state": "available",
                    "recent_jobs": [encoder_job("96000000000000000")],
                }
            if method == "edgerenderer.GetStatus":
                return {
                    "pending_balances": [{"chain_id": "361", "token_name": "TFUEL", "amount": "100000000000000000"}],
                    "past_jobs": [],
                }
            raise AssertionError(method)

        with patch.object(edge_rpc, "rpc", side_effect=fake_rpc):
            summary = edge_rpc.rewards_summary(address="", force=True)
        self.assertAlmostEqual(summary["encoder_pending_tfuel"], 0.293)
        self.assertAlmostEqual(summary["pending_tfuel"], 0.393)
        self.assertAlmostEqual(summary["recent_tfuel"], 0.096)
        self.assertEqual(summary["jobs"], 1)
        self.assertEqual(len(summary["daily"]), 7)
        self.assertTrue(summary["local_ok"])
        self.assertEqual(summary["error"], "")
        names = {row["name"]: row["ok"] for row in summary["sources"]}
        self.assertTrue(names["edgeencoder"])
        self.assertTrue(names["edgerenderer"])

    def test_encoder_failure_is_reported_not_fatal(self):
        def fake_rpc(url, method, params=None, timeout=2.5):
            if method == "edgeencoder.GetTVAStatus":
                raise edge_rpc.EdgeRpcError("edgeencoder.GetTVAStatus: connection refused")
            if method == "edgerenderer.GetStatus":
                return {"pending_balances": [], "past_jobs": []}
            raise AssertionError(method)

        with patch.object(edge_rpc, "rpc", side_effect=fake_rpc):
            summary = edge_rpc.rewards_summary(address="", force=True)
        self.assertEqual(summary["pending_tfuel"], 0.0)
        self.assertTrue(summary["local_ok"])
        self.assertIn("connection refused", summary["error"])

    def test_bad_reward_amount_does_not_crash(self):
        def fake_rpc(url, method, params=None, timeout=2.5):
            if method == "edgeencoder.GetTVAStatus":
                return {"pending_tfuel": "nope", "recent_jobs": [encoder_job("not-a-number")]}
            if method == "edgerenderer.GetStatus":
                return {"pending_balances": [], "past_jobs": []}
            raise AssertionError(method)

        with patch.object(edge_rpc, "rpc", side_effect=fake_rpc):
            summary = edge_rpc.rewards_summary(address="", force=True)
        self.assertEqual(summary["pending_tfuel"], 0.0)
        self.assertEqual(summary["recent_tfuel"], 0.0)

    def test_node_status_online(self):
        now = int(time.time())

        def fake_rpc(url, method, params=None, timeout=2.5):
            if method == "edgecore.GetVersion":
                return {"version": "0.0.1"}
            if method == "edgecore.GetEdgeNodeSummary":
                return {"Summary": "0x" + ADDRESS[2:].lower() + "deadbeef"}
            if method == "edgecore.GetStatus":
                return {
                    "address": ADDRESS,
                    "chain_id": "mainnet",
                    "current_height": "1000",
                    "current_time": str(now),
                }
            if method == "edgecore.GetPeers":
                return {"peers": ["p1", "p2", "p3"]}
            if method == "edgeencoder.GetTVAStatus":
                return {"pending_tfuel": 0.5, "recent_jobs": []}
            if method == "edgerenderer.GetStatus":
                return {"pending_balances": [], "past_jobs": []}
            raise AssertionError(method)

        with patch.object(edge_rpc, "rpc", side_effect=fake_rpc), patch.object(
            chain, "block_info", return_value={"height": 1002, "timestamp": now}
        ):
            status = edge_rpc.node_status(app_version="5.2.26.0")
        self.assertTrue(status["running"])
        self.assertEqual(status["version"], "5.2.26.0")
        self.assertEqual(status["core_version"], "0.0.1")
        self.assertEqual(status["holder_address"], ADDRESS)
        self.assertTrue(status["synced"])
        self.assertEqual(status["sync_lag_blocks"], 2)
        self.assertEqual(status["peers"], 3)
        self.assertEqual(status["block_height"], 1000)
        self.assertAlmostEqual(status["rewards"]["pending_tfuel"], 0.5)

    def test_node_status_stale_when_behind_chain(self):
        now = int(time.time())

        def fake_rpc(url, method, params=None, timeout=2.5):
            if method == "edgecore.GetVersion":
                return {"version": "0.0.1"}
            if method == "edgecore.GetEdgeNodeSummary":
                return {"Summary": "0x" + ADDRESS[2:].lower()}
            if method == "edgecore.GetStatus":
                return {"address": ADDRESS, "current_height": "1000", "current_time": str(now)}
            if method == "edgecore.GetPeers":
                return {"peers": []}
            if method == "edgeencoder.GetTVAStatus":
                return {"pending_tfuel": 0, "recent_jobs": []}
            if method == "edgerenderer.GetStatus":
                return {"pending_balances": [], "past_jobs": []}
            raise AssertionError(method)

        with patch.object(edge_rpc, "rpc", side_effect=fake_rpc), patch.object(
            chain, "block_info", return_value={"height": 5000, "timestamp": now}
        ):
            status = edge_rpc.node_status()
        self.assertFalse(status["synced"])
        self.assertEqual(status["sync_lag_blocks"], 4000)

    def test_offline_node_reports_not_running(self):
        with patch.object(edge_rpc, "rpc", side_effect=edge_rpc.EdgeRpcError("connection refused")):
            status = edge_rpc.node_status()
        self.assertFalse(status["running"])
        self.assertIn("connection refused", status["error"])


if __name__ == "__main__":
    unittest.main()
