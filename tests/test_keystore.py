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

from theta_core import keystore

PK = bytes.fromhex("00" * 31 + "01")
ADDR = "0x7e5f4552091a69125d5dfcb7b8c2659029395bdf"
PASSWORD = "testpassword"


class KeystoreTests(unittest.TestCase):
    def test_private_key_one_has_known_address(self):
        self.assertEqual(keystore.private_key_to_address(PK), ADDR)

    def test_encrypt_decrypt_roundtrip(self):
        blob = keystore.encrypt_keystore(PK, PASSWORD, n=2**14)
        self.assertEqual(blob["address"], ADDR[2:])
        self.assertEqual(keystore.decrypt_keystore(blob, PASSWORD), PK)

    def test_wrong_password_is_rejected(self):
        blob = keystore.encrypt_keystore(PK, PASSWORD, n=2**14)
        with self.assertRaises(keystore.KeystoreError):
            keystore.decrypt_keystore(blob, "wrong-password")

    def test_tampered_ciphertext_is_rejected(self):
        blob = keystore.encrypt_keystore(PK, PASSWORD, n=2**14)
        raw = bytearray(bytes.fromhex(blob["crypto"]["ciphertext"]))
        raw[0] ^= 0xFF
        blob["crypto"]["ciphertext"] = bytes(raw).hex()
        with self.assertRaises(keystore.KeystoreError):
            keystore.decrypt_keystore(blob, PASSWORD)

    def test_keystore_address_from_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "wallet.json"
            path.write_text(json.dumps(keystore.encrypt_keystore(PK, PASSWORD, n=2**14)))
            self.assertEqual(keystore.keystore_address(path), ADDR)

    def test_latest_keystore_picks_newest(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "first.json"
            second = Path(tmp) / "second.json"
            first.write_text(json.dumps(keystore.encrypt_keystore(PK, PASSWORD, n=2**14)))
            second.write_text(json.dumps(keystore.encrypt_keystore(PK, PASSWORD, n=2**14)))
            os.utime(first, (1000, 1000))
            os.utime(second, (2000, 2000))
            with patch.dict(os.environ, {"THETA_KEYSTORE_DIR": tmp}):
                self.assertEqual(keystore.latest_keystore(), second)

    def test_scan_downloads_finds_keystore(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "theta-keystore"
            path.write_text(json.dumps(keystore.encrypt_keystore(PK, PASSWORD, n=2**14)))
            with patch.dict(os.environ, {"THETA_DOWNLOADS_DIR": tmp}):
                found = keystore.scan_downloads()
            self.assertIsNotNone(found)
            self.assertEqual(found["address"], ADDR)

    def test_scan_downloads_ignores_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "notes.txt").write_text("not a keystore")
            with patch.dict(os.environ, {"THETA_DOWNLOADS_DIR": tmp}):
                self.assertIsNone(keystore.scan_downloads())

    def test_mainnet_extensionless_keystore_is_discovered(self):
        with tempfile.TemporaryDirectory() as tmp:
            appdata = Path(tmp) / "Roaming"
            mainnet = (
                appdata
                / "Theta Edge Node"
                / "ThetaEdgeNode"
                / "edgecore"
                / "mainnet"
                / "key"
                / "encrypted"
            )
            mainnet.mkdir(parents=True)
            path = mainnet / ADDR[2:]
            path.write_text(json.dumps(keystore.encrypt_keystore(PK, PASSWORD, n=2**14)))
            data = Path(tmp) / "data"
            with patch.dict(
                os.environ,
                {"APPDATA": str(appdata), "THETA_PLUGIN_DATA_DIR": str(data)},
            ), patch.dict(os.environ, {}, clear=False):
                saved = os.environ.pop("THETA_KEYSTORE_DIR", None)
                try:
                    self.assertEqual(keystore.keystore_dir(), mainnet)
                    self.assertEqual(keystore.latest_keystore(), path)
                    self.assertEqual(keystore.keystore_address(path), ADDR)
                finally:
                    if saved is not None:
                        os.environ["THETA_KEYSTORE_DIR"] = saved

    def test_store_keystore_copies_to_plugin_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            source_dir = Path(tmp) / "node"
            source_dir.mkdir()
            source = source_dir / ADDR[2:]
            source.write_text(json.dumps(keystore.encrypt_keystore(PK, PASSWORD, n=2**14)))
            data = Path(tmp) / "data"
            with patch.dict(os.environ, {"THETA_PLUGIN_DATA_DIR": str(data)}), patch.object(
                keystore, "_restrict_to_current_user"
            ):
                result = keystore.store_keystore(source)
                self.assertTrue(result["stored"])
                stored = Path(result["path"])
                self.assertTrue(stored.is_file())
                self.assertEqual(stored.parent, keystore.stored_dir())
                self.assertEqual(keystore.keystore_address(stored), ADDR)

    def test_vault_password_roundtrip(self):
        class Meta:
            def __init__(self, record):
                self.id = record["id"]
                self._record = record

            def to_dict(self):
                return dict(self._record)

        class Vault:
            def __init__(self):
                self.items = []

            def list_items(self):
                return [Meta(item["meta"]) for item in self.items]

            def add_item(self, kind, label, secret, origin=None):
                meta = {
                    "id": "vault_1",
                    "kind": kind,
                    "label": label,
                    "origin": origin,
                    "identifier": secret["identifier"],
                }
                self.items.append({"meta": meta, "secret": {"password": secret["password"]}})
                return Meta(meta)

            def update_item(self, item_id, label=None, origin=None, secret=None):
                self.items[0]["secret"]["password"] = secret["password"]
                return Meta(self.items[0]["meta"])

            def resolve_secret(self, item_id):
                return dict(self.items[0]["secret"])

            def remove_item(self, item_id):
                self.items.clear()
                return True

        vault = Vault()
        with patch.object(keystore, "_vault_store", return_value=vault):
            saved = keystore.vault_save_password(ADDR, PASSWORD)
            self.assertTrue(saved["saved"])
            self.assertTrue(keystore.vault_has_password(ADDR))
            self.assertTrue(keystore.vault_status(ADDR)["unlocked"])
            self.assertEqual(keystore.vault_get_password(ADDR), PASSWORD)
            # second save updates the existing item instead of duplicating
            again = keystore.vault_save_password(ADDR, "newpassword123")
            self.assertTrue(again["updated"])
            self.assertEqual(len(vault.items), 1)
            self.assertTrue(keystore.vault_forget_password(ADDR))
            self.assertFalse(keystore.vault_status(ADDR)["unlocked"])


if __name__ == "__main__":
    unittest.main()
