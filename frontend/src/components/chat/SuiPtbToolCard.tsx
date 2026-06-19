import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ArrowRight, CheckCircle2, ExternalLink, Loader2, Shield, AlertTriangle } from 'lucide-react';
import type { ToolCall } from '@/types/chat';
import { hasPtbInstructions, requiresGuardianConfirmation } from '@/lib/suiPtb';
import { executePtbWithRetry, recordChainInteraction, notifyAgentOfPtbResult, saveOrderRecords, PtbExecutionFailedError, ZkLoginSessionExpiredError } from '@/lib/suiPtbExecute';
import { PTBApprovalDialog } from '@/pages/WalletPage/PTBApprovalDialog';
import { useAuthStore } from '@/stores/auth';
import { useNetworkStore } from '@/stores/network';
import { cn } from '@/lib/utils';
import type { SuiNetwork } from '@/lib/suiNetwork';

interface SuiPtbToolCardProps {
  toolCall: ToolCall;
}

const AUTO_EXECUTE_TOOLS = new Set(['place_grid_orders', 'cancel_order', 'withdraw_settled']);
const EXECUTED_KEY = 'suiagent:executedPtbIds';

function wasExecuted(toolCallId: string): boolean {
  try {
    const ids = JSON.parse(localStorage.getItem(EXECUTED_KEY) || '[]') as string[];
    return ids.includes(toolCallId);
  } catch {
    return false;
  }
}

function markExecuted(toolCallId: string): void {
  try {
    const ids = JSON.parse(localStorage.getItem(EXECUTED_KEY) || '[]') as string[];
    if (!ids.includes(toolCallId)) {
      ids.push(toolCallId);
      localStorage.setItem(EXECUTED_KEY, JSON.stringify(ids));
    }
  } catch { /* ignore */ }
}

export function SuiPtbToolCard({ toolCall }: SuiPtbToolCardProps) {
  const { t } = useTranslation();
  const { user } = useAuthStore();
  const network = useNetworkStore((s) => s.network) as SuiNetwork;

  const [dialogOpen, setDialogOpen] = useState(false);
  const [autoExecuting, setAutoExecuting] = useState(false);
  const [txDigest, setTxDigest] = useState<string | null>(null);
  const [autoError, setAutoError] = useState<string | null>(null);
  const [showReloginPrompt, setShowReloginPrompt] = useState(false);
  const [executed, setExecuted] = useState(() => wasExecuted(toolCall.id));
  const autoExecutedRef = useRef(false);

  const shouldAutoExecute = AUTO_EXECUTE_TOOLS.has(toolCall.name);
  const isExecuting = toolCall.status === 'running' || toolCall.status === 'pending';
  const isSuccess = toolCall.status === 'success';
  const isError = toolCall.status === 'error';
  const result = toolCall.result;

  // ── Auto-execute for swap / place_grid_orders ──
  useEffect(() => {
    if (!shouldAutoExecute || !isSuccess || autoExecutedRef.current || executed) return;
    if (!user?.suiAddress || !hasPtbInstructions(result)) return;

    const ptb = result.ptb_instructions!;
    const summaryObj = result.summary as Record<string, unknown> | undefined;
    const delegationId = summaryObj?.delegation_id as string | undefined;
    const rawBmId = summaryObj?.balance_manager_id as string | undefined;

    function bmContextFor(bmId: string | undefined, createdIds: string[]) {
      if (bmId && bmId !== '<new>') {
        return `BalanceManager ID: ${bmId}.`;
      }
      // New BM — the second created object is typically the BalanceManager
      // (first is TradeRecord, third+ are coins / dynamic fields).
      if (createdIds.length >= 2) {
        return `BalanceManager ID: ${createdIds[1]} (newly created).`;
      }
      if (createdIds.length > 0) {
        return `Created objects: ${createdIds.join(', ')}.`;
      }
      return '';
    }

    autoExecutedRef.current = true;
    setAutoExecuting(true);
    setAutoError(null);

    executePtbWithRetry({
      ptbInstructions: ptb,
      senderAddress: user.suiAddress,
      network,
    })
      .then((r) => {
        setTxDigest(r.digest);
        markExecuted(toolCall.id);
        recordChainInteraction({
          toolName: toolCall.name,
          action: toolCall.name,
          txDigest: r.digest,
          delegationId,
        });
        // Resolve new BM: check BalanceManagerEvent first, then created objects.
        let bmId = rawBmId;
        if (!bmId && r.events) {
          for (const evt of r.events) {
            const pj = (evt as Record<string, unknown>).parsedJson as Record<string, unknown> | undefined;
            if (pj?.balance_manager_id) { bmId = String(pj.balance_manager_id); break; }
          }
        }
        if (!bmId && r.createdObjectIds.length >= 2) {
          bmId = r.createdObjectIds[1];
        }
        // Save OrderPlaced events so the agent can find orders later
        const poolKey = summaryObj?.pool_key as string | undefined;
        const saveEvents = async () => {
          let events = r.events;
          // Fallback: executeTransactionBlock may not return events on all nodes
          if (!events.length) {
            try {
              const { SuiJsonRpcClient } = await import('@mysten/sui/jsonRpc');
              const { getNetworkConfig } = await import('@/lib/suiNetwork');
              const { upstreamRpcUrl } = getNetworkConfig(network);
              const client = new SuiJsonRpcClient({ network, url: upstreamRpcUrl });
              const tx = await client.getTransactionBlock({
                digest: r.digest,
                options: { showEvents: true },
              });
              events = tx.events ?? [];
            } catch { /* ignore */ }
          }
          console.log('saveOrderRecords debug:', { eventsLen: events.length, poolKey, bmId, events });
          if (events.length && poolKey && bmId) {
            saveOrderRecords({
              events, poolKey, balanceManagerId: bmId,
              delegationId, network, txDigest: r.digest,
            });
          }
        };
        saveEvents();
        notifyAgentOfPtbResult({ toolName: toolCall.name, txDigest: r.digest, extraContext: bmContextFor(bmId, r.createdObjectIds) });
      })
      .catch((err) => {
        if (err instanceof ZkLoginSessionExpiredError) {
          setAutoError(err.message);
          setShowReloginPrompt(true);
          recordChainInteraction({
            toolName: toolCall.name,
            action: toolCall.name,
            chainError: err.message,
            delegationId,
          });
        } else if (err instanceof PtbExecutionFailedError) {
          setTxDigest(err.digest);
          setAutoError(err.message);
          recordChainInteraction({
            toolName: toolCall.name,
            action: toolCall.name,
            txDigest: err.digest,
            chainError: err.message,
            delegationId,
          });
          notifyAgentOfPtbResult({ toolName: toolCall.name, txDigest: err.digest, error: err.message, extraContext: bmContextFor(rawBmId, []) });
        } else {
          setAutoError(err.message);
          recordChainInteraction({
            toolName: toolCall.name,
            action: toolCall.name,
            chainError: err.message,
            delegationId,
          });
          notifyAgentOfPtbResult({ toolName: toolCall.name, error: err.message, extraContext: bmContextFor(rawBmId, []) });
        }
      })
      .finally(() => {
        setAutoExecuting(false);
      });
  }, [toolCall.status]); // eslint-disable-line react-hooks/exhaustive-deps

  const explorerUrl = txDigest
    ? `https://explorer.sui.io/txblock/${txDigest}?network=${network}`
    : null;

  // Must come after all hooks — React requires stable hook count across renders
  if (!result || !hasPtbInstructions(result)) return null;

  // ── Auto-execute UI ──
  if (shouldAutoExecute && (autoExecuting || txDigest || autoError)) {
    const isFailed = !!(txDigest && autoError);
    return (
      <>
        <div className={cn(
          'rounded-xl border p-3 space-y-2',
          isFailed
            ? 'border-red-200 dark:border-red-800 bg-red-50/50 dark:bg-red-950/10'
            : txDigest
              ? 'border-green-200 dark:border-green-800 bg-green-50/50 dark:bg-green-950/10'
              : autoError
                ? 'border-red-200 dark:border-red-800 bg-red-50/50 dark:bg-red-950/10'
                : 'border-border bg-surface-sunken/50 dark:bg-surface-elevated/10',
        )}>
          <div className="flex items-center gap-2">
            <Shield className="w-4 h-4 text-primary-500" />
            <span className="text-sm font-medium text-foreground">
              {t('wallet.placeGridOrders', 'Place Grid Orders')}
            </span>
            {autoExecuting && <Loader2 className="w-3.5 h-3.5 animate-spin text-muted-foreground ml-auto" />}
            {txDigest && !autoError && <CheckCircle2 className="w-3.5 h-3.5 text-green-500 ml-auto" />}
            {isFailed && <AlertTriangle className="w-3.5 h-3.5 text-red-500 ml-auto" />}
          </div>

          {autoExecuting && (
            <p className="text-xs text-muted-foreground">
              {t('wallet.autoExecuting', 'Auto-executing with zkLogin...')}
            </p>
          )}

          {isFailed && (
            <div className="space-y-1.5">
              <p className="text-xs text-red-600 dark:text-red-400 font-medium">
                {t('wallet.transactionFailed', 'Transaction Failed')}
              </p>
              <p className="text-xs text-muted-foreground font-mono break-all">{txDigest}</p>
              {explorerUrl && (
                <a
                  href={explorerUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 text-xs text-primary-600 dark:text-primary-400 hover:underline"
                >
                  <ExternalLink className="w-3 h-3" />
                  {t('wallet.viewOnExplorer')}
                </a>
              )}
            </div>
          )}

          {txDigest && !autoError && (
            <div className="space-y-1.5">
              <p className="text-xs text-green-600 dark:text-green-400 font-medium">
                {t('wallet.transactionSuccessful')}
              </p>
              <p className="text-xs text-muted-foreground font-mono break-all">{txDigest}</p>
              {explorerUrl && (
                <a
                  href={explorerUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 text-xs text-primary-600 dark:text-primary-400 hover:underline"
                >
                  <ExternalLink className="w-3 h-3" />
                  {t('wallet.viewOnExplorer')}
                </a>
              )}
            </div>
          )}

          {autoError && !showReloginPrompt && (
            <div className="flex items-start gap-1.5 text-xs text-red-600 dark:text-red-400">
              <AlertTriangle className="w-3.5 h-3.5 flex-shrink-0 mt-0.5" />
              <span>{autoError}</span>
            </div>
          )}

          {showReloginPrompt && (
            <div className="rounded-lg border border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/20 px-3 py-2 space-y-2">
              <div className="flex items-start gap-1.5">
                <AlertTriangle className="w-4 h-4 flex-shrink-0 mt-0.5 text-amber-600 dark:text-amber-400" />
                <div>
                  <p className="text-xs font-medium text-amber-800 dark:text-amber-200">
                    {t('wallet.zkProofExpiredTitle', 'zkLogin Session Expired')}
                  </p>
                  <p className="text-xs text-amber-600 dark:text-amber-400 mt-0.5">
                    {t('wallet.zkProofExpired', 'zkLogin proof expired. Please re-login and try again.')}
                  </p>
                </div>
              </div>
              <div className="flex gap-2">
                <button
                  onClick={() => { setShowReloginPrompt(false); setAutoError(null); }}
                  className="flex-1 px-2 py-1.5 rounded-lg border border-amber-300 dark:border-amber-700 text-amber-700 dark:text-amber-300 text-xs font-medium hover:bg-amber-100 dark:hover:bg-amber-900/30 transition-colors"
                >
                  {t('common.cancel', 'Cancel')}
                </button>
                <button
                  onClick={() => { useAuthStore.getState().login(); }}
                  className="flex-1 px-2 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-700 text-white text-xs font-medium transition-colors"
                >
                  {t('wallet.reloginNow', 'Re-login Now')}
                </button>
              </div>
            </div>
          )}
        </div>
      </>
    );
  }

  // ── Manual approval UI (create_delegation, cancel_order) ──
  return (
    <>
      <div className={cn(
        'rounded-xl border p-3 space-y-2',
        isSuccess
          ? 'border-green-200 dark:border-green-800 bg-green-50/50 dark:bg-green-950/10'
          : isError
            ? 'border-red-200 dark:border-red-800 bg-red-50/50 dark:bg-red-950/10'
            : 'border-border bg-surface-sunken/50 dark:bg-surface-elevated/10',
      )}>
        {/* Header */}
        <div className="flex items-center gap-2">
          <Shield className="w-4 h-4 text-primary-500" />
          <span className="text-sm font-medium text-foreground">
            {toolCall.name === 'cancel_order'
              ? t('wallet.cancelOrder', 'Cancel Order')
              : toolCall.name === 'create_delegation'
                ? t('wallet.createDelegation', 'Create Delegation')
                : toolCall.name === 'revoke_delegation'
                  ? t('wallet.revokeDelegation', 'Revoke Delegation')
                  : toolCall.name}
          </span>
          {isExecuting && <Loader2 className="w-3.5 h-3.5 animate-spin text-muted-foreground ml-auto" />}
          {isSuccess && <CheckCircle2 className="w-3.5 h-3.5 text-green-500 ml-auto" />}
          {/* Guardian risk badge */}
          {isSuccess && result.guardian && result.guardian.high_count > 0 && (
            <span className="inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-bold bg-red-100 dark:bg-red-900/30 text-red-700 dark:text-red-400 ml-auto">
              {result.guardian.high_count} RISK
            </span>
          )}
        </div>

        {/* Summary text */}
        <p className="text-xs text-muted-foreground">
          {result.summary?.order_count != null
            // eslint-disable-next-line @typescript-eslint/no-explicit-any
            ? (t as any)('wallet.ptbOrdersPrepared', {
                count: Number(result.summary.order_count ?? 0),
                notional: String(result.summary.total_notional ?? '0'),
              })
            : result.guardian?.requires_explicit_confirmation
              ? t('wallet.ptbNeedsRiskReview', '⚠️ Risk warnings found — review before executing.')
              : t('wallet.ptbPrepared', 'Transaction prepared — review and execute to submit on-chain.')}
        </p>

        {/* Execute button — hidden after execution, disabled while dialog open */}
        {(isSuccess || !toolCall.status) && !executed && (
          <button
            onClick={() => setDialogOpen(true)}
            disabled={dialogOpen}
            className={`w-full flex items-center justify-center gap-2 px-3 py-2 rounded-lg text-white text-sm font-medium transition-colors ${
              dialogOpen ? 'bg-primary-400 cursor-not-allowed' : 'bg-primary-500 hover:bg-primary-600'
            }`}
          >
            <ArrowRight className="w-3.5 h-3.5" />
            {dialogOpen ? t('wallet.executing', 'Executing…') : t('wallet.reviewAndExecute', 'Review & Execute')}
          </button>
        )}

        {/* Post-execution state */}
        {executed && (
          <div className="flex items-center gap-2 text-xs text-green-600 dark:text-green-400">
            <CheckCircle2 className="w-3.5 h-3.5" />
            <span>{t('wallet.transactionSubmitted')}</span>
          </div>
        )}

        {/* Error state */}
        {isError && toolCall.error && (
          <p className="text-xs text-red-600 dark:text-red-400">{toolCall.error}</p>
        )}
      </div>

      <PTBApprovalDialog
        open={dialogOpen}
        onClose={() => setDialogOpen(false)}
        onExecuted={() => { setExecuted(true); markExecuted(toolCall.id); }}
        toolResult={result}
      />
    </>
  );
}

/** True when a tool call should render with the Sui PTB card instead of the generic one. */
export function isSuiPtbTool(toolCall: ToolCall): boolean {
  return (
    (toolCall.name === 'place_grid_orders' ||
      toolCall.name === 'cancel_order' ||
      toolCall.name === 'create_delegation' ||
      toolCall.name === 'revoke_delegation' ||
      toolCall.name === 'swap' ||
      toolCall.name === 'withdraw_settled') &&
    hasPtbInstructions(toolCall.result)
  );
}
