"""Signed TFUEL transfers on Theta mainnet (Ethereum-compatible legacy tx).

Pure Python secp256k1 (RFC 6979 deterministic ECDSA) + RLP + EIP-155, so a
transfer needs no web3/eth-account dependency and the private key never leaves
this process. Only the broadcast goes over the network, to the public Theta
Ethereum RPC.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

ETH_RPC = "https://eth-rpc-api.thetatoken.org/rpc"
CHAIN_ID = 361
GAS_LIMIT = 21000
# Theta's minimum gas price is 4000 Gwei; used only when eth_gasPrice is down.
FALLBACK_GAS_PRICE_WEI = 4_000_000_000_000
WEI_PER_TFUEL = 10**18

P = 2**256 - 2**32 - 977
N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
GX = 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798
GY = 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8
ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")


class TxError(ValueError):
    """A user-correctable transfer error. Messages are safe to show."""


# ---------------------------------------------------------------------------
# Keccak-256 (uses pycryptodome when present, tiny fallback otherwise)
# ---------------------------------------------------------------------------


def keccak256(data: bytes) -> bytes:
    try:
        from Crypto.Hash import keccak

        return keccak.new(digest_bits=256, data=data).digest()
    except Exception:
        return _keccak_py(data)


_RC = [
    0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000,
    0x000000000000808B, 0x0000000080000001, 0x8000000080008081, 0x8000000000008009,
    0x000000000000008A, 0x0000000000000088, 0x0000000080008009, 0x000000008000000A,
    0x000000008000808B, 0x800000000000008B, 0x8000000000008089, 0x8000000000008003,
    0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
    0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008,
]
_ROT = [
    [0, 36, 3, 41, 18], [1, 44, 10, 45, 2], [62, 6, 43, 15, 61],
    [28, 55, 25, 21, 56], [27, 20, 39, 8, 14],
]
_MASK = (1 << 64) - 1


def _rol(value: int, shift: int) -> int:
    return ((value << shift) | (value >> (64 - shift))) & _MASK


def _keccak_f(state: list[list[int]]) -> None:
    for rnd in range(24):
        c = [state[x][0] ^ state[x][1] ^ state[x][2] ^ state[x][3] ^ state[x][4] for x in range(5)]
        d = [c[(x - 1) % 5] ^ _rol(c[(x + 1) % 5], 1) for x in range(5)]
        for x in range(5):
            for y in range(5):
                state[x][y] ^= d[x]
        b = [[0] * 5 for _ in range(5)]
        for x in range(5):
            for y in range(5):
                b[y][(2 * x + 3 * y) % 5] = _rol(state[x][y], _ROT[x][y])
        for x in range(5):
            for y in range(5):
                state[x][y] = b[x][y] ^ ((~b[(x + 1) % 5][y]) & b[(x + 2) % 5][y])
        state[0][0] ^= _RC[rnd]


def _keccak_py(data: bytes) -> bytes:
    rate = 136
    padded = bytearray(data)
    padded.append(0x01)
    while len(padded) % rate:
        padded.append(0)
    padded[-1] |= 0x80
    state = [[0] * 5 for _ in range(5)]
    for offset in range(0, len(padded), rate):
        block = padded[offset : offset + rate]
        for index in range(rate // 8):
            lane = int.from_bytes(block[index * 8 : index * 8 + 8], "little")
            state[index % 5][index // 5] ^= lane
        _keccak_f(state)
    out = bytearray()
    for index in range(4):
        out += state[index % 5][index // 5].to_bytes(8, "little")
    return bytes(out)


# ---------------------------------------------------------------------------
# secp256k1
# ---------------------------------------------------------------------------


def _point_add(p1: tuple[int, int] | None, p2: tuple[int, int] | None) -> tuple[int, int] | None:
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1 = p1
    x2, y2 = p2
    if x1 == x2 and (y1 + y2) % P == 0:
        return None
    if p1 == p2:
        lam = (3 * x1 * x1) * pow(2 * y1, P - 2, P) % P
    else:
        lam = (y2 - y1) * pow((x2 - x1) % P, P - 2, P) % P
    x3 = (lam * lam - x1 - x2) % P
    y3 = (lam * (x1 - x3) - y1) % P
    return x3, y3


def _point_mul(k: int, point: tuple[int, int] = (GX, GY)) -> tuple[int, int] | None:
    result = None
    addend: tuple[int, int] | None = point
    while k:
        if k & 1:
            result = _point_add(result, addend)
        addend = _point_add(addend, addend)
        k >>= 1
    return result


def _int2octets(value: int) -> bytes:
    return value.to_bytes(32, "big")


def _bits2int(data: bytes) -> int:
    return int.from_bytes(data, "big")


def _rfc6979_k(private_int: int, digest: bytes) -> int:
    x = _int2octets(private_int)
    h1 = hashlib.sha256(digest).digest()
    z = _bits2int(h1) % N
    v = b"\x01" * 32
    k = b"\x00" * 32
    k = hmac.new(k, v + b"\x00" + x + _int2octets(z), hashlib.sha256).digest()
    v = hmac.new(k, v, hashlib.sha256).digest()
    k = hmac.new(k, v + b"\x01" + x + _int2octets(z), hashlib.sha256).digest()
    v = hmac.new(k, v, hashlib.sha256).digest()
    while True:
        v = hmac.new(k, v, hashlib.sha256).digest()
        candidate = _bits2int(v)
        if 1 <= candidate < N:
            return candidate
        k = hmac.new(k, v + b"\x00", hashlib.sha256).digest()
        v = hmac.new(k, v, hashlib.sha256).digest()


def sign_digest(private_key: bytes, digest: bytes) -> tuple[int, int, int]:
    """Return (r, s, recovery_id) with low-S normalization."""
    if len(private_key) != 32:
        raise TxError("private key must be 32 bytes")
    private_int = int.from_bytes(private_key, "big")
    if not 1 <= private_int < N:
        raise TxError("private key is outside the secp256k1 range")
    z = _bits2int(digest)
    k = _rfc6979_k(private_int, digest)
    point = _point_mul(k)
    if point is None:
        raise TxError("invalid signing nonce")
    rx, ry = point
    r = rx % N
    if r == 0:
        raise TxError("invalid signature r")
    s = (pow(k, N - 2, N) * (z + r * private_int)) % N
    if s == 0:
        raise TxError("invalid signature s")
    recid = (ry & 1) | (2 if rx >= N else 0)
    if s > N // 2:
        s = N - s
        recid ^= 1
    return r, s, recid


def public_key_to_address(public_x: int, public_y: int) -> str:
    return "0x" + keccak256(public_x.to_bytes(32, "big") + public_y.to_bytes(32, "big"))[-20:].hex()


def private_key_to_address(private_key: bytes) -> str:
    point = _point_mul(int.from_bytes(private_key, "big"))
    if point is None:
        raise TxError("invalid private key")
    return public_key_to_address(*point)


def recover_address(digest: bytes, r: int, s: int, recid: int) -> str:
    """Recover the signer address from a signature (used by tests)."""
    x = r + (recid // 2) * N
    if x >= P:
        raise TxError("invalid recovery id")
    alpha = (pow(x, 3, P) + 7) % P
    beta = pow(alpha, (P + 1) // 4, P)
    if pow(beta, 2, P) != alpha:
        raise TxError("point not on curve")
    y = beta if (beta % 2 == (recid & 1)) else P - beta
    z = _bits2int(digest)
    r_inv = pow(r, N - 2, N)
    point = _point_add(_point_mul((s * r_inv) % N, (x, y)), _point_mul(((-z * r_inv) % N) % N, (GX, GY)))
    if point is None:
        raise TxError("recovered point at infinity")
    return public_key_to_address(*point)


# ---------------------------------------------------------------------------
# RLP + EIP-155 transaction
# ---------------------------------------------------------------------------


def _int_to_bytes(value: int) -> bytes:
    if value < 0:
        raise TxError("negative integer in transaction")
    if value == 0:
        return b""
    return value.to_bytes((value.bit_length() + 7) // 8, "big")


def _rlp_encode(item: Any) -> bytes:
    if isinstance(item, int):
        item = _int_to_bytes(item)
    if isinstance(item, str):
        item = bytes.fromhex(item[2:] if item.startswith("0x") else item)
    if isinstance(item, (bytes, bytearray)):
        data = bytes(item)
        if len(data) == 1 and data[0] < 0x80:
            return data
        if len(data) <= 55:
            return bytes([0x80 + len(data)]) + data
        length = _int_to_bytes(len(data))
        return bytes([0xB7 + len(length)]) + length + data
    if isinstance(item, (list, tuple)):
        payload = b"".join(_rlp_encode(entry) for entry in item)
        if len(payload) <= 55:
            return bytes([0xC0 + len(payload)]) + payload
        length = _int_to_bytes(len(payload))
        return bytes([0xF7 + len(length)]) + length + payload
    raise TxError(f"cannot RLP-encode {type(item).__name__}")


def _rlp_decode(data: bytes) -> Any:
    def decode_at(offset: int) -> tuple[Any, int]:
        prefix = data[offset]
        if prefix < 0x80:
            return data[offset : offset + 1], offset + 1
        if prefix <= 0xB7:
            size = prefix - 0x80
            return data[offset + 1 : offset + 1 + size], offset + 1 + size
        if prefix <= 0xBF:
            size_len = prefix - 0xB7
            size = int.from_bytes(data[offset + 1 : offset + 1 + size_len], "big")
            start = offset + 1 + size_len
            return data[start : start + size], start + size
        if prefix <= 0xF7:
            size = prefix - 0xC0
            return decode_list(offset + 1, offset + 1 + size)
        size_len = prefix - 0xF7
        size = int.from_bytes(data[offset + 1 : offset + 1 + size_len], "big")
        start = offset + 1 + size_len
        return decode_list(start, start + size)

    def decode_list(start: int, end: int) -> tuple[list[Any], int]:
        items = []
        cursor = start
        while cursor < end:
            item, cursor = decode_at(cursor)
            items.append(item)
        return items, end

    value, _ = decode_at(0)
    return value


def normalize_address(value: str) -> str:
    text = str(value or "").strip()
    if not ADDRESS_RE.match(text):
        raise TxError("destination must be a 0x-prefixed 40-hex Theta address")
    return text.lower()


def tfuel_to_wei(amount: float | str | Decimal) -> int:
    try:
        decimal = Decimal(str(amount))
    except (InvalidOperation, ValueError) as exc:
        raise TxError("amount is not a number") from exc
    if decimal <= 0:
        raise TxError("amount must be greater than zero")
    wei = int(decimal * WEI_PER_TFUEL)
    if wei <= 0:
        raise TxError("amount is below 1 wei")
    return wei


def sign_transfer(
    private_key: bytes,
    to: str,
    amount_tfuel: float | str | Decimal,
    nonce: int,
    gas_price_wei: int | None = None,
    gas_limit: int = GAS_LIMIT,
    chain_id: int = CHAIN_ID,
) -> dict[str, Any]:
    """Build and sign an EIP-155 legacy TFUEL transfer. No network calls."""
    destination = normalize_address(to)
    value_wei = tfuel_to_wei(amount_tfuel)
    gas_price = int(gas_price_wei if gas_price_wei is not None else FALLBACK_GAS_PRICE_WEI)
    unsigned = [nonce, gas_price, gas_limit, bytes.fromhex(destination[2:]), value_wei, b"", chain_id, 0, 0]
    digest = keccak256(_rlp_encode(unsigned))
    r, s, recid = sign_digest(private_key, digest)
    v = recid + 35 + 2 * chain_id
    signed = [nonce, gas_price, gas_limit, bytes.fromhex(destination[2:]), value_wei, b"", v, r, s]
    raw = _rlp_encode(signed)
    return {
        "raw": "0x" + raw.hex(),
        "hash": "0x" + keccak256(raw).hex(),
        "to": destination,
        "value_wei": value_wei,
        "amount_tfuel": value_wei / WEI_PER_TFUEL,
        "nonce": int(nonce),
        "gas_price_wei": gas_price,
        "gas_limit": int(gas_limit),
        "chain_id": chain_id,
        "v": v,
        "r": r,
        "s": s,
        "signer": private_key_to_address(private_key),
    }


def decode_signed_transfer(raw_hex: str) -> dict[str, Any]:
    """Decode a signed raw tx back to its fields (tests and diagnostics)."""
    raw = bytes.fromhex(raw_hex[2:] if raw_hex.startswith("0x") else raw_hex)
    fields = _rlp_decode(raw)
    if not isinstance(fields, list) or len(fields) != 9:
        raise TxError("signed transaction must have 9 fields")
    nonce, gas_price, gas_limit, to_bytes, value, data, v, r, s = fields

    def as_int(chunk: bytes) -> int:
        return int.from_bytes(chunk, "big") if chunk else 0

    chain_id = (as_int(v) - 35) // 2 if as_int(v) >= 35 else None
    recid = (as_int(v) - 35) % 2 if chain_id is not None else None
    return {
        "nonce": as_int(nonce),
        "gas_price_wei": as_int(gas_price),
        "gas_limit": as_int(gas_limit),
        "to": "0x" + (to_bytes or b"").hex(),
        "value_wei": as_int(value),
        "data": bytes(data or b"").hex(),
        "v": as_int(v),
        "r": as_int(r),
        "s": as_int(s),
        "chain_id": chain_id,
        "recovery_id": recid,
        "hash": "0x" + keccak256(raw).hex(),
    }


# ---------------------------------------------------------------------------
# Network
# ---------------------------------------------------------------------------


def rpc(method: str, params: list[Any], timeout: float = 10.0) -> Any:
    payload = {"jsonrpc": "2.0", "method": method, "params": params, "id": 1}
    request = urllib.request.Request(
        ETH_RPC,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "hermes-theta-edge-node/0.4"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = json.loads(response.read().decode("utf-8"))
    if body.get("error"):
        error = body["error"]
        message = error.get("message") if isinstance(error, dict) else str(error)
        raise TxError(f"{method}: {message}")
    return body.get("result")


def pending_nonce(address: str) -> int:
    address = normalize_address(address)
    try:
        result = rpc("eth_getTransactionCount", [address, "pending"])
    except TxError:
        result = rpc("eth_getTransactionCount", [address, "latest"])
    return int(str(result), 16)


def gas_price_wei() -> int:
    try:
        value = int(str(rpc("eth_gasPrice", [])), 16)
        return value if value > 0 else FALLBACK_GAS_PRICE_WEI
    except Exception:
        return FALLBACK_GAS_PRICE_WEI


def broadcast(raw_hex: str) -> str:
    tx_hash = rpc("eth_sendRawTransaction", [raw_hex])
    return str(tx_hash)


def receipt(tx_hash: str) -> dict[str, Any] | None:
    try:
        return rpc("eth_getTransactionReceipt", [tx_hash], timeout=8.0)
    except Exception:
        return None


def send_tfuel(private_key: bytes, to: str, amount_tfuel: float | str | Decimal) -> dict[str, Any]:
    """Sign and broadcast a TFUEL transfer. Returns the hash and cost fields."""
    signer = private_key_to_address(private_key)
    nonce = pending_nonce(signer)
    price = gas_price_wei()
    signed = sign_transfer(private_key, to, amount_tfuel, nonce, gas_price_wei=price)
    tx_hash = broadcast(signed["raw"])
    return {
        "ok": True,
        "tx_hash": tx_hash,
        "from": signer,
        "to": signed["to"],
        "amount_tfuel": signed["amount_tfuel"],
        "nonce": signed["nonce"],
        "gas_price_wei": signed["gas_price_wei"],
        "gas_limit": signed["gas_limit"],
        "fee_tfuel": signed["gas_price_wei"] * signed["gas_limit"] / WEI_PER_TFUEL,
        "at": datetime.now(timezone.utc).isoformat(),
    }
