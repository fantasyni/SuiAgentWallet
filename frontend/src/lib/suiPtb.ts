/**
 * Converts the backend's PTB instruction JSON into a @mysten/sui Transaction.
 *
 * Supports two formats:
 *   v0 (legacy):  { sequence: [ { cmd: "moveCall", target, arguments, type_arguments } ] }
 *   v1 (current): { _schema: "1.0", instructions: [ { kind: "moveCall"|"splitCoins", ... } ] }
 *
 * Argument kinds:
 *   object   — a Sui object by ID
 *   pure     — a literal value (u8/u16/u32/u64/u128/u256/bool/address/string)
 *   gasCoin  — the transaction gas coin (tx.gas)
 *   result   — the return value of a previous instruction, referenced by index
 *   gas      — alias for gasCoin (legacy)
 */
import { Transaction } from '@mysten/sui/transactions';
import type { TransactionArgument, TransactionObjectArgument } from '@mysten/sui/transactions';

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface PtbArgument {
  kind: 'object' | 'pure' | 'gas' | 'gasCoin' | 'result';
  type?: string;
  value?: string;
  /** Elements for vector types (e.g. vector<address>) */
  elements?: string[];
  id?: string;
  object_kind?: 'imm_or_owned' | 'shared' | 'receiving';
  initial_shared_version?: string | number;
  index?: number;
  /** For multi-return Move functions: which nested result to pick (0-based). */
  resultIndex?: number;
}

export interface PtbInstruction {
  /** v1: "moveCall" | "splitCoins" | "mergeCoins" | "transferObjects" */
  kind?: string;
  /** v0: "moveCall" */
  cmd?: string;
  label?: string;
  target?: string;
  arguments?: PtbArgument[];
  /** v1 field name */
  typeArguments?: string[];
  /** v0 field name */
  type_arguments?: string[];
}

/** v0 format */
export interface PtbInstructionsV0 {
  sequence: PtbInstruction[];
  _note?: string;
}

/** v1 format */
export interface PtbInstructionsV1 {
  _schema: string;
  instructions: PtbInstruction[];
  _note?: string;
}

export type PtbInstructions = PtbInstructionsV0 | PtbInstructionsV1;

// ── Guardian risk types ────────────────────────────────────────────────

export type RiskSeverity = 'high' | 'medium' | 'low';

export interface GuardianRisk {
  severity: RiskSeverity;
  category: 'slippage' | 'liquidity' | 'staleness' | 'delegation' | 'complexity';
  title: string;
  description: string;
  suggestion: string;
}

export interface RiskReport {
  overall: RiskSeverity;
  requires_explicit_confirmation: boolean;
  risks: GuardianRisk[];
  risk_count: number;
  high_count: number;
  medium_count: number;
  low_count: number;
}

export interface ToolResultWithPtb {
  ptb_instructions?: PtbInstructions;
  status?: string;
  summary?: Record<string, unknown>;
  orders?: Array<Record<string, unknown>>;
  action?: string;
  order_id?: string;
  guardian?: RiskReport;
}

// ---------------------------------------------------------------------------
// Detection helpers
// ---------------------------------------------------------------------------

function isV1Format(ptb: PtbInstructions): ptb is PtbInstructionsV1 {
  return '_schema' in ptb && Array.isArray((ptb as PtbInstructionsV1).instructions);
}

function getInstructions(ptb: PtbInstructions): PtbInstruction[] {
  if (isV1Format(ptb)) return ptb.instructions;
  return ptb.sequence;
}

/** True when a tool result looks like it contains executable PTB instructions. */
export function hasPtbInstructions(result: unknown): result is ToolResultWithPtb {
  if (!result || typeof result !== 'object') return false;
  const r = result as Record<string, unknown>;
  return (
    (r.status === 'prepared' && typeof r.ptb_instructions === 'object') ||
    typeof r.ptb_instructions === 'object'
  );
}

// ---------------------------------------------------------------------------
// PTB → @mysten/sui Transaction builder
// ---------------------------------------------------------------------------

/**
 * Resolve `walletCoin` placeholder arguments by querying the user's wallet.
 * Replaces {"kind":"walletCoin","tokenType":"..."} with either
 * {"kind":"gasCoin"} (for SUI) or {"kind":"object","id":"0x..."} (non-SUI).
 */
export async function resolveWalletCoins(
  instructions: PtbInstructions,
  ownerAddress: string,
  network: string,
  suiClient: { getCoins: (opts: { owner: string; coinType: string; limit: number }) => Promise<{ data: Array<{ coinObjectId: string; balance: string }> }> },
): Promise<void> {
  const cmds = getInstructions(instructions);
  for (const inst of cmds) {
    const args = inst.arguments ?? [];
    for (const arg of args) {
      if (arg.kind === 'walletCoin' && arg.tokenType) {
        const coinType = arg.tokenType as string;
        const isSui = coinType === '0x2::sui::SUI';
        if (isSui) {
          (arg as Record<string, unknown>).kind = 'gasCoin';
          delete (arg as Record<string, unknown>).tokenType;
        } else {
          const result = await suiClient.getCoins({ owner: ownerAddress, coinType, limit: 50 });
          const coins = result.data;
          if (coins.length === 0) {
            throw new Error(`No ${coinType} coin found in wallet ${ownerAddress}`);
          }
          (arg as Record<string, unknown>).kind = 'object';
          (arg as Record<string, unknown>).id = coins[0]!.coinObjectId;
          delete (arg as Record<string, unknown>).tokenType;
        }
      }
    }
  }
}

/**
 * Build a @mysten/sui Transaction from backend PTB instructions.
 */
export function buildTransactionFromPtb(
  instructions: PtbInstructions,
  sender: string,
): Transaction {
  const tx = new Transaction();
  tx.setSender(sender);

  const objectCache = new Map<string, TransactionObjectArgument>();
  // Track return values from each instruction for "result" references
  const resultCache: (TransactionArgument | TransactionArgument[] | null)[] = [];

  function cacheResult(idx: number, val: TransactionArgument | TransactionArgument[]) {
    resultCache[idx] = val;
  }

  function resolveArg(arg: PtbArgument): TransactionArgument | TransactionArgument[] {
    switch (arg.kind) {
      case 'gas':
      case 'gasCoin':
        return tx.gas;

      case 'object': {
        const id = arg.id ?? '';
        if (!id) throw new Error('Object argument requires an id');

        const cached = objectCache.get(id);
        if (cached) return cached;

        const objKind = arg.object_kind ?? 'imm_or_owned';
        let obj: TransactionObjectArgument;
        if (objKind === 'shared' && arg.initial_shared_version !== undefined) {
          obj = tx.sharedObjectRef({
            objectId: id,
            initialSharedVersion: Number(arg.initial_shared_version),
            mutable: true,
          });
        } else if (objKind === 'shared') {
          // No explicit version — use tx.object() so the SDK resolves
          // the correct shared version (e.g. for Clock 0x6).
          obj = tx.object(id);
        } else {
          obj = tx.object(id);
        }
        objectCache.set(id, obj);
        return obj;
      }

      case 'pure': {
        const type = arg.type ?? 'u64';
        const value = arg.value;
        switch (type) {
          case 'bool':
            return tx.pure.bool(value === 'true' || value === 'True' || value === '1');
          case 'u8':
            return tx.pure.u8(Number(value));
          case 'u16':
            return tx.pure.u16(Number(value));
          case 'u32':
            return tx.pure.u32(Number(value));
          case 'u64':
            return tx.pure.u64(BigInt(value ?? '0'));
          case 'u128':
            return tx.pure.u128(BigInt(value ?? '0'));
          case 'u256':
            return tx.pure.u256(BigInt(value ?? '0'));
          case 'address':
            return tx.pure.address(value ?? '0x0');
          case 'string':
            return tx.pure.string(value ?? '');
          case 'vector<address>':
            return tx.pure.vector('address', arg.elements ?? []);
          default:
            return tx.pure.string(value ?? '');
        }
      }

      case 'result': {
        const idx = arg.index;
        if (idx === undefined) throw new Error('Result argument requires an index');
        const cached = resultCache[idx];
        if (cached === null || cached === undefined) {
          throw new Error(`Result index ${idx} not yet computed. Check instruction ordering.`);
        }
        if (arg.resultIndex !== undefined) {
          if (Array.isArray(cached)) {
            const nested = cached[arg.resultIndex];
            if (nested === undefined) {
              throw new Error(`resultIndex ${arg.resultIndex} out of range for instruction ${idx}`);
            }
            return nested;
          }
          // If cached is not an array, the SDK may store multi-return results
          // in an indexable TransactionResult — try indexing it.
          return (cached as Record<number, TransactionArgument>)[arg.resultIndex] ?? cached;
        }
        return cached;
      }

      case 'walletCoin':
        throw new Error(
          `walletCoin placeholder was not resolved before build. ` +
          `Call resolveWalletCoins() first.`
        );
      default:
        throw new Error(`Unknown argument kind: ${(arg as { kind: string }).kind}`);
    }
  }

  function resolveArgs(args: PtbArgument[] | undefined): TransactionArgument[] {
    if (!args) return [];
    return args.flatMap((a) => {
      const resolved = resolveArg(a);
      return Array.isArray(resolved) ? resolved : [resolved];
    });
  }

  function parseTypeTag(tt: string): string {
    if (tt.startsWith('0x') && tt.includes('::')) return tt;
    return tt;
  }

  const cmds = getInstructions(instructions);

  // Resolve $sender placeholder — replaces every occurrence of "$sender"
  // in pure address arguments with the actual zkLogin wallet address.
  // This allows backend tools (create_delegation, etc.) to emit PTB
  // instructions without knowing the user's Sui address.
  function resolvePlaceholders(args: PtbArgument[] | undefined): PtbArgument[] {
    if (!args) return [];
    return args.map((a) => {
      if (a.kind === 'pure' && a.type === 'address' && a.value === '$sender') {
        return { ...a, value: sender };
      }
      if (a.kind === 'pure' && a.type === 'vector<address>' && a.elements) {
        return {
          ...a,
          elements: a.elements.map((el) => (el === '$sender' ? sender : el)),
        };
      }
      return a;
    });
  }

  for (let i = 0; i < cmds.length; i++) {
    const inst = cmds[i]!;
    const kind = inst.kind ?? inst.cmd ?? 'moveCall';
    // resolve $sender placeholder before processing
    inst.arguments = resolvePlaceholders(inst.arguments);

    if (kind === 'transferObjects') {
      const args = inst.arguments ?? [];
      if (args.length < 2) {
        console.warn('transferObjects requires at least one object and a recipient');
        continue;
      }
      // Last arg = recipient address, rest = objects to transfer
      const recipientArg = args[args.length - 1]!;
      const objs = args.slice(0, -1).map((a) => resolveArg(a));
      const recipient = recipientArg.kind === 'pure' ? (recipientArg.value ?? sender) : sender;
      tx.transferObjects(objs as TransactionObjectArgument[], recipient);
      continue;
    }

    if (kind === 'splitCoins') {
      // splitCoins(coin, [amount]) → returns a single-element array
      const args = inst.arguments ?? [];
      const coin = args[0] ? resolveArg(args[0]) : tx.gas;
      const amounts = args.slice(1).map((a) => resolveArg(a));

      const [splitCoin] = tx.splitCoins(
        coin as TransactionObjectArgument,
        amounts as TransactionArgument[],
      );
      cacheResult(i, splitCoin!);
      continue;
    }

    if (kind === 'mergeCoins') {
      const args = inst.arguments ?? [];
      const target = args[0] ? resolveArg(args[0]) : tx.gas;
      const sources = args.slice(1).map((a) => resolveArg(a));
      tx.mergeCoins(
        target as TransactionObjectArgument,
        sources as TransactionObjectArgument[],
      );
      continue;
    }

    if (kind !== 'moveCall') {
      console.warn(`Unsupported PTB instruction kind: ${kind}`);
      continue;
    }

    const target = inst.target;
    if (!target) throw new Error('moveCall requires a target');

    const parts = target.split('::');
    if (parts.length !== 3) {
      throw new Error(
        `Invalid MoveCall target: ${target}. Expected 0xPACKAGE::module::function`,
      );
    }
    const [pkg, mod, func] = parts;

    const args = resolveArgs(inst.arguments);
    const typeArgs = (inst.typeArguments ?? inst.type_arguments ?? []).map(parseTypeTag);

    const result = tx.moveCall({
      target: `${pkg}::${mod}::${func}` as `${string}::${string}::${string}`,
      arguments: args,
      typeArguments: typeArgs,
    });

    cacheResult(i, result);
  }

  return tx;
}

// ---------------------------------------------------------------------------
// Formatting helpers for the review UI
// ---------------------------------------------------------------------------

export function formatSummaryForReview(result: ToolResultWithPtb): {
  title: string;
  lines: string[];
} {
  if (result.action === 'cancel_order') {
    return {
      title: 'Cancel Order',
      lines: [`Order ID: ${result.order_id ?? 'unknown'}`],
    };
  }

  if (result.action === 'revoke_delegation') {
    const summary = result.summary;
    if (!summary) return { title: 'Revoke Delegation', lines: [] };
    const lines: string[] = [];
    if (summary.delegation_object_id) lines.push(`Delegation: ${summary.delegation_object_id}`);
    if (summary.token_type) lines.push(`Token: ${summary.token_type}`);
    return { title: 'Revoke Delegation', lines };
  }

  if (result.action === 'create_delegation') {
    const summary = result.summary;
    if (!summary) return { title: 'Create Delegation', lines: [] };
    const lines: string[] = [];
    if (summary.token_type) lines.push(`Token: ${summary.token_type}`);
    if (summary.initial_amount) lines.push(`Initial Deposit: ${summary.initial_amount}`);
    if (summary.max_amount) lines.push(`Lifetime Cap: ${summary.max_amount}`);
    if (summary.agent_address) lines.push(`Agent: ${summary.agent_address}`);
    if (summary.expires_in_days) lines.push(`Expires in: ${summary.expires_in_days} days`);
    if (summary.label) lines.push(`Label: ${summary.label}`);
    return { title: 'Create Delegation', lines };
  }

  const summary = result.summary;
  if (!summary) return { title: 'Transaction', lines: [] };

  const lines: string[] = [];
  if (summary.pool_key) lines.push(`Pool: ${summary.pool_key}`);
  if (summary.order_count != null) lines.push(`Orders: ${summary.order_count}`);
  if (summary.total_deposit) lines.push(`Total Deposit: ${summary.total_deposit}`);
  if (summary.delegation_amount) lines.push(`Delegation: ${summary.delegation_amount}`);
  if (summary.wallet_supplement) lines.push(`Wallet Supplement: ${summary.wallet_supplement}`);
  if (summary.pay_with_deep !== undefined) lines.push(`Pay with DEEP: ${summary.pay_with_deep}`);
  if (summary.fee_buffer) lines.push(`Fee Buffer: ${summary.fee_buffer}`);

  return { title: 'Place Grid Orders', lines };
}

export function formatOrdersForReview(result: ToolResultWithPtb): Array<{
  id: string;
  side: string;
  price: string;
  quantity: string;
  notional: string;
}> {
  if (!result.orders) return [];
  return result.orders.map((o) => ({
    id: String(o.client_order_id ?? ''),
    side: String(o.side ?? '').toUpperCase(),
    price: String(o.price_human ?? o.price ?? ''),
    quantity: String(o.quantity_human ?? o.quantity ?? ''),
    notional: String(o.notional ?? ''),
  }));
}

// ── Guardian formatting ─────────────────────────────────────────────────

/** Map severity to Tailwind color classes for icons and backgrounds. */
export function getSeverityColors(severity: RiskSeverity): {
  icon: string;
  bg: string;
  border: string;
  text: string;
  badge: string;
} {
  switch (severity) {
    case 'high':
      return {
        icon: 'text-red-500',
        bg: 'bg-red-50 dark:bg-red-950/20',
        border: 'border-red-200 dark:border-red-800',
        text: 'text-red-700 dark:text-red-400',
        badge: 'bg-red-100 dark:bg-red-900/30 text-red-700 dark:text-red-400',
      };
    case 'medium':
      return {
        icon: 'text-amber-500',
        bg: 'bg-amber-50 dark:bg-amber-950/20',
        border: 'border-amber-200 dark:border-amber-800',
        text: 'text-amber-700 dark:text-amber-400',
        badge: 'bg-amber-100 dark:bg-amber-900/30 text-amber-700 dark:text-amber-400',
      };
    case 'low':
      return {
        icon: 'text-blue-500',
        bg: 'bg-blue-50 dark:bg-blue-950/20',
        border: 'border-blue-200 dark:border-blue-800',
        text: 'text-blue-700 dark:text-blue-400',
        badge: 'bg-blue-100 dark:bg-blue-900/30 text-blue-700 dark:text-blue-400',
      };
  }
}

/** Short severity label for badges. */
export function getSeverityLabel(severity: RiskSeverity): string {
  switch (severity) {
    case 'high': return 'HIGH';
    case 'medium': return 'MED';
    case 'low': return 'LOW';
  }
}

/** Returns true if the guardian requires explicit user confirmation before execution. */
export function requiresGuardianConfirmation(result: ToolResultWithPtb): boolean {
  return result.guardian?.requires_explicit_confirmation === true;
}
