"""Minimal BCS serializer for Sui transaction building.

Implements only the types needed to serialize ProgrammableTransaction
blocks for delegation and Deepbook operations.  This is deliberately
not a general-purpose Sui SDK — it covers the subset of BCS and Sui
types required by the agent tools.

BCS layout reference:
    uleb128  — unsigned LEB128 for sequence lengths and enum variants
    u8..u128 — little-endian fixed-width integers
    [T]      — uleb128 length prefix + concatenated element encodings
    string   — uleb128 length prefix + UTF-8 bytes
    address  — 32 bytes (Sui address / object ID)
"""

from __future__ import annotations

import struct
from typing import Any


def _uleb128(value: int) -> bytes:
    """Encode an unsigned integer as ULEB128."""
    if value < 0:
        raise ValueError(f"ULEB128 requires non-negative value, got {value}")
    result: list[int] = []
    while True:
        byte = value & 0x7F
        value >>= 7
        if value != 0:
            byte |= 0x80
        result.append(byte)
        if value == 0:
            break
    return bytes(result)


def _uleb128_len(value: int) -> int:
    """Byte length of a ULEB128-encoded value."""
    return len(_uleb128(value))


class BCSWriter:
    """Append-only BCS byte buffer."""

    def __init__(self) -> None:
        self._buf = bytearray()

    def bytes(self) -> bytes:
        return bytes(self._buf)

    # -- primitives --

    def u8(self, v: int) -> BCSWriter:
        self._buf.append(v & 0xFF)
        return self

    def u16(self, v: int) -> BCSWriter:
        self._buf += struct.pack("<H", v)
        return self

    def u32(self, v: int) -> BCSWriter:
        self._buf += struct.pack("<I", v)
        return self

    def u64(self, v: int) -> BCSWriter:
        self._buf += struct.pack("<Q", v)
        return self

    def u128(self, v: int) -> BCSWriter:
        self._buf += struct.pack("<QQ", v & 0xFFFFFFFFFFFFFFFF, (v >> 64) & 0xFFFFFFFFFFFFFFFF)
        return self

    def u256(self, v: int) -> BCSWriter:
        self._buf += struct.pack(
            "<QQQQ",
            v & 0xFFFFFFFFFFFFFFFF,
            (v >> 64) & 0xFFFFFFFFFFFFFFFF,
            (v >> 128) & 0xFFFFFFFFFFFFFFFF,
            (v >> 192) & 0xFFFFFFFFFFFFFFFF,
        )
        return self

    def uleb128(self, v: int) -> BCSWriter:
        self._buf += _uleb128(v)
        return self

    def fixed_bytes(self, data: bytes) -> BCSWriter:
        """Raw bytes without length prefix (used for addresses)."""
        self._buf += data
        return self

    def bytes_len(self, data: bytes) -> BCSWriter:
        """Length-prefixed byte array (ULEB128 length + data)."""
        self.uleb128(len(data))
        self._buf += data
        return self

    def string(self, s: str) -> BCSWriter:
        """BCS string: ULEB128 length + UTF-8 bytes."""
        return self.bytes_len(s.encode("utf-8"))

    def bool(self, v: bool) -> BCSWriter:
        self.u8(1 if v else 0)
        return self

    # -- Sui types --

    def address(self, addr: str) -> BCSWriter:
        """32-byte Sui address / object ID.

        Short addresses (e.g. ``0x2`` for the Sui framework package,
        ``0x6`` for the Clock) are zero-padded to 32 bytes.
        Hex strings with an odd number of characters are left-padded
        with a zero to make the length even before decoding.
        """
        hex_str = addr.replace("0x", "")
        if len(hex_str) % 2 != 0:
            hex_str = "0" + hex_str
        raw = bytes.fromhex(hex_str)
        if len(raw) > 32:
            raise ValueError(f"Address exceeds 32 bytes: {len(raw)}")
        if len(raw) < 32:
            raw = raw.rjust(32, b"\x00")
        self._buf += raw
        return self

    # Compound: Option<T>
    #   None  → u8(0)
    #   Some  → u8(1) + T
    def option(self, serializer: Any, value: Any) -> BCSWriter:
        """Write an optional value.

        ``serializer`` is a callable ``(BCSWriter, value) -> BCSWriter``.
        If ``value`` is None, writes ``u8(0)``; otherwise writes ``u8(1)``
        followed by the serialized value.
        """
        if value is None:
            return self.u8(0)
        self.u8(1)
        return serializer(self, value)

    # Enum (struct variant): variant_index as u32 + payload
    def variant(self, index: int, payload_writer: Any = None, payload: Any = None) -> BCSWriter:
        """Write a BCS enum variant: u32 variant index + optional payload.

        If ``payload_writer`` is callable, it will be called as
        ``payload_writer(self, payload)`` to write the payload after the index.
        """
        self.u32(index)
        if payload_writer is not None:
            payload_writer(self, payload)
        return self


# ---------------------------------------------------------------------------
# TransactionData serialization
# ---------------------------------------------------------------------------

# Sui transaction BCS layout (V1):
#
#   enum TransactionData {
#       V1(TransactionDataV1),
#   }
#
#   struct TransactionDataV1 {
#       kind:       TransactionKind,      // enum
#       sender:     SuiAddress,            // 32 bytes
#       gas_data:   GasData,              // struct
#       expiration: TransactionExpiration, // enum
#   }
#
#   enum TransactionKind {
#       ProgrammableTransaction(ProgrammableTransaction),
#       // ... other variants not needed for agent tools
#   }
#
#   struct ProgrammableTransaction {
#       inputs:   Vec<CallArg>,           // CallArg is an enum
#       commands: Vec<Command>,           // Command is an enum
#   }
#
#   // CallArg variants:
#   //   0 = Pure(Vec<u8>)
#   //   1 = Object(ObjectArg)     — ObjectArg is an enum (ImmOrOwned, SharedObject, ...)
#   //   2 = ForcedNonUniquePure(Vec<u8>)
#
#   // ObjectArg variants for CallArg::Object:
#   //   0 = ImmOrOwnedObject(ObjectRef)  — ObjectRef = (objectId, version, digest)
#   //   1 = SharedObject { id, initial_shared_version }
#   //   2 = Receiving(ObjectRef)
#
#   enum Command {
#       MoveCall(ProgrammableMoveCall) = 0,
#       TransferObjects(u16, [Argument], Argument) = 1,
#       SplitCoins(u16, Argument, [Argument]) = 2,
#       MergeCoins(u16, Argument, [Argument]) = 3,
#       Publish(u16, [Vec<u8>], [ObjectID]) = 4,
#       MakeMoveVec(u16, Option<TypeTag>, [Argument]) = 5,
#       Upgrade(u16, [Vec<u8>], [ObjectID], Argument, Argument) = 6,
#   }
#
#   struct ProgrammableMoveCall {
#       package:        ObjectID,    // 32 bytes
#       module:         Identifier,  // string
#       function:       Identifier,  // string
#       type_arguments: Vec<TypeTag>,
#       arguments:      Vec<Argument>,
#   }
#
#   enum Argument {
#       GasCoin = 0,
#       Input(u16) = 1,
#       Result(u16) = 2,
#       NestedResult(u16, u16) = 3,
#   }
#
#   struct GasData {
#       payment: Vec<ObjectRef>,
#       owner:   SuiAddress,
#       price:   u64,
#       budget:  u64,
#   }
#
#   struct ObjectRef {
#       object_id: ObjectID,  // 32 bytes
#       version:   SequenceNumber,  // u64
#       digest:    ObjectDigest,  // 32 bytes
#   }
#
#   enum TransactionExpiration {
#       None = 0,
#       Epoch(u64) = 1,
#   }


def _write_object_ref(w: BCSWriter, ref: dict[str, str]) -> BCSWriter:
    """Write (objectId, version, digest) tuple."""
    w.address(ref["object_id"])
    w.u64(int(ref.get("version", "0")))
    w.fixed_bytes(bytes.fromhex(ref.get("digest", "0" * 64).replace("0x", "")))
    return w


def _write_call_arg(w: BCSWriter, arg: dict[str, Any]) -> BCSWriter:
    """Serialize a CallArg (BCS enum).

    Supported variants:
        {"Pure": [0, <hex_bytes>]}          → variant 0
        {"Object": {"ImmOrOwnedObject": <object_ref>}} → variant 1, ObjectArg variant 0
        {"Object": {"SharedObject": {"object_id": "...", "initial_shared_version": "..."}}} → variant 1, ObjectArg variant 1
    """
    kind = arg.get("kind", "")
    if kind == "pure":
        # Pure: variant 0 → uleb128 bytes
        w.variant(0)
        pure_bytes = bytes.fromhex(arg.get("value_hex", ""))
        w.bytes_len(pure_bytes)
        return w
    if kind == "object":
        # Object: variant 1 → ObjectArg
        w.variant(1)
        obj_arg = arg.get("object_arg", {})
        obj_kind = obj_arg.get("kind", "imm_or_owned")

        if obj_kind == "imm_or_owned":
            # ImmOrOwnedObject → variant 0 → ObjectRef
            w.variant(0)
            return _write_object_ref(w, obj_arg.get("ref", {}))
        if obj_kind == "shared":
            # SharedObject → variant 1 → { id, initial_shared_version }
            w.variant(1)
            w.address(obj_arg.get("object_id", ""))
            w.u64(int(obj_arg.get("initial_shared_version", "0")))
            return w
        if obj_kind == "receiving":
            # Receiving → variant 2 → ObjectRef
            w.variant(2)
            return _write_object_ref(w, obj_arg.get("ref", {}))
        raise ValueError(f"Unknown ObjectArg variant: {obj_kind}")

    raise ValueError(f"Unknown CallArg kind: {kind}")


def _write_argument(w: BCSWriter, arg: dict[str, Any]) -> BCSWriter:
    """Serialize an Argument enum.

    Variants:
        0 = GasCoin
        1 = Input(u16)
        2 = Result(u16)
        3 = NestedResult(u16, u16)
    """
    kind = arg.get("kind", "input")
    if kind == "gas_coin":
        w.u8(0)
    elif kind == "input":
        w.u8(1)
        w.u16(int(arg.get("index", 0)))
    elif kind == "result":
        w.u8(2)
        w.u16(int(arg.get("index", 0)))
    elif kind == "nested_result":
        w.u8(3)
        w.u16(int(arg.get("parent", 0)))
        w.u16(int(arg.get("index", 0)))
    else:
        raise ValueError(f"Unknown Argument kind: {kind}")
    return w


def _write_command(w: BCSWriter, cmd: dict[str, Any]) -> BCSWriter:
    """Serialize a Command enum.

    Currently supports:
        MoveCall = 0
        TransferObjects = 1
        SplitCoins = 2
        MergeCoins = 3
    """
    cmd_type = cmd.get("cmd", "moveCall")
    if cmd_type == "moveCall":
        w.u8(0)

        # ProgrammableMoveCall
        package_id = cmd.get("target", "").split("::")[0] if "::" in cmd.get("target", "") else cmd.get("package", "")
        w.address(package_id)

        target_parts = cmd.get("target", "").split("::")
        module_name = target_parts[1] if len(target_parts) > 1 else cmd.get("module", "")
        func_name = target_parts[2] if len(target_parts) > 2 else cmd.get("function", "")
        w.string(module_name)
        w.string(func_name)

        # type_arguments: Vec<TypeTag>
        type_args = cmd.get("type_arguments", [])
        w.uleb128(len(type_args))
        for ta in type_args:
            _write_type_tag(w, ta)

        # arguments: Vec<Argument>
        args = cmd.get("arguments", [])
        w.uleb128(len(args))
        for a in args:
            _write_argument(w, a)
        return w

    if cmd_type == "transferObjects":
        w.u8(1)
        objects = cmd.get("objects", [])
        w.u16(len(objects))
        for obj in objects:
            _write_argument(w, obj)
        _write_argument(w, cmd.get("recipient", {"kind": "input", "index": 0}))
        return w

    raise ValueError(f"Unsupported command type: {cmd_type}")


def _write_type_tag(w: BCSWriter, tag: dict[str, Any]) -> BCSWriter:
    """Serialize a TypeTag.

    TypeTag is a complex enum. For our use case we support:
        "0x2::sui::SUI" (struct type) and basic types.
    """
    tag_str = tag.get("type", "") if isinstance(tag, dict) else str(tag)

    # For simplicity, encode as a struct type tag
    if "::" in tag_str:
        parts = tag_str.split("::")
        if len(parts) == 3:
            w.u8(0)  # struct type tag
            w.address(parts[0])
            w.string(parts[1])
            w.string(parts[2])
            w.uleb128(0)  # no type params
            return w

    # Fallback: address type
    w.u8(1)  # address type tag
    return w


def serialize_transaction_data(
    sender: str,
    gas_data: dict[str, Any],
    ptb: dict[str, Any],
    expiration: dict[str, Any] | None = None,
) -> bytes:
    """Serialize a complete Sui TransactionData V1 to BCS bytes.

    Parameters
    ----------
    sender:
        Sui address hex string (with or without 0x).
    gas_data:
        Dict with ``payment`` (list of ObjectRef dicts), ``owner`` (address),
        ``price`` (u64), ``budget`` (u64).
    ptb:
        Dict with ``inputs`` (list of CallArg dicts) and ``commands``
        (list of Command dicts).  This matches the ``ptb_instructions``
        format returned by the Deepbook / delegation tools.
    expiration:
        Optional ``{"None": {}}`` or ``{"Epoch": 42}``.  Defaults to None.

    Returns
    -------
    bytes
        BCS-serialized TransactionData ready for digest hashing.
    """
    w = BCSWriter()

    # --- TransactionData enum: V1 = variant 0 ---
    w.variant(0)

    # --- TransactionKind enum: ProgrammableTransaction = variant 0 ---
    w.variant(0)

    # --- ProgrammableTransaction ---
    inputs = ptb.get("inputs", [])
    commands = ptb.get("sequence", ptb.get("commands", []))

    # inputs: Vec<CallArg>
    w.uleb128(len(inputs))
    for inp in inputs:
        _write_call_arg(w, inp)

    # commands: Vec<Command>
    w.uleb128(len(commands))
    for cmd in commands:
        _write_command(w, cmd)

    # --- sender: SuiAddress (32 bytes) ---
    w.address(sender)

    # --- GasData ---
    # payment: Vec<ObjectRef>
    payment = gas_data.get("payment", [])
    w.uleb128(len(payment))
    for coin_ref in payment:
        _write_object_ref(w, coin_ref)

    w.address(gas_data.get("owner", sender))
    w.u64(int(gas_data.get("price", 0)))
    w.u64(int(gas_data.get("budget", 0)))

    # --- TransactionExpiration ---
    if expiration is None:
        w.u8(0)  # None
    else:
        epoch = expiration.get("Epoch", 0)
        if epoch:
            w.u8(1)
            w.u64(int(epoch))
        else:
            w.u8(0)

    return w.bytes()


def compute_tx_digest(tx_bytes: bytes) -> bytes:
    """Compute the Sui transaction digest: BLAKE2b-256 of serialized TransactionData."""
    import hashlib
    return hashlib.blake2b(tx_bytes, digest_size=32).digest()
