"""TransactionExecutor — compiles PTB JSON into signed Sui transactions.

Takes the ``ptb_instructions`` dict produced by Deepbook / delegation
tools, builds the BCS-serialized TransactionData, signs with the
agent's SuiWallet, submits to the fullnode, and optionally waits for
confirmation.

Flow:
    1. Build CallArg inputs from the instruction set
    2. Serialize TransactionData to BCS
    3. Compute tx_digest = BLAKE2b(tx_bytes)
    4. Sign with SuiWallet
    5. Submit via sui_executeTransactionBlock
    6. Poll for effects (optional)
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import httpx

from suiagent.services.sui.bcs import compute_tx_digest, serialize_transaction_data
from suiagent.services.sui.wallet import SuiWallet

logger = logging.getLogger(__name__)

RPC_URLS: dict[str, str] = {
    "mainnet": "https://fullnode.mainnet.sui.io",
    "testnet": "https://fullnode.testnet.sui.io",
    "devnet": "https://fullnode.devnet.sui.io",
}


class TransactionExecutionError(Exception):
    """Raised when transaction execution fails on-chain."""


class TransactionExecutor:
    """Compiles, signs, and submits Sui transactions.

    Usage::

        wallet = SuiWallet.generate()
        executor = TransactionExecutor(network="devnet")

        result = await executor.execute(
            ptb_instructions=tool_result["ptb_instructions"],
            wallet=wallet,
            gas_budget=50_000_000,
        )
        print(result["digest"])
    """

    def __init__(
        self,
        network: str = "devnet",
        *,
        rpc_url: str | None = None,
        http_timeout: float = 30.0,
    ) -> None:
        self.network = network
        self.rpc_url = rpc_url or RPC_URLS.get(network, RPC_URLS["devnet"])
        self.http_timeout = http_timeout

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def execute(
        self,
        ptb_instructions: dict[str, Any],
        wallet: SuiWallet,
        *,
        gas_budget: int = 50_000_000,
        gas_price: int = 0,
        gas_coin_refs: list[dict[str, str]] | None = None,
        expiration: dict[str, Any] | None = None,
        wait_for_effects: bool = True,
    ) -> dict[str, Any]:
        """Execute a PTB described by tool-generated instructions.

        Parameters
        ----------
        ptb_instructions:
            The ``ptb_instructions`` dict from a tool's execute() return value.
        wallet:
            The agent's SuiWallet for signing.
        gas_budget:
            Max gas budget in MIST (default 50M MIST = 0.05 SUI).
        gas_price:
            Gas price in MIST. 0 means let the fullnode choose.
        gas_coin_refs:
            List of ObjectRef dicts for gas payment coins. If omitted,
            the executor will attempt to fetch a gas coin via RPC.
        expiration:
            None for no expiration, or {"Epoch": <epoch>} for epoch-based.
        wait_for_effects:
            If True, poll for transaction effects and return them.

        Returns
        -------
        dict with keys: digest, signed_bytes_b64, effects (if wait_for_effects)
        """
        # 1) Resolve gas coin if not provided
        if gas_coin_refs is None:
            gas_coin_refs = await self._select_gas_coins(
                wallet.address, budget=gas_budget
            )

        # 2) Build inputs array from tool instructions + resolve object refs
        inputs, commands = self._build_programmable_tx(
            ptb_instructions, wallet.address
        )

        # 3) Serialize
        gas_data: dict[str, Any] = {
            "payment": gas_coin_refs,
            "owner": wallet.address,
            "price": gas_price,
            "budget": gas_budget,
        }
        ptb = {"inputs": inputs, "commands": commands}
        tx_bytes = serialize_transaction_data(
            sender=wallet.address,
            gas_data=gas_data,
            ptb=ptb,
            expiration=expiration,
        )

        # 4) Digest + sign
        tx_digest = compute_tx_digest(tx_bytes)
        import base64

        tx_b64 = base64.b64encode(tx_bytes).decode()
        signature = wallet.sign_tx_digest(tx_digest)

        # 5) Submit
        submit_result = await self._rpc("sui_executeTransactionBlock", [
            tx_b64,
            [signature],
            {"showEffects": True, "showEvents": True},
        ])

        digest = submit_result.get("digest", "")
        effects = submit_result.get("effects", {})

        # Check for execution failure
        if effects:
            status = effects.get("status", {})
            if status.get("status") == "failure":
                error_msg = status.get("error", "unknown execution failure")
                logger.error(
                    "Transaction execution failed",
                    digest=digest,
                    error=error_msg,
                )
                raise TransactionExecutionError(
                    f"Transaction {digest} failed: {error_msg}"
                )

        # 6) Optionally wait for confirmation
        if wait_for_effects and digest:
            effects = await self._wait_for_effects(digest)

        return {
            "digest": digest,
            "signed_bytes_b64": tx_b64,
            "signature": signature,
            "effects": effects,
        }

    async def dry_run(
        self,
        ptb_instructions: dict[str, Any],
        wallet: SuiWallet,
        *,
        gas_budget: int = 50_000_000,
        gas_coin_refs: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """Dry-run a PTB without submitting it on-chain.

        Useful for pre-flight validation before spending real funds.
        """
        if gas_coin_refs is None:
            gas_coin_refs = await self._select_gas_coins(
                wallet.address, budget=gas_budget
            )

        inputs, commands = self._build_programmable_tx(
            ptb_instructions, wallet.address
        )

        gas_data: dict[str, Any] = {
            "payment": gas_coin_refs,
            "owner": wallet.address,
            "price": 0,
            "budget": gas_budget,
        }
        ptb = {"inputs": inputs, "commands": commands}
        tx_bytes = serialize_transaction_data(
            sender=wallet.address,
            gas_data=gas_data,
            ptb=ptb,
        )

        import base64

        tx_b64 = base64.b64encode(tx_bytes).decode()

        return await self._rpc("sui_dryRunTransactionBlock", [tx_b64])

    # ------------------------------------------------------------------
    # PTB construction
    # ------------------------------------------------------------------

    def _build_programmable_tx(
        self,
        instructions: dict[str, Any],
        sender: str,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Build (inputs, commands) from tool-generated PTB instructions.

        The instruction format from tools (e.g. PlaceGridOrdersTool)
        has a ``sequence`` key with an ordered list of step dicts.
        Each step has a ``cmd`` (e.g. "moveCall") and ``arguments``.

        We convert argument references into BCS CallArg inputs and
        Command-level Argument references.
        """
        sequence = instructions.get("sequence", instructions.get("commands", []))

        # Collect all unique object args into inputs
        inputs: list[dict[str, Any]] = []
        # Map: object id → input index, (for dedup)
        obj_input_map: dict[str, int] = {}
        # Map: pure value → input index
        pure_input_map: dict[str, int] = {}

        commands: list[dict[str, Any]] = []

        for step in sequence:
            cmd_type = step.get("cmd", "moveCall")
            args = step.get("arguments", [])

            command_args: list[dict[str, Any]] = []
            for arg in args:
                arg_kind = arg.get("kind", "")

                if arg_kind == "object":
                    obj_id = arg.get("id", "")
                    if obj_id not in obj_input_map:
                        # Need to look up object ref for shared/owned objects
                        obj_input_map[obj_id] = len(inputs)
                        inputs.append(self._make_object_input(arg))
                    command_args.append({
                        "kind": "input",
                        "index": obj_input_map[obj_id],
                    })

                elif arg_kind == "pure":
                    type_str = arg.get("type", "")
                    value = arg.get("value", "")
                    value_bytes = _serialize_pure_value(type_str, value)
                    value_hex = value_bytes.hex()

                    # Dedup by hex content
                    key = f"{type_str}:{value_hex}"
                    if key not in pure_input_map:
                        pure_input_map[key] = len(inputs)
                        inputs.append({
                            "kind": "pure",
                            "value_hex": value_hex,
                        })
                    command_args.append({
                        "kind": "input",
                        "index": pure_input_map[key],
                    })

                elif arg_kind == "gas":
                    command_args.append({"kind": "gas_coin"})

                elif arg_kind == "result":
                    command_args.append({
                        "kind": "result",
                        "index": int(arg.get("index", 0)),
                    })

                else:
                    logger.warning("Unknown argument kind: %s, treating as input", arg_kind)
                    command_args.append({"kind": "input", "index": 0})

            commands.append({
                "cmd": cmd_type,
                "target": step.get("target", ""),
                "arguments": command_args,
                "type_arguments": step.get("type_arguments", []),
            })

        return inputs, commands

    @staticmethod
    def _make_object_input(arg: dict[str, Any]) -> dict[str, Any]:
        """Build a CallArg input entry for an object reference."""
        obj_kind = arg.get("object_kind", "imm_or_owned")

        if obj_kind == "shared":
            return {
                "kind": "object",
                "object_arg": {
                    "kind": "shared",
                    "object_id": arg.get("id", ""),
                    "initial_shared_version": str(arg.get("initial_shared_version", arg.get("version", "0"))),
                },
            }
        # Default: ImmOrOwnedObject
        return {
            "kind": "object",
            "object_arg": {
                "kind": "imm_or_owned",
                "ref": {
                    "object_id": arg.get("id", ""),
                    "version": str(arg.get("version", "0")),
                    "digest": arg.get("digest", "0" * 64),
                },
            },
        }

    # ------------------------------------------------------------------
    # RPC helpers
    # ------------------------------------------------------------------

    async def _rpc(self, method: str, params: list[Any]) -> Any:
        """Make a raw Sui JSON-RPC call."""
        payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        async with httpx.AsyncClient(timeout=self.http_timeout) as http:
            resp = await http.post(self.rpc_url, json=payload)
            resp.raise_for_status()
            data = resp.json()
        if "error" in data:
            raise SuiRpcError(
                data["error"].get("message", str(data["error"]))
            )
        return data.get("result")

    async def _select_gas_coins(
        self,
        owner: str,
        *,
        budget: int = 50_000_000,
    ) -> list[dict[str, str]]:
        """Select gas coin(s) for the given address via RPC.

        Returns a list of ObjectRef dicts suitable for GasData.payment.
        """
        try:
            result = await self._rpc("suix_getCoins", [
                owner,
                "0x2::sui::SUI",
                None,  # cursor
                1,     # limit
            ])
            coins = result.get("data", [])
            if not coins:
                raise TransactionExecutionError(
                    f"No SUI gas coins found for {owner}. "
                    "Please fund the agent wallet first."
                )
            coin = coins[0]
            return [{
                "object_id": coin.get("coinObjectId", ""),
                "version": str(coin.get("version", "0")),
                "digest": coin.get("digest", "0" * 64),
            }]
        except SuiRpcError:
            logger.warning("Could not fetch gas coins for %s", owner)
            # Return an empty ref rather than crashing — the submit will
            # fail with a clearer error from the fullnode
            return []

    async def _wait_for_effects(
        self,
        digest: str,
        *,
        max_retries: int = 30,
        poll_interval_sec: float = 1.0,
    ) -> dict[str, Any]:
        """Poll sui_getTransactionBlock until effects are available."""
        for _ in range(max_retries):
            try:
                result = await self._rpc("sui_getTransactionBlock", [
                    digest,
                    {"showEffects": True, "showEvents": True},
                ])
                if result:
                    return result.get("effects", {})
            except SuiRpcError:
                logger.debug("Transaction %s not yet available, retrying...", digest)
            await asyncio.sleep(poll_interval_sec)

        logger.warning("Timed out waiting for transaction effects: %s", digest)
        return {}


class SuiRpcError(Exception):
    """Wraps an error returned by the Sui fullnode."""


# ------------------------------------------------------------------
# Pure value serializers (BCS-encode scalars for Pure CallArg)
# ------------------------------------------------------------------


def _serialize_pure_value(type_str: str, value: str) -> bytes:
    """BCS-encode a scalar pure value for a Pure CallArg."""
    import struct

    if type_str == "bool":
        return b"\x01" if value in ("true", "True", "1") else b"\x00"
    if type_str == "u8":
        return struct.pack("<B", int(value))
    if type_str == "u16":
        return struct.pack("<H", int(value))
    if type_str == "u32":
        return struct.pack("<I", int(value))
    if type_str == "u64":
        return struct.pack("<Q", int(value))
    if type_str == "u128":
        v = int(value)
        return struct.pack("<QQ", v & 0xFFFFFFFFFFFFFFFF, (v >> 64) & 0xFFFFFFFFFFFFFFFF)
    if type_str == "u256":
        v = int(value)
        return struct.pack(
            "<QQQQ",
            v & 0xFFFFFFFFFFFFFFFF,
            (v >> 64) & 0xFFFFFFFFFFFFFFFF,
            (v >> 128) & 0xFFFFFFFFFFFFFFFF,
            (v >> 192) & 0xFFFFFFFFFFFFFFFF,
        )
    if type_str == "address":
        return bytes.fromhex(value.replace("0x", "").zfill(64))
    if type_str == "string":
        encoded = value.encode("utf-8")
        # String in Pure is not length-prefixed; the BCS length comes
        # from the CallArg::Pure wrapper
        return encoded

    # Default: treat as raw hex
    logger.warning("Unknown pure type '%s', treating value as raw hex", type_str)
    return bytes.fromhex(value)
