/**
 * Shared zkLogin PTB execution logic extracted from PTBApprovalDialog.
 *
 * Used by:
 *   - PTBApprovalDialog (create_delegation, cancel_order — user confirms)
 *   - SuiPtbToolCard (place_grid_orders — auto-executes without dialog)
 */
import { SuiJsonRpcClient } from "@mysten/sui/jsonRpc";
import { Ed25519Keypair } from "@mysten/sui/keypairs/ed25519";
import { getZkLoginSignature } from "@mysten/sui/zklogin";
import type { SuiNetwork } from "@/lib/suiNetwork";
import { getNetworkConfig } from "@/lib/suiNetwork";
import { ensureValidSession } from "@/lib/zklogin";
import { buildTransactionFromPtb, resolveWalletCoins } from "@/lib/suiPtb";
import type { PtbInstructions, ToolResultWithPtb } from "@/lib/suiPtb";
import { useChatStore } from "@/stores/chat";

export interface PtbExecutionResult {
  digest: string;
  createdObjectIds: string[];
  events: Array<Record<string, unknown>>;
}

// ── Sequential execution lock ──
// Prevents concurrent PTB submissions that would lock the same gas coin.
let _executionChain: Promise<unknown> = Promise.resolve();

function enqueuePtb<T>(fn: () => Promise<T>): Promise<T> {
  const prev = _executionChain;
  let resolveChain!: () => void;
  _executionChain = new Promise<void>((r) => {
    resolveChain = r;
  });

  return prev.then(async () => {
    try {
      return await fn();
    } finally {
      resolveChain();
    }
  });
}

/**
 * Execute a PTB using the user's zkLogin session.
 *
 * Silently refreshes the zkLogin session if the ephemeral key is near expiry.
 * Retries once on groth16 proof errors (common race between proof generation
 * and submission).
 */
async function _executePtbWithZkLogin(params: {
  ptbInstructions: PtbInstructions;
  senderAddress: string;
  network: SuiNetwork;
  onProgress?: (phase: "building" | "signing" | "submitting") => void;
}): Promise<PtbExecutionResult> {
  const { ptbInstructions, senderAddress, network, onProgress } = params;
  const { upstreamRpcUrl } = getNetworkConfig(network);

  // ── Ensure zkLogin session is valid ──
  const sessionValid = await ensureValidSession(network);
  if (!sessionValid) {
    throw new ZkLoginSessionExpiredError(
      "zkLogin session expired. Please re-login and try again.",
    );
  }

  // Re-read localStorage — ensureValidSession may have refreshed values
  const jwt = localStorage.getItem("zklogin:jwt");
  const ephemeralSecretKey = localStorage.getItem("zklogin:ephemeralSecretKey");
  const randomness = localStorage.getItem("zklogin:randomness");
  const maxEpoch = localStorage.getItem("zklogin:maxEpoch");
  const cachedProofStr = localStorage.getItem("zklogin:proofData");
  const addressSeed = localStorage.getItem("zklogin:addressSeed");

  if (
    !jwt ||
    !ephemeralSecretKey ||
    !randomness ||
    !maxEpoch ||
    !cachedProofStr ||
    !addressSeed
  ) {
    throw new ZkLoginSessionExpiredError(
      "zkLogin session data missing. Please re-login.",
    );
  }

  const proofData = parseProofData(cachedProofStr);
  const ephemeralKeyPair = Ed25519Keypair.fromSecretKey(ephemeralSecretKey);

  const suiClient = new SuiJsonRpcClient({
    network,
    url: upstreamRpcUrl,
  });

  onProgress?.("building");
  await resolveWalletCoins(ptbInstructions, senderAddress, network, suiClient);
  const tx = buildTransactionFromPtb(ptbInstructions, senderAddress);
  tx.setGasBudget(50_000_000n);
  tx.setSender(senderAddress);

  onProgress?.("signing");
  const { bytes, signature: userSignature } = await tx.sign({
    client: suiClient,
    signer: ephemeralKeyPair,
  });

  // Cast: proofData comes from API/localStorage and matches the expected struct shape.
  // The original PTBApprovalDialog code worked because JSON.parse returns `any`.
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const zkLoginSig = getZkLoginSignature({
    inputs: { ...proofData, addressSeed } as any,
    maxEpoch: Number(maxEpoch),
    userSignature,
  });

  onProgress?.("submitting");
  const result = await suiClient.executeTransactionBlock({
    transactionBlock: bytes,
    signature: zkLoginSig,
    options: { showEffects: true, showEvents: true },
  });

  // Check on-chain execution status — a digest does NOT mean success
  if (result.effects?.status?.status === "failure") {
    const errorDetail =
      result.effects.status.error ?? "Unknown execution error";
    throw new PtbExecutionFailedError(result.digest, errorDetail);
  }

  const createdObjectIds =
    result.effects?.created?.map((c) => c.reference.objectId) ?? [];
  const events = result.events ?? [];

  return {
    digest: result.digest,
    createdObjectIds,
    events,
  };
}

/**
 * Execute with one automatic retry on groth16 proof errors.
 */
export async function executePtbWithRetry(params: {
  ptbInstructions: PtbInstructions;
  senderAddress: string;
  network: SuiNetwork;
  onProgress?: (phase: "building" | "signing" | "submitting") => void;
}): Promise<PtbExecutionResult> {
  try {
    return await _executePtbWithZkLogin(params);
  } catch (e) {
    // Never retry on-chain failures — they're deterministic
    if (e instanceof PtbExecutionFailedError) throw e;

    const message = (e as Error).message;
    if (
      /groth16|proof.*(fail|invalid|expir)|invalid.*sign.*proof/i.test(message)
    ) {
      const refreshed = await ensureValidSession(params.network);
      if (refreshed) {
        return await _executePtbWithZkLogin(params);
      }
      throw new ZkLoginSessionExpiredError(
        "zkLogin proof expired. Please re-login and try again.",
      );
    }

    // Gas coin locked by concurrent tx — wait and retry
    if (/already locked|locked by a different transaction/i.test(message)) {
      await new Promise((resolve) => setTimeout(resolve, 3000));
      return await _executePtbWithZkLogin(params);
    }

    throw e;
  }
}

/** Queued wrapper — ensures sequential execution to avoid gas-coin lock conflicts. */
export async function executePtbWithZkLogin(params: {
  ptbInstructions: PtbInstructions;
  senderAddress: string;
  network: SuiNetwork;
  onProgress?: (phase: "building" | "signing" | "submitting") => void;
}): Promise<PtbExecutionResult> {
  return enqueuePtb(() => _executePtbWithZkLogin(params));
}

/** Save a delegation record to the local database after on-chain creation. */
export async function saveDelegationToDb(params: {
  toolResult: ToolResultWithPtb;
  network: SuiNetwork;
  senderAddress: string;
  txDigest: string;
  createdObjectIds: string[];
}): Promise<void> {
  const { toolResult, network, senderAddress, txDigest, createdObjectIds } =
    params;
  if (!createdObjectIds.length) return;

  const dbParams = (toolResult as Record<string, unknown>).params_for_db as
    | Record<string, unknown>
    | undefined;
  const delegationId = createdObjectIds[0];
  if (!dbParams || !delegationId) return;

  const body = {
    delegation_object_id: delegationId,
    network,
    token_type: dbParams.token_type ?? "0x2::sui::SUI",
    owner_address: senderAddress,
    agent_address:
      dbParams.agent_address === "$sender" || !dbParams.agent_address
        ? senderAddress
        : String(dbParams.agent_address),
    max_amount_raw: dbParams.max_amount_raw ?? 0,
    initial_balance_raw: dbParams.initial_balance_raw ?? 0,
    allowed_targets_json: dbParams.allowed_targets_json ?? null,
    expires_at_ms: dbParams.expires_at_ms ?? 0,
    label: dbParams.label ?? null,
    tx_digest: txDigest,
  };

  const { apiClient } = await import("@/api/client");
  await apiClient.post("/sui/delegations", body);
}

/** Update a delegation record's status after on-chain revocation. */
export async function markDelegationRevoked(
  delegationObjectId: string,
): Promise<void> {
  // Fetch all delegations to find the local record ID
  const { apiClient } = await import("@/api/client");
  const list =
    await apiClient.get<Array<{ id: string; delegation_object_id: string }>>(
      "/sui/delegations",
    );
  const match = list.find((d) => d.delegation_object_id === delegationObjectId);
  if (!match) return;
  await apiClient.patch(`/sui/delegations/${match.id}`, { is_revoked: true });
}

/**
 * Record a chain interaction after PTB execution.
 * Best-effort — failures are silently swallowed since this is a non-critical audit trail.
 */
export async function recordChainInteraction(params: {
  toolName: string;
  action: string;
  txDigest?: string;
  chainError?: string;
  delegationId?: string;
}): Promise<void> {
  try {
    console.trace(`recordChainInteraction`);
    console.log(params);
    const state = useChatStore.getState();
    const sessionId =
      state.currentSessionId ?? Object.keys(state.messages).pop() ?? null;
    if (!sessionId) {
      console.warn("recordChainInteraction: no sessionId available", params);
      return;
    }
    const resp = await fetch("/api/v1/chain-interactions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        session_id: sessionId,
        task_id: state.agentTaskId ?? null,
        delegation_object_id: params.delegationId ?? null,
        tool_name: params.toolName,
        action: params.action,
        tx_digest: params.txDigest ?? null,
        chain_error: params.chainError ?? null,
      }),
    });
    if (!resp.ok) {
      console.warn(
        "recordChainInteraction: API error",
        resp.status,
        await resp.text(),
      );
    } else {
      console.log(
        "recordChainInteraction: saved",
        params.toolName,
        params.txDigest,
      );
    }
  } catch (err) {
    console.warn("recordChainInteraction failed:", err, params);
  }
}

/**
 * Notify the agent about a PTB execution result by sending a message to the
 * current chat session and streaming the agent's response. This triggers the
 * agent to continue the conversation rather than waiting for the user's next
 * prompt.
 */
export async function notifyAgentOfPtbResult(result: {
  toolName: string;
  txDigest?: string;
  error?: string;
  extraContext?: string;
}): Promise<void> {
  try {
    const store = useChatStore.getState();
    const sessionId = store.currentSessionId;
    if (!sessionId) return;

    // Abort the original SSE stream (from the user's message that triggered
    // this PTB) before starting ours — otherwise both streams emit events to
    // the same messages and produce duplicates.
    store.abortActiveStreamUnlessSession(sessionId);

    const { apiClient } = await import("@/api/client");
    const { generateId } = await import("@/lib/utils");
    const { applyChatStreamEvent } = await import("@/lib/chatStreamEvents");
    const { default: i18n } = await import("@/i18n");

    let content = result.txDigest
      ? `PTB ${result.toolName} executed on-chain. Tx digest: ${result.txDigest}.`
      : `PTB ${result.toolName} failed on-chain. Error: ${result.error ?? "unknown"}.`;
    if (result.extraContext) {
      content += ` ${result.extraContext}`;
    } else {
      content += ` Confirm the result and continue.`;
    }

    const userMsgId = generateId();
    const assistantMsgId = generateId();

    const t = (key: string, opts?: { defaultValue?: string }) =>
      i18n.t(key, opts) as string;

    store.addMessage(sessionId, {
      id: userMsgId,
      role: "user",
      content,
      createdAt: new Date().toISOString(),
    });
    store.addMessage(sessionId, {
      id: assistantMsgId,
      role: "assistant",
      content: "",
      createdAt: new Date().toISOString(),
      isStreaming: true,
      toolCalls: [],
    });
    store.beginChatStreamSession(sessionId);

    await apiClient.stream({
      url: `/chat/sessions/${sessionId}/messages`,
      method: "POST",
      body: { content, role: "user", stream: true },
      onEvent: (event) => {
        applyChatStreamEvent(event, {
          sessionId,
          assistantMsgId,
          userMessageId: userMsgId,
          t,
        });
      },
      onComplete: () => {
        store.releaseChatStreamSession(sessionId);
      },
      onError: () => {
        store.releaseChatStreamSession(sessionId);
      },
    });
  } catch {
    // Best-effort
  }
}

export class PtbExecutionFailedError extends Error {
  constructor(
    public readonly digest: string,
    errorDetail: string,
  ) {
    super(`On-chain execution failed: ${errorDetail}`);
    this.name = "PtbExecutionFailedError";
  }
}

export class ZkLoginSessionExpiredError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ZkLoginSessionExpiredError";
  }
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
function parseProofData(raw: string): Record<string, any> {
  const proofData = JSON.parse(raw);
  if (
    !proofData["headerBase64"] &&
    proofData["header"] &&
    typeof proofData["header"] === "object"
  ) {
    const headerJson = JSON.stringify(proofData["header"]);
    proofData["headerBase64"] = btoa(headerJson)
      .replace(/\+/g, "-")
      .replace(/\//g, "_")
      .replace(/=+$/, "");
    delete proofData["header"];
  }
  return proofData;
}

/**
 * Save OrderPlaced events from PTB execution to the local database
 * so the agent can find them later for cancellation / monitoring.
 */
export async function saveOrderRecords(params: {
  events: Array<Record<string, unknown>>;
  poolKey: string;
  balanceManagerId: string;
  delegationId?: string;
  network: string;
  txDigest: string;
}): Promise<void> {
  const { events, poolKey, balanceManagerId, delegationId, network, txDigest } =
    params;
  const { apiClient } = await import("@/api/client");
  console.log('saveOrderRecords')
  console.log(events)
  for (const evt of events) {
    const type = String(evt.type ?? "");
    if (!type.includes("OrderPlaced")) continue;
    console.log('saveOrderRecords 111')
    const pj = (evt.parsedJson ?? {}) as Record<string, unknown>;
    await apiClient
      .post("/sui/orders", {
        order_id: String(pj.order_id ?? ""),
        pool_id: String(pj.pool_id ?? ""),
        pool_key: poolKey,
        balance_manager_id: String(pj.balance_manager_id ?? balanceManagerId),
        delegation_id: delegationId ?? "",
        side: pj.is_bid ? "bid" : "ask",
        price_raw: Number(pj.price ?? 0),
        quantity_raw: Number(pj.placed_quantity ?? pj.original_quantity ?? 0),
        network,
        tx_digest: txDigest,
      })
      .catch(() => {}); // best-effort
  }
}
