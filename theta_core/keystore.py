"""Theta Edge Node keystore: locate, read, decrypt and verify a web3 v3 keystore.

The node's internal wallet is created by the Edge Node app. Its keystore lives
under the app's data folder on Windows and under ~/.edgelauncher on Docker.
This module never logs or persists a private key.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any

from Crypto.Hash import keccak
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

CURVE_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
STEM_RE = re.compile(r"^[0-9a-fA-F]{40}$")


class KeystoreError(ValueError):
    """A user-correctable keystore error. Messages are safe to show in the pane."""


def _keccak(data: bytes) -> str:
    return keccak.new(digest_bits=256, data=data).hexdigest()


def private_key_to_address(private_key: bytes) -> str:
    if len(private_key) != 32:
        raise KeystoreError("private key must be 32 bytes")
    value = int.from_bytes(private_key, "big")
    if not 1 <= value < CURVE_N:
        raise KeystoreError("private key is outside the secp256k1 range")
    key = ec.derive_private_key(value, ec.SECP256K1())
    numbers = key.public_key().public_numbers()
    uncompressed = b"\x04" + numbers.x.to_bytes(32, "big") + numbers.y.to_bytes(32, "big")
    digest = keccak.new(digest_bits=256, data=uncompressed[1:]).digest()
    return "0x" + digest[-20:].hex()


def _keystore_candidates() -> list[Path]:
    appdata = Path(os.environ.get("APPDATA", ""))
    profile = Path(os.environ.get("USERPROFILE", ""))
    return [
        # 5.2.x Windows app: edgecore/mainnet/key/encrypted/<address> (no .json suffix)
        appdata / "Theta Edge Node" / "ThetaEdgeNode" / "edgecore" / "mainnet" / "key" / "encrypted",
        appdata / "Theta Edge Node" / "ThetaEdgeNode" / "edgecore" / "key" / "encrypted",
        appdata / "Theta Edge Node" / "ThetaEdgeNode" / "edgeencoder" / "key" / "encrypted",
        appdata / "Theta Edge Node" / "edgecore" / "key" / "encrypted",
        profile / ".edgelauncher" / "edgecore" / "key" / "encrypted",
    ]


def keystore_dir() -> Path:
    override = os.environ.get("THETA_KEYSTORE_DIR")
    if override:
        return Path(override)
    candidates = _keystore_candidates()
    for candidate in candidates:
        if candidate.is_dir() and any(_looks_like_keystore(entry) for entry in _iter_files(candidate)):
            return candidate
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


def _iter_files(directory: Path):
    try:
        return [entry for entry in directory.iterdir() if entry.is_file() and entry.stat().st_size <= 5_000_000]
    except OSError:
        return []


def _looks_like_keystore(path: Path) -> bool:
    try:
        read_keystore(path)
        return True
    except (OSError, KeystoreError):
        return False


def stored_dir() -> Path:
    """Plugin-owned copy of the keystore, under plugin-data/theta-edge-node/keystore."""
    from . import state

    return state.data_dir() / "keystore"


def _search_dirs() -> list[Path]:
    override = os.environ.get("THETA_KEYSTORE_DIR")
    if override:
        return [Path(override)]
    dirs: list[Path] = []
    for candidate in _keystore_candidates():
        if candidate.is_dir() and candidate not in dirs:
            dirs.append(candidate)
    stored = stored_dir()
    if stored.is_dir():
        dirs.append(stored)
    return dirs


def _normalize_address(value: str) -> str:
    cleaned = str(value or "").strip()
    if cleaned.startswith(("0x", "0X")):
        cleaned = cleaned[2:]
    if not STEM_RE.match(cleaned):
        raise KeystoreError("invalid Theta address")
    return "0x" + cleaned.lower()


def read_keystore(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise KeystoreError(f"cannot read keystore: {exc}") from exc
    if not isinstance(data, dict):
        raise KeystoreError("keystore is not a JSON object")
    crypto = data.get("crypto") or data.get("Crypto")
    if not isinstance(crypto, dict):
        raise KeystoreError("keystore has no crypto section")
    return data


def keystore_address(path: Path) -> str:
    try:
        data = read_keystore(path)
        address = data.get("address")
        if address:
            return _normalize_address(str(address))
    except KeystoreError:
        pass
    if STEM_RE.match(path.name):
        return "0x" + path.name.lower()
    raise KeystoreError("keystore address is missing")


def latest_keystore() -> Path | None:
    # Priority: the live edgecore mainnet dir, then the plugin's stored backup,
    # then the other copies the app writes (edgeencoder/edgerenderer share the
    # same wallet). Within one directory the newest file wins.
    override = os.environ.get("THETA_KEYSTORE_DIR")
    if override:
        priority = {Path(override): 0}
    else:
        priority = {}
        node_dirs = [p for p in _keystore_candidates() if p.is_dir()]
        for index, directory in enumerate(node_dirs):
            priority[directory] = index
        priority[stored_dir()] = len(node_dirs) + 1
    candidates: list[tuple[int, float, Path]] = []
    for directory in _search_dirs():
        rank = priority.get(directory, 99)
        for entry in _iter_files(directory):
            try:
                read_keystore(entry)
                candidates.append((rank, entry.stat().st_mtime, entry))
            except (OSError, KeystoreError):
                continue
    if not candidates:
        return None
    # Lowest rank first, newest within rank.
    best = min(candidates, key=lambda row: (row[0], -row[1]))
    return best[2]


def decrypt_keystore(blob: dict[str, Any], password: str) -> bytes:
    crypto = blob.get("crypto") or blob.get("Crypto")
    if not isinstance(crypto, dict):
        raise KeystoreError("keystore has no crypto section")
    if not password:
        raise KeystoreError("password is required")

    kdf = str(crypto.get("kdf") or "scrypt").lower()
    params = crypto.get("kdfparams") or {}
    password_bytes = password.encode("utf-8")
    try:
        if kdf == "scrypt":
            n = int(params.get("n") or 262144)
            r = int(params.get("r") or 8)
            p = int(params.get("p") or 1)
            dklen = int(params.get("dklen") or 32)
            salt = bytes.fromhex(str(params.get("salt") or ""))
            maxmem = max(128 * n * r + 16 * 1024 * 1024, 64 * 1024 * 1024)
            derived = hashlib.scrypt(
                password_bytes, salt=salt, n=n, r=r, p=p, dklen=dklen, maxmem=maxmem
            )
        elif kdf == "pbkdf2":
            iterations = int(params.get("c") or 262144)
            dklen = int(params.get("dklen") or 32)
            salt = bytes.fromhex(str(params.get("salt") or ""))
            derived = hashlib.pbkdf2_hmac("sha256", password_bytes, salt, iterations, dklen)
        else:
            raise KeystoreError(f"unsupported keystore KDF: {kdf}")

        cipher_name = str(crypto.get("cipher") or "aes-128-ctr").lower()
        if cipher_name != "aes-128-ctr":
            raise KeystoreError(f"unsupported keystore cipher: {cipher_name}")
        iv = bytes.fromhex(str((crypto.get("cipherparams") or {}).get("iv") or ""))
        ciphertext = bytes.fromhex(str(crypto.get("ciphertext") or ""))
        mac = str(crypto.get("mac") or "").lower().removeprefix("0x")
    except (TypeError, ValueError) as exc:
        raise KeystoreError("keystore parameters are malformed") from exc

    expected_mac = _keccak(derived[16:32] + ciphertext)
    if mac != expected_mac:
        raise KeystoreError("wrong password or corrupt keystore")

    decryptor = Cipher(algorithms.AES(derived[:16]), modes.CTR(iv)).decryptor()
    private_key = decryptor.update(ciphertext) + decryptor.finalize()
    if len(private_key) != 32:
        raise KeystoreError("decrypted key has the wrong length")

    address = blob.get("address")
    if address and private_key_to_address(private_key).lower() != _normalize_address(str(address)):
        raise KeystoreError("keystore address does not match the decrypted key")
    return private_key


def encrypt_keystore(private_key: bytes, password: str, n: int = 2**15) -> dict[str, Any]:
    """Create a standard web3 v3 keystore. Used by tests and by the export path."""
    if len(password) < 8:
        raise KeystoreError("password must be at least 8 characters")
    address = private_key_to_address(private_key)
    salt = os.urandom(32)
    iv = os.urandom(16)
    maxmem = max(128 * n * 8 + 16 * 1024 * 1024, 64 * 1024 * 1024)
    derived = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=n, r=8, p=1, dklen=32, maxmem=maxmem
    )
    encryptor = Cipher(algorithms.AES(derived[:16]), modes.CTR(iv)).encryptor()
    ciphertext = encryptor.update(private_key) + encryptor.finalize()
    mac = _keccak(derived[16:32] + ciphertext)
    return {
        "version": 3,
        "id": uuid.uuid4().hex,
        "address": address[2:],
        "crypto": {
            "cipher": "aes-128-ctr",
            "cipherparams": {"iv": iv.hex()},
            "ciphertext": ciphertext.hex(),
            "kdf": "scrypt",
            "kdfparams": {"dklen": 32, "n": n, "r": 8, "p": 1, "salt": salt.hex()},
            "mac": mac,
        },
    }


def downloads_dir() -> Path:
    override = os.environ.get("THETA_DOWNLOADS_DIR")
    if override:
        return Path(override)
    return Path(os.environ.get("USERPROFILE", "")) / "Downloads"


def scan_downloads(max_age_days: int = 7) -> dict[str, Any] | None:
    """Find the newest keystore-looking JSON in Downloads. Never reads key material."""
    directory = downloads_dir()
    if not directory.is_dir():
        return None
    cutoff = time.time() - max_age_days * 86400
    candidates: list[tuple[float, Path, str]] = []
    for entry in directory.iterdir():
        try:
            if not entry.is_file() or entry.stat().st_size > 5_000_000:
                continue
            if entry.stat().st_mtime < cutoff:
                continue
            blob = read_keystore(entry)
            address = keystore_address(entry)
            candidates.append((entry.stat().st_mtime, entry, address))
        except (OSError, KeystoreError):
            continue
        _ = blob  # read_keystore already validated the shape
    if not candidates:
        return None
    modified, path, address = max(candidates, key=lambda row: row[0])
    return {"path": str(path), "address": address, "modified": int(modified)}


# ---------------------------------------------------------------------------
# Keystore backup and Hermes credential-vault storage
# ---------------------------------------------------------------------------

VAULT_ORIGIN = "https://theta-edge-node.local"


def _restrict_to_current_user(directory: Path) -> None:
    """Best-effort: strip inherited ACLs on the stored keystore folder (Windows)."""
    if os.name != "nt":
        try:
            os.chmod(directory, 0o700)
        except OSError:
            pass
        return
    user = os.environ.get("USERNAME", "")
    if not user:
        return
    try:
        import subprocess

        subprocess.run(
            ["icacls", str(directory), "/inheritance:r", "/grant:r", f"{user}:(OI)(CI)F"],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except Exception:
        pass


def store_keystore(source: Path | None = None) -> dict[str, Any]:
    """Copy the node's keystore into plugin data with a user-only ACL.

    The copy is the plugin's own backup: it keeps wallet access working if the
    node app is reinstalled or moved, and it is the only keystore the plugin
    decrypts once stored. Never logs or returns key material.
    """
    src = source or latest_keystore()
    if src is None:
        raise KeystoreError("no Edge Node keystore found")
    blob = read_keystore(src)
    address = keystore_address(src)
    target_dir = stored_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{address}.json"
    temporary = target.with_name(target.name + ".tmp")
    temporary.write_text(json.dumps(blob, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(temporary, target)
    _restrict_to_current_user(target_dir)
    return {"stored": True, "address": address, "path": str(target), "source": str(src)}


def stored_keystore() -> Path | None:
    for entry in _iter_files(stored_dir()):
        if _looks_like_keystore(entry):
            return entry
    return None


def _vault_store():
    try:
        from agent.vault_store import get_vault_store
    except Exception as exc:  # noqa: BLE001 - outside Hermes or vault unavailable
        raise KeystoreError("Hermes credential vault is unavailable") from exc
    return get_vault_store()


def _vault_item(store, address: str) -> dict[str, Any] | None:
    target = address.strip().lower()
    if not target:
        return None
    try:
        items = store.list_items()
    except Exception:
        return None
    for meta in items:
        try:
            data = meta.to_dict() if hasattr(meta, "to_dict") else dict(meta)
        except Exception:
            continue
        if (
            str(data.get("kind") or "") == "login"
            and str(data.get("origin") or "").rstrip("/").lower() == VAULT_ORIGIN
            and str(data.get("identifier") or "").strip().lower() == target
        ):
            return data
    return None


def vault_has_password(address: str) -> bool:
    try:
        store = _vault_store()
    except KeystoreError:
        return False
    return _vault_item(store, address) is not None


def vault_save_password(address: str, password: str) -> dict[str, Any]:
    """Save the node-wallet password as a login item in the Hermes vault.

    The vault encrypts the password at rest with the local vault key; it is
    never written to plugin-data, settings or logs.
    """
    if not password:
        raise KeystoreError("password is required")
    address = _normalize_address(address)
    store = _vault_store()
    existing = _vault_item(store, address)
    label = f"Theta Edge Node wallet {address[:6]}…{address[-4:]}"
    secret = {"identifier_type": "username", "identifier": address, "password": password}
    if existing:
        store.update_item(str(existing["id"]), label=label, origin=VAULT_ORIGIN, secret=secret)
        return {"saved": True, "updated": True, "item_id": existing["id"]}
    meta = store.add_item(kind="login", label=label, secret=secret, origin=VAULT_ORIGIN)
    item_id = meta.id if hasattr(meta, "id") else str(meta.to_dict().get("id") or "")
    return {"saved": True, "updated": False, "item_id": item_id}


def vault_get_password(address: str) -> str:
    store = _vault_store()
    item = _vault_item(store, address)
    if not item:
        raise KeystoreError("no saved wallet password in the Hermes vault")
    secret = store.resolve_secret(str(item["id"]))
    password = str(secret.get("password") or "")
    if not password:
        raise KeystoreError("saved wallet password is empty")
    return password


def vault_forget_password(address: str) -> bool:
    store = _vault_store()
    item = _vault_item(store, address)
    if not item:
        return False
    return bool(store.remove_item(str(item["id"])))


def vault_status(address: str) -> dict[str, Any]:
    """Metadata only: whether the Hermes vault holds this wallet's login."""
    try:
        store = _vault_store()
    except KeystoreError as exc:
        return {"unlocked": False, "available": False, "error": str(exc)}
    item = _vault_item(store, address) if address else None
    return {
        "unlocked": item is not None,
        "available": True,
        "item_id": (item or {}).get("id", ""),
        "label": (item or {}).get("label", ""),
    }
