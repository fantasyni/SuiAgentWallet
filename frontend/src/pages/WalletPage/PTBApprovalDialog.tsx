import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ArrowRight, CheckCircle2, Loader2, X, AlertTriangle, ExternalLink, ShieldAlert, ShieldCheck } from 'lucide-react';
import { useAuthStore } from '@/stores/auth';
import { useNetworkStore } from '@/stores/network';
import { cn } from '@/lib/utils';
import { type ToolResultWithPtb, formatSummaryForReview, formatOrdersForReview, getSeverityColors, getSeverityLabel, requiresGuardianConfirmation } from '@/lib/suiPtb';
import { executePtbWithRetry, recordChainInteraction, notifyAgentOfPtbResult, saveDelegationToDb, markDelegationRevoked, ZkLoginSessionExpiredError, PtbExecutionFailedError } from '@/lib/suiPtbExecute';
import { useToast } from '@/components/ui/Toaster';
import type { SuiNetwork } from '@/lib/suiNetwork';

interface PTBApprovalDialogProps {
  open: boolean;
  onClose: () => void;
  onExecuted?: () => void;
  toolResult: ToolResultWithPtb;
}

export function PTBApprovalDialog({ open, onClose, onExecuted, toolResult }: PTBApprovalDialogProps) {
  const { t } = useTranslation();
  const { user } = useAuthStore();
  const { toast } = useToast();
  const network = useNetworkStore((s) => s.network) as SuiNetwork;

  const [executing, setExecuting] = useState(false);
  const [txDigest, setTxDigest] = useState<string | null>(null);
  const [gasEstimate, setGasEstimate] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showReloginPrompt, setShowReloginPrompt] = useState(false);
  const [acknowledgedRisks, setAcknowledgedRisks] = useState<Set<number>>(new Set());
  const submittingRef = useRef(false);

  if (!open) return null;

  const summary = formatSummaryForReview(toolResult);
  const orders = formatOrdersForReview(toolResult);
  const guardian = toolResult.guardian;
  const highRisks = guardian?.risks?.filter((r) => r.severity === 'high') ?? [];
  const allHighAcknowledged = highRisks.every((_, i) => acknowledgedRisks.has(i));
  const needsGuardianConfirm = requiresGuardianConfirmation(toolResult);

  function toggleRiskAck(index: number) {
    setAcknowledgedRisks((prev) => {
      const next = new Set(prev);
      if (next.has(index)) {
        next.delete(index);
      } else {
        next.add(index);
      }
      return next;
    });
  }

  async function handleExecute() {
    if (submittingRef.current) return;
    if (!user?.suiAddress || !toolResult.ptb_instructions) return;

    submittingRef.current = true;
    setExecuting(true);
    setError(null);
    setShowReloginPrompt(false);

    // delegation_id and bm_id for chain interaction linking
    const preSummary = toolResult.summary as Record<string, unknown> | undefined;
    let delegationId: string | undefined =
      (preSummary?.delegation_object_id as string) ??
      (preSummary?.delegation_id as string);
    let bmId = preSummary?.balance_manager_id as string | undefined;
    const bmContextFor = (rid: string | undefined, createdIds: string[]) => {
      if (rid && rid !== '<new>') return `BalanceManager ID: ${rid}.`;
      if (createdIds.length >= 2) return `BalanceManager ID: ${createdIds[1]} (newly created).`;
      return '';
    };

    try {
      const result = await executePtbWithRetry({
        ptbInstructions: toolResult.ptb_instructions,
        senderAddress: user.suiAddress,
        network,
      });

      setTxDigest(result.digest);

      // create_delegation: delegation_id is the newly created object
      if (toolResult.action === 'create_delegation' && result.createdObjectIds.length) {
        delegationId = result.createdObjectIds[0];
      }

      console.log(`toolResult.action ${toolResult.action} ${delegationId}`);
      recordChainInteraction({
        toolName: toolResult.action,
        action: toolResult.action,
        txDigest: result.digest,
        delegationId,
      });

      // If this is a delegation creation, save it to the local DB
      if (toolResult.action === 'create_delegation') {
        try {
          await saveDelegationToDb({
            toolResult,
            network,
            senderAddress: user.suiAddress,
            txDigest: result.digest,
            createdObjectIds: result.createdObjectIds,
          });
          toast({ variant: 'success', title: t('wallet.delegationSaved', 'Delegation saved') });
        } catch (e) {
          toast({ variant: 'error', title: `${t('wallet.delegationSaveFailed', 'Failed to save delegation')}: ${(e as Error).message}` });
        }
      }

      // If this is a delegation revocation, update the local DB status
      if (toolResult.action === 'revoke_delegation') {
        try {
          const summary = toolResult.summary as Record<string, unknown> | undefined;
          const delegationId = summary?.delegation_object_id as string | undefined;
          if (delegationId) {
            await markDelegationRevoked(delegationId);
            toast({ variant: 'success', title: t('wallet.delegationRevoked', 'Delegation revoked') });
          }
        } catch (e) {
          toast({ variant: 'error', title: `${t('wallet.delegationUpdateFailed', 'Failed to update delegation')}: ${(e as Error).message}` });
        }
      }

      toast({ variant: 'success', title: t('wallet.transactionSubmitted') });
      notifyAgentOfPtbResult({ toolName: toolResult.action, txDigest: result.digest, extraContext: bmContextFor(bmId, result.createdObjectIds || []) });
      onExecuted?.();
      // Auto-close dialog after a short delay so the user can see the
      // agent's response without manually dismissing the window.
      setTimeout(() => handleDone(), 1500);
    } catch (e) {
      if (e instanceof ZkLoginSessionExpiredError) {
        setError(e.message);
        setShowReloginPrompt(true);
        recordChainInteraction({
          toolName: toolResult.action,
          action: toolResult.action,
          chainError: e.message,
          delegationId,
        });
        notifyAgentOfPtbResult({ toolName: toolResult.action, error: e.message, extraContext: bmContextFor(bmId, result.createdObjectIds || []) });
      } else if (e instanceof PtbExecutionFailedError) {
        setError(e.message);
        recordChainInteraction({
          toolName: toolResult.action,
          action: toolResult.action,
          txDigest: e.digest,
          chainError: e.message,
          delegationId,
        });
        notifyAgentOfPtbResult({ toolName: toolResult.action, txDigest: e.digest, error: e.message, extraContext: bmContextFor(bmId, result.createdObjectIds || []) });
        toast({ variant: 'error', title: `${t('wallet.executionFailed')}: ${e.message}` });
      } else {
        const message = (e as Error).message;
        setError(message);
        recordChainInteraction({
          toolName: toolResult.action,
          action: toolResult.action,
          chainError: message,
          delegationId,
        });
        notifyAgentOfPtbResult({ toolName: toolResult.action, error: message, extraContext: bmContextFor(bmId, result.createdObjectIds || []) });
        toast({ variant: 'error', title: `${t('wallet.executionFailed')}: ${message}` });
      }
    } finally {
      submittingRef.current = false;
      setExecuting(false);
    }
  }

  function handleDone() {
    onClose();
    // Small delay to let the dialog close before resetting state
    setTimeout(() => {
      setTxDigest(null);
      setError(null);
      setGasEstimate(null);
    }, 200);
  }

  const explorerUrl = txDigest
    ? `https://explorer.sui.io/txblock/${txDigest}?network=${network}`
    : null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-black/50 backdrop-blur-sm" onClick={txDigest ? handleDone : onClose} />
      <div className="relative bg-surface dark:bg-surface-elevated rounded-2xl shadow-xl border border-border w-full max-w-lg mx-4 max-h-[85vh] overflow-y-auto">
        {/* Header */}
        <div className="sticky top-0 z-10 bg-surface dark:bg-surface-elevated border-b border-border-subtle px-6 py-4 rounded-t-2xl">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-bold text-foreground">
              {txDigest ? t('wallet.transactionSubmitted') : summary.title}
            </h2>
            <button
              onClick={txDigest ? handleDone : onClose}
              className="p-1 rounded-lg hover:bg-surface-sunken dark:hover:bg-surface-elevated transition-colors"
            >
              <X className="w-5 h-5 text-muted-foreground" />
            </button>
          </div>
        </div>

        <div className="px-6 py-4 space-y-4">
          {/* Success state */}
          {txDigest ? (
            <div className="space-y-4">
              <div className="flex items-center gap-3 text-green-600 dark:text-green-400">
                <CheckCircle2 className="w-8 h-8" />
                <div>
                  <p className="font-semibold">{t('wallet.transactionSuccessful')}</p>
                  <p className="text-sm text-muted-foreground font-mono break-all">
                    {txDigest}
                  </p>
                </div>
              </div>
              {explorerUrl && (
                <a
                  href={explorerUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex items-center gap-1.5 text-sm text-primary-600 dark:text-primary-400 hover:underline"
                >
                  <ExternalLink className="w-3.5 h-3.5" />
                  {t('wallet.viewOnExplorer')}
                </a>
              )}
              <button
                onClick={handleDone}
                className="w-full px-4 py-2.5 rounded-xl bg-primary-500 hover:bg-primary-600 text-white font-semibold text-sm transition-colors"
              >
                {t('common.close', 'Close')}
              </button>
            </div>
          ) : (
            <>
              {/* Summary */}
              <div>
                <h3 className="text-sm font-semibold text-foreground mb-2">{t('wallet.ptbSummary', 'Transaction Summary')}</h3>
                <div className="rounded-lg border border-border bg-surface-sunken dark:bg-surface-elevated px-3 py-2.5 space-y-1">
                  {summary.lines.map((line, i) => (
                    <p key={i} className="text-sm text-muted-foreground break-all">{line}</p>
                  ))}
                  {summary.lines.length === 0 && (
                    <p className="text-sm text-muted-foreground italic">
                      {t('wallet.ptbEmpty', 'No details available')}
                    </p>
                  )}
                </div>
              </div>

              {/* Orders table */}
              {orders.length > 0 && (
                <div>
                  <h3 className="text-sm font-semibold text-foreground mb-2">
                    {t('wallet.orders', 'Orders')} ({orders.length})
                  </h3>
                  <div className="rounded-lg border border-border overflow-hidden">
                    <table className="w-full text-sm">
                      <thead>
                        <tr className="bg-surface-sunken dark:bg-surface-elevated">
                          <th className="px-3 py-2 text-left font-medium text-muted-foreground text-xs uppercase tracking-wider">
                            {t('wallet.orderId', 'ID')}
                          </th>
                          <th className="px-3 py-2 text-left font-medium text-muted-foreground text-xs uppercase tracking-wider">
                            {t('wallet.side', 'Side')}
                          </th>
                          <th className="px-3 py-2 text-right font-medium text-muted-foreground text-xs uppercase tracking-wider">
                            {t('wallet.price', 'Price')}
                          </th>
                          <th className="px-3 py-2 text-right font-medium text-muted-foreground text-xs uppercase tracking-wider">
                            {t('wallet.quantity', 'Qty')}
                          </th>
                        </tr>
                      </thead>
                      <tbody>
                        {orders.map((o, i) => (
                          <tr
                            key={o.id}
                            className={cn(
                              'border-t border-border-subtle',
                              i % 2 === 0 && 'bg-surface-sunken/30 dark:bg-surface-elevated/10',
                            )}
                          >
                            <td className="px-3 py-2 font-mono text-xs truncate max-w-[120px]" title={o.id}>
                              {o.id}
                            </td>
                            <td className="px-3 py-2">
                              <span className={cn(
                                'inline-flex items-center px-1.5 py-0.5 rounded text-xs font-medium',
                                o.side === 'BID'
                                  ? 'bg-green-100 dark:bg-green-900/20 text-green-700 dark:text-green-400'
                                  : 'bg-red-100 dark:bg-red-900/20 text-red-700 dark:text-red-400',
                              )}>
                                {o.side}
                              </span>
                            </td>
                            <td className="px-3 py-2 text-right tabular-nums">{o.price}</td>
                            <td className="px-3 py-2 text-right tabular-nums">{o.quantity}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {/* ── Guardian Risk Check ── */}
              {guardian && guardian.risks.length > 0 && (
                <div>
                  <div className="flex items-center gap-2 mb-2">
                    {guardian.overall === 'high' ? (
                      <ShieldAlert className="w-4 h-4 text-red-500" />
                    ) : guardian.overall === 'medium' ? (
                      <ShieldAlert className="w-4 h-4 text-amber-500" />
                    ) : (
                      <ShieldCheck className="w-4 h-4 text-blue-500" />
                    )}
                    <h3 className="text-sm font-semibold text-foreground">
                      {t('wallet.guardianCheck', 'Guardian Check')}
                    </h3>
                    {guardian.high_count > 0 && (
                      <span className="inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-bold bg-red-100 dark:bg-red-900/30 text-red-700 dark:text-red-400">
                        {guardian.high_count} {t('wallet.guardianHighRisks', 'HIGH')}
                      </span>
                    )}
                  </div>
                  <div className="space-y-2">
                    {guardian.risks.map((risk, i) => {
                      const colors = getSeverityColors(risk.severity);
                      const isHigh = risk.severity === 'high';
                      const isAcked = acknowledgedRisks.has(highRisks.indexOf(risk));
                      return (
                        <div
                          key={i}
                          className={cn(
                            'rounded-lg border px-3 py-2.5 space-y-1.5',
                            colors.bg,
                            colors.border,
                          )}
                        >
                          <div className="flex items-start gap-2">
                            <AlertTriangle className={cn('w-4 h-4 flex-shrink-0 mt-0.5', colors.icon)} />
                            <div className="flex-1 min-w-0">
                              <div className="flex items-center gap-2">
                                <span className={cn(
                                  'inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-bold',
                                  colors.badge,
                                )}>
                                  {getSeverityLabel(risk.severity)}
                                </span>
                                <span className={cn('text-sm font-medium', colors.text)}>
                                  {risk.title}
                                </span>
                              </div>
                              <p className="text-xs text-muted-foreground mt-1 leading-relaxed">
                                {risk.description}
                              </p>
                              <p className="text-xs mt-1 leading-relaxed" style={{ color: 'var(--color-primary-600)' }}>
                                💡 {risk.suggestion}
                              </p>
                            </div>
                          </div>
                          {/* Confirmation checkbox for HIGH risks */}
                          {isHigh && (
                            <label className="flex items-center gap-2 cursor-pointer pt-1">
                              <input
                                type="checkbox"
                                checked={isAcked}
                                onChange={() => {
                                  const highIdx = highRisks.indexOf(risk);
                                  if (highIdx >= 0) toggleRiskAck(highIdx);
                                }}
                                className="w-4 h-4 rounded border-gray-300 dark:border-gray-600 text-red-500 focus:ring-red-500"
                              />
                              <span className="text-xs font-medium text-red-600 dark:text-red-400">
                                {t('wallet.guardianAcknowledgeRisk', 'I understand this risk')}
                              </span>
                            </label>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* Gas info */}
              {gasEstimate && (
                <div className="flex items-center gap-2 text-xs text-muted-foreground">
                  <span>{t('wallet.estimatedGas', 'Est. gas')}:</span>
                  <span className="font-mono">{gasEstimate} SUI</span>
                </div>
              )}

              {/* Error */}
              {error && !showReloginPrompt && (
                <div className="flex items-start gap-2 rounded-lg border border-red-200 dark:border-red-800 bg-red-50 dark:bg-red-950/20 px-3 py-2.5 text-sm text-red-600 dark:text-red-400">
                  <AlertTriangle className="w-4 h-4 flex-shrink-0 mt-0.5" />
                  <span>{error}</span>
                </div>
              )}

              {/* zkLogin proof expired prompt */}
              {showReloginPrompt && (
                <div className="rounded-lg border border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/20 px-4 py-3 space-y-3">
                  <div className="flex items-start gap-2">
                    <AlertTriangle className="w-5 h-5 flex-shrink-0 mt-0.5 text-amber-600 dark:text-amber-400" />
                    <div>
                      <p className="text-sm font-medium text-amber-800 dark:text-amber-200">
                        {t('wallet.zkProofExpiredTitle', 'zkLogin Session Expired')}
                      </p>
                      <p className="text-xs text-amber-600 dark:text-amber-400 mt-0.5">
                        {t('wallet.zkProofExpired', 'zkLogin proof expired. Please re-login and try again.')}
                      </p>
                    </div>
                  </div>
                  <div className="flex gap-2">
                    <button
                      onClick={() => { setShowReloginPrompt(false); setError(null); }}
                      className="flex-1 px-3 py-2 rounded-lg border border-amber-300 dark:border-amber-700 text-amber-700 dark:text-amber-300 text-sm font-medium hover:bg-amber-100 dark:hover:bg-amber-900/30 transition-colors"
                    >
                      {t('common.cancel', 'Cancel')}
                    </button>
                    <button
                      onClick={() => { useAuthStore.getState().login(); onClose(); }}
                      className="flex-1 px-3 py-2 rounded-lg bg-amber-600 hover:bg-amber-700 text-white text-sm font-medium transition-colors"
                    >
                      {t('wallet.reloginNow', 'Re-login Now')}
                    </button>
                  </div>
                </div>
              )}

              {/* Action buttons */}
              {!showReloginPrompt && (
                <div className="flex gap-3 pt-2">
                  <button
                    onClick={onClose}
                    disabled={executing}
                    className="flex-1 px-4 py-2.5 rounded-xl border border-border bg-surface-sunken dark:bg-surface-elevated hover:bg-surface-hover text-foreground font-medium text-sm transition-colors disabled:opacity-50"
                  >
                    {t('common.cancel', 'Cancel')}
                  </button>
                  <button
                    onClick={handleExecute}
                    disabled={executing || (needsGuardianConfirm && !allHighAcknowledged)}
                    title={
                      needsGuardianConfirm && !allHighAcknowledged
                        ? t('wallet.guardianConfirmRequired', 'Please acknowledge all HIGH risks before proceeding')
                        : undefined
                    }
                    className="flex-1 flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-primary-500 hover:bg-primary-600 disabled:opacity-50 text-white font-semibold text-sm transition-colors"
                  >
                    {executing ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : needsGuardianConfirm && !allHighAcknowledged ? (
                      <ShieldAlert className="w-4 h-4" />
                    ) : (
                      <ArrowRight className="w-4 h-4" />
                    )}
                    {executing
                      ? t('wallet.executing', 'Executing...')
                      : needsGuardianConfirm && !allHighAcknowledged
                        ? t('wallet.confirmRisksFirst', 'Confirm Risks First')
                        : t('wallet.approveAndExecute', 'Approve & Execute')}
                  </button>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
