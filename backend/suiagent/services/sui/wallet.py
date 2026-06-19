"""SuiWallet — Ed25519 keypair management for Sui agents.

Generates or imports Ed25519 keypairs, derives Sui addresses via BLAKE2b,
and produces serialized signatures in Sui's required format.

Sui signature format:
    flag (1 byte, 0x00 for ed25519) || signature (64 bytes) || pubkey (32 bytes)

Sui intent signing:
    intent_scope (0x00) || intent_version (0x00) || app_id (0x00) || tx_digest (32 bytes)
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)


# Sui intent message prefix: IntentScope::TransactionData=0, IntentVersion::V0=0, AppId::Sui=0
_SUI_INTENT_PREFIX = bytes([0x00, 0x00, 0x00])

# Ed25519 key scheme flag for Sui
_ED25519_FLAG = 0x00


def _blake2b_32(data: bytes) -> bytes:
    """Shortcut for BLAKE2b with 32-byte output (matches Sui address length)."""
    return hashlib.blake2b(data, digest_size=32).digest()


@dataclass
class SuiWallet:
    """Holds an Ed25519 keypair and provides Sui address / signing operations.

    Usage::

        wallet = SuiWallet.generate()
        addr = wallet.address          # hex-encoded Sui address
        sig = wallet.sign_tx_digest(tx_digest_bytes)
        # pass sig to sui_executeTransactionBlock
    """

    private_key: Ed25519PrivateKey
    public_key: Ed25519PublicKey
    address: str  # 0x-prefixed hex Sui address

    @classmethod
    def generate(cls) -> SuiWallet:
        """Create a fresh random keypair."""
        sk = Ed25519PrivateKey.generate()
        return cls._from_keypair(sk)

    @classmethod
    def from_private_key_hex(cls, hex_key: str) -> SuiWallet:
        """Import from a 64-char (32-byte) hex private key."""
        raw = bytes.fromhex(hex_key.strip().replace("0x", ""))
        if len(raw) != 32:
            raise ValueError(f"Ed25519 private key must be 32 bytes, got {len(raw)}")
        sk = Ed25519PrivateKey.from_private_bytes(raw)
        return cls._from_keypair(sk)

    @classmethod
    def from_mnemonic(cls, mnemonic: str, derivation_path: str = "m/44'/784'/0'/0'/0'") -> SuiWallet:
        """Derive a Sui wallet from a BIP-39 mnemonic phrase.

        Requires the ``mnemonic`` package (``pip install mnemonic``).

        Sui uses BIP-44 with coin type 784 and ed25519.
        """
        from hashlib import pbkdf2_hmac

        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        seed = _mnemonic_to_seed(mnemonic)
        derived = _derive_path(seed, derivation_path)
        sk = Ed25519PrivateKey.from_private_bytes(derived[:32])
        return cls._from_keypair(sk)

    @classmethod
    def _from_keypair(cls, sk: Ed25519PrivateKey) -> SuiWallet:
        """Construct wallet from a private key."""
        pk = sk.public_key()
        # Raw 32-byte public key
        pk_raw = pk.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        # Sui address: blake2b(flag || pubkey)
        addr = "0x" + _blake2b_32(bytes([_ED25519_FLAG]) + pk_raw).hex()
        return cls(private_key=sk, public_key=pk, address=addr)

    def export_private_key_hex(self) -> str:
        """Return the 32-byte private key as a hex string."""
        raw = self.private_key.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
        return raw.hex()

    def public_key_hex(self) -> str:
        """Return the 32-byte public key as a hex string."""
        return self.public_key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        ).hex()

    def sign_tx_digest(self, tx_digest: bytes) -> str:
        """Sign a 32-byte transaction digest and return Sui's base64-encoded signature.

        The digest is the BLAKE2b-256 hash of the BCS-serialized TransactionData.
        Returns the base64-encoded signature string suitable for
        ``sui_executeTransactionBlock``.
        """
        if len(tx_digest) != 32:
            raise ValueError(f"tx_digest must be 32 bytes, got {len(tx_digest)}")

        # Sign the intent message, not the raw digest
        intent_msg = _SUI_INTENT_PREFIX + tx_digest
        sig = self.private_key.sign(intent_msg)  # 64 bytes
        pk_raw = self.public_key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        # Serialized signature: flag || sig || pubkey
        serialized = bytes([_ED25519_FLAG]) + sig + pk_raw
        import base64
        return base64.b64encode(serialized).decode()

    def sign_personal_message(self, message: bytes) -> list[str]:
        """Sign an arbitrary message (for off-chain auth). Returns [sig_b64, pk_b64]."""
        sig = self.private_key.sign(message)
        import base64
        return [base64.b64encode(sig).decode(), self.public_key_hex()]

    def to_dict(self) -> dict[str, str]:
        """Serializable representation (excludes private key for safety)."""
        return {"address": self.address, "public_key": self.public_key_hex()}


def _mnemonic_to_seed(mnemonic_str: str, passphrase: str = "") -> bytes:
    """BIP-39 mnemonic to 64-byte seed."""
    try:
        from mnemonic import Mnemonic as MnemonicLib

        mnemo = MnemonicLib("english")
        if not mnemo.check(mnemonic_str):
            raise ValueError("Invalid mnemonic checksum")
        return mnemo.to_seed(mnemonic_str, passphrase=passphrase)
    except ImportError:
        raise ImportError(
            "The 'mnemonic' package is required for mnemonic support. "
            "Install it with: pip install mnemonic"
        ) from None


def _derive_path(seed: bytes, path: str) -> bytes:
    """Minimal BIP-32 / SLIP-0010 derivation for ed25519.

    Sui uses ed25519 with SLIP-0010 (not secp256k1 BIP-32).
    This implements the hardened-only derivation required by ed25519.
    """
    import hmac

    def _split_path(p: str) -> list[int]:
        parts = p.split("/")
        if parts[0].lower() == "m":
            parts = parts[1:]
        return [int(part.rstrip("'")) | 0x8000_0000 for part in parts]

    indices = _split_path(path)

    # Master key: I = HMAC-SHA512("ed25519 seed", seed)
    key = b"ed25519 seed"
    data = seed
    I = hmac.new(key, data, hashlib.sha512).digest()
    kL = I[:32]  # left 32 bytes = key
    c = I[32:]  # right 32 bytes = chain code

    for idx in indices:
        # Hardened derivation: HMAC-SHA512(c, 0x00 || kL || idx_be)
        idx_be = idx.to_bytes(4, "big")
        I = hmac.new(c, b"\x00" + kL + idx_be, hashlib.sha512).digest()
        kL = I[:32]
        c = I[32:]

    return kL
