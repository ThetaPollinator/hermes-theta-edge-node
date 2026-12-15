from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from theta_core import keystore, tx

PK = bytes.fromhex("00" * 31 + "01")
ADDR = "0x7e5f4552091a69125d5dfcb7b8c2659029395bdf"
DEST = "0x885d04Bc9732CC659d45986D030b04c5668b24dc"


class TxTests(unittest.TestCase):
    def test_pure_python_keccak_matches_pycryptodome(self):
        self.assertEqual(tx._keccak_py(b"hello theta").hex(), keystore._keccak(b"hello theta"))
        self.assertEqual(tx.keccak256(b"").hex(), keystore._keccak(b""))

    def test_private_key_one_address(self):
        self.assertEqual(tx.private_key_to_address(PK), ADDR)

    def test_eip155_unsigned_signing_hash_vector(self):
        unsigned = [9, 20000000000, 21000, bytes.fromhex("35" * 20), 10**18, b"", 1, 0, 0]
        digest = tx.keccak256(tx._rlp_encode(unsigned)).hex()
        self.assertEqual(digest, "daf5a779ae972f972197303d7b574746c7ef83eadac0f2791ad23db92e4c8e53")

    def test_sign_and_recover_transfer(self):
        signed = tx.sign_transfer(PK, DEST, "1.25", nonce=7, gas_price_wei=4_000_000_000_000)
        self.assertEqual(signed["value_wei"], 1_250_000_000_000_000_000)
        self.assertEqual(signed["chain_id"], 361)
        decoded = tx.decode_signed_transfer(signed["raw"])
        self.assertEqual(decoded["nonce"], 7)
        self.assertEqual(decoded["to"], DEST.lower())
        self.assertEqual(decoded["value_wei"], 1_250_000_000_000_000_000)
        self.assertEqual(decoded["gas_limit"], 21000)
        self.assertEqual(decoded["data"], "")
        self.assertEqual(decoded["chain_id"], 361)
        self.assertEqual(decoded["hash"], signed["hash"])
        unsigned = [7, 4_000_000_000_000, 21000, bytes.fromhex(DEST[2:]), 1_250_000_000_000_000_000, b"", 361, 0, 0]
        digest = tx.keccak256(tx._rlp_encode(unsigned))
        recovered = tx.recover_address(digest, decoded["r"], decoded["s"], decoded["recovery_id"])
        self.assertEqual(recovered, ADDR)
        self.assertEqual(signed["signer"], ADDR)

    def test_low_s_normalization(self):
        digest = tx.keccak256(b"deterministic")
        r, s, recid = tx.sign_digest(PK, digest)
        self.assertLessEqual(s, tx.N // 2)
        self.assertEqual(tx.recover_address(digest, r, s, recid), ADDR)

    def test_rejects_bad_destination_and_amount(self):
        with self.assertRaises(tx.TxError):
            tx.normalize_address("not-an-address")
        with self.assertRaises(tx.TxError):
            tx.tfuel_to_wei("0")
        with self.assertRaises(tx.TxError):
            tx.tfuel_to_wei("-1")

    def test_send_tfuel_signs_and_broadcasts(self):
        seen = {}

        def fake_rpc(method, params, timeout=10.0):
            seen.setdefault("calls", []).append((method, params))
            if method == "eth_getTransactionCount":
                return "0x5"
            if method == "eth_gasPrice":
                return hex(4_000_000_000_000)
            if method == "eth_sendRawTransaction":
                seen["raw"] = params[0]
                return "0x" + "ab" * 32
            raise AssertionError(method)

        with patch.object(tx, "rpc", side_effect=fake_rpc):
            result = tx.send_tfuel(PK, DEST, "2")
        self.assertTrue(result["ok"])
        self.assertEqual(result["tx_hash"], "0x" + "ab" * 32)
        self.assertEqual(result["to"], DEST.lower())
        self.assertEqual(result["nonce"], 5)
        self.assertEqual(result["amount_tfuel"], 2.0)
        decoded = tx.decode_signed_transfer(seen["raw"])
        self.assertEqual(decoded["nonce"], 5)
        self.assertEqual(decoded["value_wei"], 2 * 10**18)


if __name__ == "__main__":
    unittest.main()
